// Read only the public name and model columns of the owned Workspace List.
public sealed class TableFacts {
    public int Nodes, Grids, Tables, First, Second, Private;
    public string Reason = "incomplete";
    internal int Rows=-1, Columns=-1, Matched;
    // Bound on the original complete scan. These local references and labels
    // never enter the diagnostic or PowerShell result.
    internal AutomationElement[] NameCells;
    internal string[] Names;
    internal readonly List<int> Shapes=new List<int>();
    static int Bounded(int n) { return Math.Min(193,Math.Max(-1,n)); }
    internal void Dimension(int rows,int columns,bool candidate) {
        if (Shapes.Count<16) {
            Shapes.Add(Bounded(rows));
            Shapes.Add(Bounded(columns));
        }
        if (Grids==1 || (candidate && Tables==0)) {
            Rows=Bounded(rows);
            Columns=Bounded(columns);
        }
    }
}

// The empty launcher compiles only this closed two-PC scope. Configured
// inventory constructors and the mail continuation live in a separate unit.
internal sealed partial class WorkspaceScope {
    readonly Dictionary<string,string> inventory;
    readonly Func<bool> active;
    internal readonly string RecipientName, Sender, Profile;
    bool allowed;
    internal bool Inspection { get; private set; }
    // Only the public worker supplies a batch. The original profiles keep
    // their visibility requirement for every cell, including passive reads.
    internal string[][] Batch { get; private set; }
    internal static readonly WorkspaceScope Empty = new WorkspaceScope("SP3B",null,null,()=>true,
        new Dictionary<string,string> {{"SP3A","PC-PT"},{"SP3B","PC-PT"}});

    WorkspaceScope(string recipient, string sender, string profile, Func<bool> proceed,
                   Dictionary<string,string> expected) {
        RecipientName=recipient; Sender=sender; Profile=profile;
        active=proceed; inventory=expected; allowed=profile==null;
    }
    internal bool CanProceed() { return allowed && active(); }
    internal void RequirePermission() {
        if (!CanProceed()) throw new InvalidOperationException();
    }

    internal bool Shape(int rows, int width) {
        return rows==inventory.Count && (width==5 || width==7);
    }
    internal int Match(int rows, int width, Func<int,string> name, Func<int,string> model, TableFacts facts) {
        if (!Shape(rows,width)) return -1;
        var seen=new HashSet<string>(StringComparer.Ordinal);
        int target=-1;
        for (int i=0; i<rows; ++i) {
            string key=name(i), kind=model(i), expected;
            // Keep even the partial counts of the original two-PC observation.
            if (this==Empty) DeviceTable.Count(facts,key,kind);
            if (key==null || !inventory.TryGetValue(key,out expected) || expected!=kind || !seen.Add(key)) {
                if (this==Empty) continue;
                return -1;
            }
            facts.Matched=Math.Max(facts.Matched,seen.Count);
            if (key==RecipientName && kind=="PC-PT") target=i;
        }
        if (seen.Count!=rows || target<0) return -1;
        if (this!=Empty) { ++facts.First; ++facts.Second; }
        return target;
    }
    internal bool Actionable(TableFacts facts) {
        if (facts.Tables!=1 || facts.First!=1 || facts.Second!=1) return false;
        if (this==Empty || (facts.Grids==1 && facts.Private==0)) return true;
        // A1-29 exposed two auxiliary grids and one skipped node. Neither
        // grants access. Only an exact, public, unambiguous table may act.
        if (facts.Grids!=3 || facts.Private!=1 || facts.Shapes.Count!=6 ||
            facts.Matched!=inventory.Count) return false;
        int candidates=0;
        for (int i=0;i<facts.Shapes.Count;i+=2) {
            int rows=facts.Shapes[i], width=facts.Shapes[i+1];
            if (rows<0 || rows>192 || width<0 || width>192) return false;
            if (Shape(rows,width)) {
                if (rows!=facts.Rows || width!=facts.Columns) return false;
                ++candidates;
            }
        }
        return candidates==1;
    }
}

public static class DeviceTable {
    internal sealed class HiddenCell : InvalidOperationException { }
    internal static bool Unselected(object value) { return false.Equals(value); }
    internal static void RequireVisible(object offscreen) {
        if (!false.Equals(offscreen)) throw new HiddenCell();
    }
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

    internal static AutomationElement Cell(AutomationElement grid, GridPattern pattern, int row, int col, int pid, Action guard,
                                           bool visible=true) {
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
        if (visible) RequireVisible(item.GetCurrentPropertyValue(AutomationElement.IsOffscreenProperty,true));
        guard();
        return item;
    }

    internal static string Label(AutomationElement item, int pid, Action guard) {
        Require(Public(item,pid,guard), "cell");
        guard();
        return item.GetCurrentPropertyValue(AutomationElement.NameProperty,true) as string;
    }

    internal static int Match(AutomationElement node, GridPattern grid, int pid, Action guard,
                              WorkspaceScope scope, TableFacts facts) {
        guard();
        int width=grid.Current.ColumnCount, rows=grid.Current.RowCount;
        // ListProbe separately requires both recipient cells visible and stable
        // before preparing any directed input. Passive rows may be clipped.
        bool visible=scope.Batch==null;
        if(!visible && scope.Shape(rows,width)) {
            facts.NameCells=new AutomationElement[rows];
            facts.Names=new string[rows];
        }
        int target=scope.Match(rows,width,
            delegate(int i) {
                var cell=Cell(node,grid,i,0,pid,guard,visible);
                var name=Label(cell,pid,guard);
                if(!visible) { facts.NameCells[i]=cell;facts.Names[i]=name; }
                return name;
            },
            i=>Label(Cell(node,grid,i,1,pid,guard,visible),pid,guard),facts);
        guard();
        Require(grid.Current.RowCount==rows && grid.Current.ColumnCount==width,"cell");
        return target;
    }

    internal static void Scan(AutomationElement node, int pid, int depth, TableFacts f, Action guard,
                              WorkspaceScope scope, Action<AutomationElement,GridPattern,int> recipient) {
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
            int rows=grid.Current.RowCount;
            bool candidate=scope.Shape(rows,width);
            f.Dimension(rows,width,candidate);
            if (candidate) {
                ++f.Tables;
                int target=Match(node,grid,pid,guard,scope,f);
                if (target>=0 && f.Tables==1) recipient(node,grid,target);
                guard();
                Require(scope.Shape(grid.Current.RowCount,width) && grid.Current.ColumnCount==width,"cell");
            }
            return;
        }
        if (type != ControlType.Window && type != ControlType.Pane && type != ControlType.Group &&
            type != ControlType.Custom && type != ControlType.Tab && type != ControlType.TabItem) return;
        var walker = TreeWalker.RawViewWalker;
        guard();
        var child = walker.GetFirstChild(node);
        while (child != null) {
            Scan(child,pid,depth+1,f,guard,scope,recipient);
            guard();
            child = walker.GetNextSibling(child);
        }
    }

}
