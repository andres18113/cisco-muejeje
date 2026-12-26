// Single autonomous visit to the list. No device row action or application access.
public sealed class ListFacts {
    public MenuFacts Menu;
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

    static void Visit(ListFacts f, AutomationElement item, Action before, Func<bool> quiet, int pid, long ticks,
                      long document, long log) {
        before();
        var action = (InvokePattern)item.GetCurrentPattern(InvokePattern.Pattern);
        before();
        f.Requested = true;
        action.Invoke();
        Thread.Sleep(500);
        var added = OwnedView.Run(pid,ticks,document,log,"unfocused");
        Require(added.Attributed && added.Focused && added.Windows == 3 && added.Candidate > 0);
        var target = new IntPtr(added.Candidate);
        var clock = Stopwatch.StartNew();
        bool closing = false;
        Action guard = delegate {
            Require((closing || quiet()) && clock.ElapsedMilliseconds < 5000 && GetForegroundWindow() == target
                && OwnedView.SameProcess(target,pid) && OwnedView.SameProcess(new IntPtr(document),pid)
                && OwnedView.SameProcess(new IntPtr(log),pid));
        };
        guard();
        var root = AutomationElement.FromHandle(target);
        guard();
        Require(root.Current.NativeWindowHandle == target.ToInt32());
        var marks = new HashSet<string>();
        int count = 0;
        Buttons(root,pid,0,guard,marks,ref count);
        f.Counts = marks.Count;
        Require(f.Counts == 4);
        f.Bound = true;
        try {
            var table = new TableFacts();
            DeviceTable.Scan(root,pid,0,table,guard,true);
            guard();
            f.Grids=table.Grids; f.Tables=table.Tables; f.First=table.First;
            f.Second=table.Second; f.Private=table.Private;
        } finally {
            closing = true;
            var check = OwnedView.Run(pid,ticks,document,log,"unfocused");
            Require(check.Attributed && check.Focused && check.Candidate == added.Candidate);
            guard();
            var window = (WindowPattern)root.GetCurrentPattern(WindowPattern.Pattern);
            guard();
            window.Close();
            Thread.Sleep(400);
            f.Closed = OwnedView.Run(pid,ticks,document,log,"restored").Status == "VERIFIED";
        }
    }

    public static ListFacts Run(int pid, long ticks, long document, long log) {
        var f = new ListFacts();
        f.Menu = ViewMenu.Observe(pid,ticks,document,log,
            (item,guard,quiet) => Visit(f,item,guard,quiet,pid,ticks,document,log));
        return f;
    }
}
