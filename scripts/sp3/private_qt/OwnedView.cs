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
    public int Windows;
    public bool Attributed;
    // Ephemeral correlation with the next visibility edge. Never retained in evidence.
    public long Candidate;
}

public static class OwnedView {
    const string Image = @"C:\Program Files\Cisco Packet Tracer 9.0.1\bin\PacketTracer.exe";
    delegate bool Visit(IntPtr hwnd, IntPtr arg);
    [DllImport("user32.dll")] static extern bool EnumThreadWindows(uint tid, Visit visit, IntPtr arg);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out int pid);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);
    [DllImport("user32.dll")] internal static extern IntPtr GetWindow(IntPtr hwnd, uint mode);

    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    [DllImport("user32.dll")] static extern IntPtr GetThreadDesktop(uint tid);
    [DllImport("user32.dll", EntryPoint="GetUserObjectInformationW", CharSet=CharSet.Unicode, ExactSpelling=true)]
    static extern bool ReadName(IntPtr h, int index, System.Text.StringBuilder value, uint size, out uint needed);
    [DllImport("user32.dll", EntryPoint="GetUserObjectInformationW", ExactSpelling=true)]
    static extern bool ReadInput(IntPtr h, int index, out int value, uint size, out uint needed);
    [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr hwnd);
    static string desk;
    static uint guiThread;
    static Process owner;

    static bool Private(uint thread) {
        if (thread == 0 || String.IsNullOrEmpty(desk)) return false;
        IntPtr h = GetThreadDesktop(thread);
        var name = new System.Text.StringBuilder(64);
        int input;
        uint needed;
        return h != IntPtr.Zero && ReadName(h,2,name,128,out needed) && name.ToString() == desk &&
            ReadInput(h,6,out input,4,out needed) && needed == 4 && input == 0;
    }

    internal static bool SameProcess(IntPtr hwnd, int expected) {
        int actual;
        return owner != null && !owner.HasExited && expected == owner.Id && hwnd != IntPtr.Zero
            && GetWindowThreadProcessId(hwnd, out actual) == guiThread && actual == expected
            && Private(GetCurrentThreadId()) && Private(guiThread);
    }

    internal static bool Ready(IntPtr hwnd, int pid) {
        return SameProcess(hwnd,pid) && IsWindowVisible(hwnd) && IsWindowEnabled(hwnd);
    }

    internal static void Bind(int pid,long ticks,IntPtr main,IntPtr log) {
        desk=Environment.GetEnvironmentVariable("SP3_DESK");
        int actual;
        guiThread=GetWindowThreadProcessId(main,out actual);
        if (owner != null || actual != pid || String.IsNullOrEmpty(desk) ||
            !System.Text.RegularExpressions.Regex.IsMatch(desk,@"\ASP3D[0-9a-f]{32}\z") ||
            !Private(GetCurrentThreadId()) || !Private(guiThread)) throw new InvalidOperationException();
        owner=Process.GetProcessById(pid);
        if (owner.StartTime.ToUniversalTime().Ticks!=ticks || !Owned(pid,ticks,main) ||
            !Ready(main,pid) || !SameProcess(log,pid)) throw new InvalidOperationException();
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
                    if (IsWindowVisible(h)) result.Add(h);
                    return true;
                }, IntPtr.Zero);
            }
        }
        foreach (var h in result) if (!SameProcess(h,pid)) throw new InvalidOperationException();
        return result;
    }

    internal static bool Candidate(HashSet<IntPtr> visible, IntPtr main, IntPtr log,
                                   bool shown, out IntPtr added) {
        added = IntPtr.Zero;
        if (main == log || !visible.Contains(main) || !visible.Contains(log) || visible.Count != (shown ? 3 : 2)) return false;
        foreach (var h in visible) if (h != main && h != log) added = h;
        return !shown || added != IntPtr.Zero;
    }


    public static ViewFacts Run(int pid,long ticks,long document,long logHandle,string phase) {
        var f = new ViewFacts();
        var main = new IntPtr(document);
        bool shown = phase == "list";
        try {
            if (!shown && phase!="baseline" && phase!="restored") return f;
            if (!Owned(pid,ticks,main)) return f;
            var visible=Visible(pid);
            f.Windows=visible.Count;
            IntPtr h;
            if (!Candidate(visible,main,new IntPtr(logHandle),shown,out h)) return f;
            if (shown) {
                var parent=GetWindow(h,4);
                if ((parent!=IntPtr.Zero && parent!=main) || !Ready(h,pid)) return f;
                f.Candidate=h.ToInt64();
            }
            if (!Owned(pid,ticks,main) || !visible.SetEquals(Visible(pid))) return f;
            f.Attributed=true;
            f.Status="VERIFIED";
        } catch (Exception) { f.Status="INCONCLUSIVE"; }
        return f;
    }
}
