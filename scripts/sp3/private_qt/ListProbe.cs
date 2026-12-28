// Passive by default. Only the separate recipient experiment supplies a row action.
public sealed class CellFacts {
    public bool Enabled, Invoke, Select, Focusable;
}

public sealed class ListFacts {
    public MenuFacts Menu;
    public CellFacts RecipientName, RecipientModel;
    public string ListStage = "not_requested", ReleaseStage = "not_bound";
    public bool Requested, Bound, Closed;
    public int Counts, Grids, Tables, First, Second, Private;
}

public static class ListProbe {
    static void Require(bool value) {
        if (!value) throw new InvalidOperationException();
    }

    internal static CellFacts Properties(Func<AutomationProperty,object> read) {
        Func<AutomationProperty,bool> flag = delegate(AutomationProperty key) {
            Require(false.Equals(read(AutomationElement.IsPasswordProperty)));
            object value = read(key);
            Require(value is bool);
            return (bool)value;
        };
        return new CellFacts {
            Enabled = flag(AutomationElement.IsEnabledProperty),
            Invoke = flag(AutomationElement.IsInvokePatternAvailableProperty),
            Select = flag(AutomationElement.IsSelectionItemPatternAvailableProperty),
            Focusable = flag(AutomationElement.IsKeyboardFocusableProperty)
        };
    }

