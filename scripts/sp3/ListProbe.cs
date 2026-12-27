// Passive by default. Only the separate recipient experiment supplies a row action.
public sealed class CellFacts {
    public bool Enabled, Invoke, Select, Focusable;
}

public sealed class SelectionFacts {
    public bool? Selected, Focused;

    internal void Capture(object selected, object focused) {
        if (!(selected is bool) || !(focused is bool)) return;
        Selected=(bool)selected;
        Focused=(bool)focused;
    }
}

public sealed class ListFacts {
    public MenuFacts Menu;
    public CellFacts RecipientName, RecipientModel;
    public string ListStage = "not_requested", ReleaseStage = "not_bound";
    public bool Requested, Bound, Closed;
    public int Counts, Grids, Tables, First, Second, Private;
}

public static class ListProbe {
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();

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
                             int pid, Action guard) {
        var cell = DeviceTable.Cell(node,grid,row,column,pid,guard);
        string expected = column == 0 ? "SP3B" : "PC-PT";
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
                      long document, long log, Action<Action,IntPtr> recipient, SelectionFacts selection, ClickFacts click) {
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
                CellFacts name = null, model = null;
                Action activate = null;
                DeviceTable.Scan(root,pid,0,table,guard,delegate(AutomationElement node, GridPattern grid, int row) {
                    name = Inspect(node,grid,row,0,pid,guard);
                    model = Inspect(node,grid,row,1,pid,guard);
                    if (recipient == null || !name.Enabled || !(selection == null ? name.Invoke : name.Select)) return;
                    var original = DeviceTable.Cell(node,grid,row,0,pid,guard);
                    activate = delegate {
                        guard();
                        var view = OwnedView.Run(pid,ticks,document,log,"unfocused");
                        Require(view.Attributed && view.Focused && view.Candidate == target.ToInt64());
                        guard();
                        Require(grid.Current.RowCount == 2 && (grid.Current.ColumnCount == 5 || grid.Current.ColumnCount == 7));
                        for (int i=0; i<2; ++i) {
                            var pc = DeviceTable.Cell(node,grid,i,0,pid,guard);
                            Require(DeviceTable.Label(pc,pid,guard) == (i == row ? "SP3B" : "SP3A"));
                            var kind = DeviceTable.Cell(node,grid,i,1,pid,guard);
                            Require(DeviceTable.Label(kind,pid,guard) == "PC-PT");
                        }
                        var cell = DeviceTable.Cell(node,grid,row,0,pid,guard);
                        Require(Automation.Compare(original,cell) && DeviceTable.Label(cell,pid,guard) == "SP3B");
                        guard();
                        Action perform;
                        if (click != null) {
                            perform = DirectedName.Prepare(click,cell,target,pid,guard);
                            if (perform == null) return;
                        } else if (selection == null) {
                            var invoke = (InvokePattern)cell.GetCurrentPattern(InvokePattern.Pattern);
                            perform = invoke.Invoke;
                        } else {
                            var nameSelection = (SelectionItemPattern)cell.GetCurrentPattern(SelectionItemPattern.Pattern);
                            perform = delegate {
                                nameSelection.Select();
                                // Never chase a focus change or reactivate an uncertain item.
                                try {
                                    Thread.Sleep(120);
                                    var current = DeviceTable.Cell(node,grid,row,0,pid,guard);
                                    Require(Automation.Compare(cell,current) && DeviceTable.Label(current,pid,guard) == "SP3B");
                                    guard();
                                    object selected = current.GetCurrentPropertyValue(SelectionItemPattern.IsSelectedProperty,true);
                                    Require(DeviceTable.Label(current,pid,guard) == "SP3B");
                                    guard();
                                    object focused = current.GetCurrentPropertyValue(AutomationElement.HasKeyboardFocusProperty,true);
                                    guard();
                                    selection.Capture(selected,focused);
                                } catch (Exception) { /* Both observations remain unknown. */ }
                            };
                        }
                        guard();
                        Require(cell.Current.IsEnabled && DeviceTable.Label(cell,pid,guard) == "SP3B");
                        guard();
                        recipient(perform,target);
                    };
                });
                guard();
                bool pair = table.Tables == 1 && table.First == 1 && table.Second == 1;
                if (pair && activate != null) activate();
                f.Grids=table.Grids; f.Tables=table.Tables; f.First=table.First;
                f.Second=table.Second; f.Private=table.Private;
                if (pair) {
                    f.RecipientName=name; f.RecipientModel=model;
                }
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
        return Observe(pid,ticks,document,log,null);
    }

    internal static ListFacts Observe(int pid, long ticks, long document, long log,
                                      Action<Action,IntPtr> recipient, SelectionFacts selection = null, ClickFacts click = null) {
        var f = new ListFacts();
        f.Menu = ViewMenu.Observe(pid,ticks,document,log,
            (item,guard,quiet) => Visit(f,item,guard,quiet,pid,ticks,document,log,recipient,selection,click));
        return f;
    }
}
