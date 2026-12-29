// Compiled with OwnedView.cs for the credential-free Workspace List only.
public sealed class TableFacts {
    public int Nodes, Grids, Tables, First, Second, Private;
    public string Reason = "incomplete";
}

public static class DeviceTable {
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();

    static void Require(bool value, string reason) {
        if (!value) throw new InvalidOperationException(reason);
    }

    static bool Public(AutomationElement node, int pid, Action guard) {
        guard();
        Require(node.Current.ProcessId == pid, "identity");
        guard();
        return false.Equals(node.GetCurrentPropertyValue(AutomationElement.IsPasswordProperty,true));
    }

    internal static void Count(TableFacts f, string name, string model) {
        if (model != "PC-PT") return;
        if (name == "SP3A") ++f.First;
        if (name == "SP3B") ++f.Second;
    }

    internal static AutomationElement Cell(AutomationElement grid, GridPattern pattern, int row, int col, int pid, Action guard) {
        guard();
        var item = pattern.GetItem(row, col);
        Require(item != null && Public(item,pid,guard), "cell");
        guard();
        object projection;
        Require(item.TryGetCurrentPattern(GridItemPattern.Pattern, out projection), "cell");
        var data = ((GridItemPattern)projection).Current;
        guard();
        Require(data.Row == row && data.Column == col && Automation.Compare(data.ContainingGrid, grid), "cell");
        guard();
        Require(false.Equals(item.GetCurrentPropertyValue(AutomationElement.IsOffscreenProperty,true)), "cell");
        guard();
        return item;
    }

    internal static string Label(AutomationElement item, int pid, Action guard) {
        Require(Public(item,pid,guard), "cell");
        guard();
        return item.GetCurrentPropertyValue(AutomationElement.NameProperty,true) as string;
    }

    internal static void Scan(AutomationElement node, int pid, int depth, TableFacts f, Action guard,
                              Action<AutomationElement,GridPattern,int> recipient = null) {
        Require(++f.Nodes <= 192 && depth <= 9, "limit");
        if (!Public(node,pid,guard)) { ++f.Private; return; }
        guard();
        var type = node.Current.ControlType;
        if (type == ControlType.Edit || type == ControlType.Document || type == ControlType.Text ||
            type == ControlType.Button || type == ControlType.ComboBox || type == ControlType.Menu) return;
        guard();
        object projection;
        if (node.TryGetCurrentPattern(GridPattern.Pattern, out projection)) {
            ++f.Grids;
            var grid = (GridPattern)projection;
            guard();
            int width = grid.Current.ColumnCount;
            if (grid.Current.RowCount == 2 && (width == 5 || recipient != null && width == 7)) {
                ++f.Tables;
                int target = -1;
                for (int i=0; i<2; ++i) {
                    string name = Label(Cell(node,grid,i,0,pid,guard),pid,guard);
                    string model = Label(Cell(node,grid,i,1,pid,guard),pid,guard);
                    Count(f,name,model);
                    if (name == "SP3B" && model == "PC-PT") target = i;
                }
                if (recipient != null && f.Tables == 1 && f.First == 1 && f.Second == 1 && target >= 0)
                    recipient(node,grid,target);
                guard();
                Require(grid.Current.RowCount == 2 && grid.Current.ColumnCount == width,"cell");
            }
            return;
        }
        if (type != ControlType.Window && type != ControlType.Pane && type != ControlType.Group &&
            type != ControlType.Custom && type != ControlType.Tab && type != ControlType.TabItem) return;
        var walker = TreeWalker.RawViewWalker;
        guard();
        var child = walker.GetFirstChild(node);
        while (child != null) {
            Scan(child,pid,depth+1,f,guard,recipient);
            guard();
            child = walker.GetNextSibling(child);
        }
    }

    static void Check(int pid, long ticks, long document, long log, long list) {
        var view = OwnedView.Run(pid,ticks,document,log,"unfocused");
        Require(view.Attributed && view.Windows == 3 && view.Candidate == list,"identity");
        Require(view.Focused,"focus");
    }

    public static TableFacts Run(int pid, long ticks, long document, long log, long list) {
        var target = new IntPtr(list);
        var watch = Stopwatch.StartNew();
        try {
            Require(Thread.CurrentThread.GetApartmentState() == ApartmentState.MTA,"identity");
            Check(pid,ticks,document,log,list);
            Action guard = delegate {
                Require(watch.ElapsedMilliseconds < 10000,"deadline");
                Require(OwnedView.SameProcess(target,pid) && OwnedView.SameProcess(new IntPtr(document),pid)
                    && OwnedView.SameProcess(new IntPtr(log),pid),"identity");
                Require(GetForegroundWindow() == target,"focus");
            };
            guard();
            var root = AutomationElement.FromHandle(target);
            Require(Public(root,pid,guard) && root.Current.NativeWindowHandle == target.ToInt32(),"identity");
            guard();
            Require("Workspace List".Equals(root.GetCurrentPropertyValue(AutomationElement.NameProperty,true)),"identity");
            var f = new TableFacts();
            Scan(root,pid,0,f,guard);
            guard();
            Check(pid,ticks,document,log,list);
            guard();
            if (f.Tables == 1 && f.First == 1 && f.Second == 1 && f.Private == 0) f.Reason = "pair";
            return f;
        } catch (Exception ex) {
            switch(ex.Message) {
                case "focus": case "identity": case "limit": case "cell": case "deadline":
                    return new TableFacts {Reason=ex.Message};
                default: return new TableFacts {Reason="provider"};
            }
        }
    }
}