    static CellFacts Inspect(AutomationElement node, GridPattern grid, int row, int column,
                             int pid, Action guard, WorkspaceScope scope) {
        var cell = DeviceTable.Cell(node,grid,row,column,pid,guard);
        string expected = column == 0 ? scope.RecipientName : "PC-PT";
        Require(DeviceTable.Label(cell,pid,guard) == expected);
        var facts = Properties(delegate(AutomationProperty key) {
            guard();
            return cell.GetCurrentPropertyValue(key,true);
        });
        var current = DeviceTable.Cell(node,grid,row,column,pid,guard);
        Require(Automation.Compare(current,cell) && DeviceTable.Label(current,pid,guard) == expected);
        return facts;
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
                                 Action startCleanup, Action close, Func<bool> confirmed, WorkerDiagnostic diagnostic) {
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
            diagnostic.Stop("timeout");
            f.ListStage = "timeout";
        } catch (Exception error) {
            diagnostic.Capture(error);
            throw;
        } finally {
            diagnostic.Step("list_release");
            f.ReleaseStage = "recheck";
            startCleanup();
            close();
            f.ReleaseStage = "confirmation";
            if (confirmed()) {
                f.Closed = true;
                f.ReleaseStage = "closed";
            } else diagnostic.Stop("release");
        }
    }

    static void Visit(ListFacts f, AutomationElement item, Action before, Func<bool> quiet, int pid, long ticks,
                      long document, long log, Action<Action,IntPtr> recipient, ClickFacts click, WorkspaceScope scope, WorkerDiagnostic diagnostic) {
        diagnostic.Step("list");
        before();
        var action = (InvokePattern)item.GetCurrentPattern(InvokePattern.Pattern);
        var target = IntPtr.Zero;
        AutomationElement root = null;
        var clock = new Stopwatch();
        bool closing = false;
        Action guard = delegate {
            if (clock.ElapsedMilliseconds >= (closing ? 2500 : 5000)) throw new TimeoutException();
            if (!closing && !quiet()) {
                f.ListStage = "desktop";
                throw new InvalidOperationException();
            }
            if (!OwnedView.Ready(target,pid)) {
                if (!closing) f.ListStage = "desktop";
                throw new InvalidOperationException();
            }
            Require(OwnedView.SameProcess(target,pid) && OwnedView.SameProcess(new IntPtr(document),pid)
                && OwnedView.SameProcess(new IntPtr(log),pid));
        };
        before();
        scope.RequirePermission();
        Measure(f, delegate { action.Invoke(); },
            delegate {
                Thread.Sleep(500);
                var added = OwnedView.Run(pid,ticks,document,log,"list");
                f.ListStage = "window_count";
                Require(added.Windows == 3);
                f.ListStage = "ownership";
                Require(added.Attributed && added.Candidate > 0);
                f.ListStage = "desktop";
                Require(OwnedView.Ready(new IntPtr(added.Candidate),pid));
                target = new IntPtr(added.Candidate);
                clock.Start();
                guard();
                f.ListStage = "root";
                root = AutomationElement.FromHandle(target);
                guard();
                Require(root.Current.NativeWindowHandle == target.ToInt32());
                diagnostic.Step("controls");
                f.ListStage = "controls";
                var marks = new HashSet<string>();
                int count = 0;
                try { Buttons(root,pid,0,guard,marks,ref count); }
                catch(TimeoutException) { f.ListStage = "timeout"; throw; }
                finally { f.Counts = marks.Count; }
            },
            delegate {
                diagnostic.Step("grid");
                var table = new TableFacts();
                CellFacts name = null, model = null;
                Action activate = null;
                try {
                    DeviceTable.Scan(root,pid,0,table,guard,scope,delegate(AutomationElement node, GridPattern grid, int row) {
                        diagnostic.Step("cell");
                        name = Inspect(node,grid,row,0,pid,guard,scope);
                        model = Inspect(node,grid,row,1,pid,guard,scope);
                        diagnostic.Step("grid");
                        if (!name.Enabled || !name.Invoke) return;
                        var original = DeviceTable.Cell(node,grid,row,0,pid,guard);
                        activate = delegate {
                            guard();
                            var view = OwnedView.Run(pid,ticks,document,log,"list");
                            Require(view.Attributed && view.Candidate == target.ToInt64());
                            guard();
                            Require(DeviceTable.Match(node,grid,pid,guard,scope,new TableFacts())==row);
                            var cell = DeviceTable.Cell(node,grid,row,0,pid,guard);
                            Require(Automation.Compare(original,cell) && DeviceTable.Label(cell,pid,guard) == scope.RecipientName);
                            guard();
                            if (recipient==null) {
                                scope.RequirePermission();
                                var verified=Inspect(node,grid,row,0,pid,guard,scope);
                                Require(verified.Enabled && verified.Invoke);
                                guard();
                                if (!verified.Select || !DeviceTable.Unselected(cell.GetCurrentPropertyValue(
                                    SelectionItemPattern.IsSelectedProperty,true))) diagnostic.Stop("selection");
                                return;
                            }
                            diagnostic.Step("click");
                            var perform = DirectedName.Prepare(click,cell,target,pid,guard,scope,diagnostic);
                            if (perform == null) return;
                            guard();
                            Require(cell.Current.IsEnabled && DeviceTable.Label(cell,pid,guard) == scope.RecipientName);
                            guard();
                            recipient(perform,target);
                        };
                    });
                    guard();
                    if (!scope.Actionable(table)) {
                        diagnostic.Stop(table.Grids!=1 ? "ambiguous" : table.Private!=0 ? "private" :
                            table.Tables==0 ? "shape" : "inventory");
                        return;
                    }
                    diagnostic.Step("cell");
                    if (activate==null) { diagnostic.Stop("unavailable"); return; }
                    activate();
                } finally { Retain(f,table,name,model,scope,diagnostic); }
            },
            delegate { closing=true; clock.Restart(); },
            delegate {
                var check = OwnedView.Run(pid,ticks,document,log,"list");
                Require(check.Attributed && check.Candidate == target.ToInt64());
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
            },diagnostic);
    }

    internal static void Retain(ListFacts f,TableFacts table,CellFacts name,CellFacts model,
                                WorkspaceScope scope,WorkerDiagnostic diagnostic) {
        f.Grids=table.Grids; f.Tables=table.Tables; f.First=table.First;
        f.Second=table.Second; f.Private=table.Private;
        diagnostic.Rows=table.Rows; diagnostic.Columns=table.Columns;
        diagnostic.Matched=table.Matched; diagnostic.Shapes=table.Shapes;
        if (table.Tables==1 && table.First==1 && table.Second==1 &&
            (scope==WorkspaceScope.Empty || table.Private==0)) {
            f.RecipientName=name; f.RecipientModel=model;
        }
    }

    internal static ListFacts Observe(int pid, long ticks, long document, long log,
                                      Action<Action,IntPtr> recipient, ClickFacts click, WorkspaceScope scope, WorkerDiagnostic diagnostic) {
        Require(scope.Inspection==(recipient==null) && scope.Inspection==(click==null));
        var f = new ListFacts();
        diagnostic.Step("menu");
        f.Menu = ViewMenu.Observe(pid,ticks,document,log,scope,
            (item,guard,quiet) => Visit(f,item,guard,quiet,pid,ticks,document,log,recipient,click,scope,diagnostic),
            diagnostic);
        if (!f.Requested) diagnostic.Stop("unavailable");
        else if (!f.Closed || !f.Menu.Restored) diagnostic.Stop("release");
        return f;
    }
}
