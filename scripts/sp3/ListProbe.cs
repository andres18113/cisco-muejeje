// Single autonomous visit to the list. No device row action or application access.
public sealed class ListFacts {
    public MenuFacts Menu;
    public string ListStage = "not_requested", ReleaseStage = "not_bound";
    public bool Requested, Bound, Closed;
    public int Counts, Grids, Tables, First, Second, Private;
}

public static class ListProbe {
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();

    static void Require(bool value) {
        if (!value) throw new InvalidOperationException();
    }

    internal static void Mark(HashSet<string> marks, string name) {
        if (name == "Add Device" || name == "Remove Device" || name == "Add Link" || name == "Remove Link")
            Require(marks.Add(name));
    }

    static void Buttons(AutomationElement node, int pid, int depth, Action guard,
                        HashSet<string> marks, ref int count) {
        guard();
        Require(++count <= 192 && depth <= 9 && node.Current.ProcessId == pid);
        guard();
        if (!false.Equals(node.GetCurrentPropertyValue(AutomationElement.IsPasswordProperty,true))) return;
        guard();
        var t = node.Current.ControlType;
        if (t == ControlType.Button) {
            guard();
            if (false.Equals(node.GetCurrentPropertyValue(AutomationElement.IsOffscreenProperty,true))) {
                guard();
                Mark(marks,node.GetCurrentPropertyValue(AutomationElement.NameProperty,true) as string);
            }
            return;
        }
        if (t != ControlType.Window && t != ControlType.Group && t != ControlType.Custom &&
            t != ControlType.Pane && t != ControlType.Tab && t != ControlType.TabItem) return;
        guard();
        var walker = TreeWalker.RawViewWalker;
        var child = walker.GetFirstChild(node);
        for (int i=0;child!=null;++i) {
            Require(i<64);
            Buttons(child,pid,depth+1,guard,marks,ref count);
            guard();
            child = walker.GetNextSibling(child);
        }
    }

    internal static void Measure(ListFacts f, Action invoke, Action bind, Action scan,
                                 Action startCleanup, Action close, Func<bool> confirmed) {
        f.Requested = true;
        f.ListStage = "invoke";
        invoke();
        f.ListStage = "window";
        bind();
        Require(f.Counts == 4);
        f.Bound = true;
        try {
            f.ListStage = "scan";
            scan();
            f.ListStage = "observed";
        } catch (TimeoutException) {
            f.ListStage = "timeout";
        } finally {
            f.ReleaseStage = "recheck";
            startCleanup();
            close();
            f.ReleaseStage = "confirmation";
            if (confirmed()) {
                f.Closed = true;
                f.ReleaseStage = "closed";
            }
        }
    }

    static void Visit(ListFacts f, AutomationElement item, Action before, Func<bool> quiet, int pid, long ticks,
                      long document, long log) {
        before();
        var action = (InvokePattern)item.GetCurrentPattern(InvokePattern.Pattern);
        var target = IntPtr.Zero;
        AutomationElement root = null;
        var clock = new Stopwatch();
        bool closing = false;
        Action guard = delegate {
            if (clock.ElapsedMilliseconds >= (closing ? 2500 : 5000)) throw new TimeoutException();
            if (!closing && !quiet()) {
                f.ListStage = "input";
                throw new InvalidOperationException();
            }
            if (GetForegroundWindow() != target) {
                if (!closing) f.ListStage = "focus";
                throw new InvalidOperationException();
            }
            Require(OwnedView.SameProcess(target,pid) && OwnedView.SameProcess(new IntPtr(document),pid)
                && OwnedView.SameProcess(new IntPtr(log),pid));
        };
        before();
        Measure(f, delegate { action.Invoke(); },
            delegate {
                Thread.Sleep(500);
                var added = OwnedView.Run(pid,ticks,document,log,"unfocused");
                f.ListStage = "window_count";
                Require(added.Windows == 3);
                f.ListStage = "ownership";
                Require(added.Attributed && added.Candidate > 0);
                f.ListStage = "focus";
                Require(added.Focused);
                target = new IntPtr(added.Candidate);
                clock.Start();
                guard();
                f.ListStage = "root";
                root = AutomationElement.FromHandle(target);
                guard();
                Require(root.Current.NativeWindowHandle == target.ToInt32());
                f.ListStage = "controls";
                var marks = new HashSet<string>();
                int count = 0;
                try { Buttons(root,pid,0,guard,marks,ref count); }
                catch(TimeoutException) { f.ListStage = "timeout"; throw; }
                finally { f.Counts = marks.Count; }
            },
            delegate {
                var table = new TableFacts();
                DeviceTable.Scan(root,pid,0,table,guard,true);
                guard();
                f.Grids=table.Grids; f.Tables=table.Tables; f.First=table.First;
                f.Second=table.Second; f.Private=table.Private;
            },
            delegate { closing=true; clock.Restart(); },
            delegate {
                var check = OwnedView.Run(pid,ticks,document,log,"unfocused");
                Require(check.Attributed && check.Focused && check.Candidate == target.ToInt64());
                guard();
                f.ReleaseStage = "pattern";
                var window = (WindowPattern)root.GetCurrentPattern(WindowPattern.Pattern);
                guard();
                f.ReleaseStage = "close";
                window.Close();
            },
            delegate {
                Thread.Sleep(400);
                return OwnedView.Run(pid,ticks,document,log,"restored").Status == "VERIFIED";
            });
    }

    public static ListFacts Run(int pid, long ticks, long document, long log) {
        var f = new ListFacts();
        f.Menu = ViewMenu.Observe(pid,ticks,document,log,
            (item,guard,quiet) => Visit(f,item,guard,quiet,pid,ticks,document,log));
        return f;
    }
}
