// SP-3 private observation only. No data values, input, handlers or desktop traversal.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Automation;

public sealed class ViewFacts {
    public string Status = "UNOBSERVABLE";
    public string Reason = "not_observed";
    public int Windows, Nodes, Lists, Tabs, Buttons, Excluded, MailIds, LabelIds;
    public bool Attributed, Focused, InvokeAvailable;
    // Ephemeral correlation with the next visibility edge. Never retained in evidence.
    public long Candidate;
}

public static class OwnedView {
    const string Image = @"C:\Program Files\Cisco Packet Tracer 9.0.1\bin\PacketTracer.exe";
    delegate bool Visit(IntPtr hwnd, IntPtr arg);
    [DllImport("user32.dll")] static extern bool EnumThreadWindows(uint tid, Visit visit, IntPtr arg);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out int pid);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] internal static extern IntPtr GetWindow(IntPtr hwnd, uint mode);

    internal static bool SameProcess(IntPtr hwnd, int expected) {
        int actual;
        return hwnd != IntPtr.Zero && GetWindowThreadProcessId(hwnd, out actual) != 0
            && actual == expected;
    }

    internal static bool Owned(int pid, long ticks, IntPtr main) {
        using (var p = Process.GetProcessById(pid)) {
            return p.StartTime.ToUniversalTime().Ticks == ticks
                && String.Equals(p.MainModule.FileName, Image, StringComparison.OrdinalIgnoreCase)
                && SameProcess(main, pid) && IsWindowVisible(main);
        }
    }

    // Only windows on threads belonging to the process under the launch lock.
    internal static HashSet<IntPtr> Visible(int pid) {
        var result = new HashSet<IntPtr>();
        using (var p = Process.GetProcessById(pid)) {
            foreach (ProcessThread thread in p.Threads) using (thread) {
                EnumThreadWindows((uint)thread.Id, delegate(IntPtr h, IntPtr unused) {
                    if (IsWindowVisible(h) && SameProcess(h, pid)) result.Add(h);
                    return true;
                }, IntPtr.Zero);
            }
        }
        return result;
    }

    internal static bool Candidate(HashSet<IntPtr> visible, IntPtr main, IntPtr log,
                                   bool shown, out IntPtr added) {
        added = IntPtr.Zero;
        if (main == log || !visible.Contains(main) || !visible.Contains(log) || visible.Count != (shown ? 3 : 2)) return false;
        foreach (var h in visible) if (h != main && h != log) added = h;
        return !shown || added != IntPtr.Zero;
    }

    // Guard before every provider traversal, never default a missing password bit to false.
    static void Scan(AutomationElement node, int pid, int depth, ViewFacts f, Action guard) {
        guard();
        if (++f.Nodes > 192 || depth > 9) throw new InvalidOperationException("limit");
        if (node.Current.ProcessId != pid) throw new InvalidOperationException("provider_owner");
        if (!false.Equals(node.GetCurrentPropertyValue(AutomationElement.IsPasswordProperty, true))) {
            ++f.Excluded;
            return;
        }
        guard();
        var type = node.Current.ControlType;
        if (type == ControlType.Edit || type == ControlType.Document || type == ControlType.Text) {
            ++f.Excluded;
            return;
        }
        if (type == ControlType.List) ++f.Lists;
        if (type == ControlType.Tab) ++f.Tabs;
        if (type == ControlType.Button) ++f.Buttons;
        guard();
        // Compare only documented widget candidates. Never return the provider string.
        object id = node.GetCurrentPropertyValue(AutomationElement.AutomationIdProperty, true);
        if (Object.Equals(id, "EmailBtn")) {
            ++f.MailIds;
            f.InvokeAvailable = type == ControlType.Button &&
                true.Equals(node.GetCurrentPropertyValue(AutomationElement.IsInvokePatternAvailableProperty, true));
        }
        if (Object.Equals(id, "EmailLbl")) ++f.LabelIds;
        guard();
        var walker = TreeWalker.RawViewWalker;
        var child = walker.GetFirstChild(node);
        for (int i = 0; child != null; i++) {
            if (i >= 64) throw new InvalidOperationException("limit");
            Scan(child, pid, depth + 1, f, guard);
            guard();
            child = walker.GetNextSibling(child);
        }
    }

    internal static void Inspect(IntPtr window, int pid, ViewFacts f, Action guard) {
        if (Thread.CurrentThread.GetApartmentState() != ApartmentState.MTA)
            throw new InvalidOperationException("thread");
        guard();
        var root = AutomationElement.FromHandle(window);
        if (root.Current.NativeWindowHandle != window.ToInt32())
            throw new InvalidOperationException("handle");
        Scan(root, pid, 0, f, guard);
        guard();
        if (root.Current.NativeWindowHandle != window.ToInt32() || root.Current.ProcessId != pid)
            throw new InvalidOperationException("handle");
    }

    static string SafeReason(Exception ex) {
        if (ex is OperationCanceledException) return "cancelled";
        if (ex is TimeoutException) return "deadline";
        switch (ex.Message) {
            case "focus": case "limit": case "handle": case "provider_owner":
            case "thread": case "identity": return ex.Message;
            default: return "provider_error";
        }
    }

    public static ViewFacts Run(int pid, long ticks, long document, long logHandle, string phase) {
        var f = new ViewFacts();
        var main = new IntPtr(document);
        bool shown = phase == "shown" || phase == "unfocused";
        var clock = Stopwatch.StartNew();
        try {
            if (!shown && phase != "baseline" && phase != "hidden" && phase != "restored")
                throw new InvalidOperationException("identity");
            if (!Owned(pid, ticks, main)) throw new InvalidOperationException("identity");
            var visible = Visible(pid);
            f.Windows = visible.Count;
            IntPtr h;
            if (!Candidate(visible, main, new IntPtr(logHandle), shown, out h)) throw new InvalidOperationException("handle");
            if (shown) {
                var owner = GetWindow(h, 4); // GW_OWNER
                if (owner != IntPtr.Zero && owner != main)
                    throw new InvalidOperationException("provider_owner");
                f.Candidate = h.ToInt64();
                f.Focused = GetForegroundWindow() == h;
                if (phase == "shown" && f.Focused) {
                    try {
                        Inspect(h, pid, f, delegate {
                            if (clock.ElapsedMilliseconds >= 10000) throw new TimeoutException();
                            if (!SameProcess(h, pid) || !IsWindowVisible(h) || !SameProcess(main, pid))
                                throw new InvalidOperationException("identity");
                            if (GetForegroundWindow() != h) throw new InvalidOperationException("focus");
                        });
                        f.Reason = f.MailIds == 1 && f.InvokeAvailable ? "candidate" : "no_unique_selector";
                    } catch (Exception ex) { f.Reason = SafeReason(ex); }
                } else f.Reason = "focus";
            } else f.Reason = "document_only";
            if (!Owned(pid, ticks, main) || !visible.SetEquals(Visible(pid)))
                throw new InvalidOperationException("identity");
            f.Attributed = true;
            if (!shown || (f.Reason == "candidate" && f.Excluded == 0)) f.Status = "VERIFIED";
            else if (f.Reason == "focus" || f.Excluded > 0) f.Status = "INCONCLUSIVE";
        } catch (Exception ex) {
            f.Reason = SafeReason(ex);
            f.Status = "INCONCLUSIVE";
        }
        return f;
    }
}
