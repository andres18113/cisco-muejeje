// Compiled together with the tracked OwnedView.cs. No input or control retention.
public sealed class WorkspaceFacts {
    public string Status = "INCONCLUSIVE", Reason = "provider_error";
    public string Foreground = "";
    public int Private, Nodes, Excluded, Actions, Shortcuts, Labels, Invokable, Matches;
    public int ActionLabels, HelpMatches, ViewMenus, Expandable;
}

public static class Workspace {
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();

    internal static void Stable(long initial, long current) {
        if (initial == 0) throw new InvalidOperationException("no_focus");
        if (initial != current) throw new InvalidOperationException("focus");
    }

    // Root, structural panes and toolbar/menu ancestry only. Never walk content controls.
    internal static bool Classify(WorkspaceFacts f, int pid, int depth, bool scope,
                                  Func<AutomationProperty,object> read) {
        if (++f.Nodes > 192 || depth > 9) throw new InvalidOperationException("limit");
        if (!pid.Equals(read(AutomationElement.ProcessIdProperty)))
            throw new InvalidOperationException("provider_owner");
        if (!false.Equals(read(AutomationElement.IsPasswordProperty))) {
            ++f.Private;
            ++f.Excluded;
            return false;
        }
        object t = read(AutomationElement.ControlTypeProperty);
        if (t == ControlType.MenuBar || t == ControlType.Menu || t == ControlType.ToolBar ||
            t == ControlType.Pane || t == ControlType.Group || depth == 0 && t == ControlType.Window)
            return true;
        if (!scope || t != ControlType.MenuItem && t != ControlType.Button && t != ControlType.SplitButton) {
            ++f.Excluded;
            return false;
        }
        if (!true.Equals(read(AutomationElement.IsEnabledProperty))) {
            ++f.Excluded;
            return false;
        }
        ++f.Actions;
        bool hotkey = "Shift+W".Equals(read(AutomationElement.AcceleratorKeyProperty));
        object name = read(AutomationElement.NameProperty);
        bool action = "Show Workspace List".Equals(name);
        bool label = action || "Workspace List".Equals(name);
        bool help = "View the workspace as a tabular list of devices and links."
            .Equals(read(AutomationElement.HelpTextProperty));
        if (action) ++f.ActionLabels;
        if (help) ++f.HelpMatches;
        if (t == ControlType.MenuItem && ("View".Equals(name) || "&View".Equals(name))) {
            ++f.ViewMenus;
            if (true.Equals(read(AutomationElement.IsExpandCollapsePatternAvailableProperty)) &&
                false.Equals(read(AutomationElement.IsOffscreenProperty))) ++f.Expandable;
        }
        if (label) {
            ++f.Labels;
            if (true.Equals(read(AutomationElement.IsInvokePatternAvailableProperty)) &&
                false.Equals(read(AutomationElement.IsOffscreenProperty))) ++f.Invokable;
        }
        if (hotkey) ++f.Shortcuts;
        if (label || hotkey || help) ++f.Matches;
        return t == ControlType.MenuItem;
    }

    static void Scan(AutomationElement node, int pid, WorkspaceFacts f, int depth, bool scope, Action guard) {
        guard();
        bool menu = false;
        bool descend = Classify(f, pid, depth, scope, delegate(AutomationProperty property) {
            guard();
            object value = node.GetCurrentPropertyValue(property, true);
            if (property == AutomationElement.ControlTypeProperty)
                menu = value == ControlType.MenuBar || value == ControlType.Menu || value == ControlType.ToolBar;
            return value;
        });
        if (!descend) return;
        guard();
        var walker = TreeWalker.RawViewWalker;
        var child = walker.GetFirstChild(node);
        for (int i = 0; child != null; ++i) {
            if (i >= 64) throw new InvalidOperationException("limit");
            Scan(child, pid, f, depth + 1, scope || menu, guard);
            guard();
            child = walker.GetNextSibling(child);
        }
    }

    public static WorkspaceFacts Run(int pid, long ticks, long document, long log) {
        var main = new IntPtr(document);
        var clock = Stopwatch.StartNew();
        string stage = "before_root";
        try {
            if (Thread.CurrentThread.GetApartmentState() != ApartmentState.MTA)
                throw new InvalidOperationException("thread");
            if (OwnedView.Run(pid,ticks,document,log,"baseline").Status != "VERIFIED")
                throw new InvalidOperationException("identity");
            long initial = GetForegroundWindow().ToInt64();
            Action guard = delegate {
                if (clock.ElapsedMilliseconds >= 10000) throw new TimeoutException();
                if (!OwnedView.SameProcess(main,pid) || !OwnedView.SameProcess(new IntPtr(log),pid))
                    throw new InvalidOperationException("identity");
                Stable(initial, GetForegroundWindow().ToInt64());
            };
            guard();
            stage = "root";
            var root = AutomationElement.FromHandle(main);
            guard();
            if (root.Current.NativeWindowHandle != main.ToInt32())
                throw new InvalidOperationException("identity");
            guard();
            stage = "scan";
            var f = new WorkspaceFacts();
            Scan(root,pid,f,0,false,guard);
            guard();
            stage = "restoration";
            if (root.Current.NativeWindowHandle != main.ToInt32() ||
                OwnedView.Run(pid,ticks,document,log,"restored").Status != "VERIFIED")
                throw new InvalidOperationException("identity");
            guard();
            f.Foreground = initial == document ? "document" : initial == log ? "log" : "other";
            if (f.Matches > 1) f.Reason = "ambiguous";
            else if (f.Private > 0) f.Reason = "private";
            else if (f.Matches == 1 && initial != document) f.Reason = "background";
            else if (f.Invokable == 1) {
                f.Reason = "candidate";
                f.Status = "VERIFIED";
            } else if (f.Matches == 1) f.Reason = "metadata_only";
            else {
                f.Reason = "no_selector";
                f.Status = "UNOBSERVABLE";
            }
            return f;
        } catch (TimeoutException) {
            return new WorkspaceFacts { Reason = "deadline" };
        } catch (Exception ex) {
            switch (ex.Message) {
                case "focus": return new WorkspaceFacts { Reason = "focus_" + stage };
                case "no_focus": case "thread": case "identity":
                case "provider_owner": case "limit": return new WorkspaceFacts { Reason = ex.Message };
                default: return new WorkspaceFacts();
            }
        }
    }
}
