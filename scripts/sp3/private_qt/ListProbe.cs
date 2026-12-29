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

public static partial class ListProbe {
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

    // The public batch may request one provider adjustment before any PC action.
    // An unavailable pattern is different from a failed or uncertain invocation.
    internal static bool RevealOnce(WindowFacts facts,Func<bool> visible,Func<Action> scroll,
                                     Func<Action> maximize,Action owner,Action settle) {
        Require(facts.Clipped==-1 && facts.Reveal=="none");
        facts.Clipped=visible() ? 0 : 1;
        if(facts.Clipped==0) return true;
        Action move=scroll();
        string method="scroll";
        if(move==null) { method="maximize";move=maximize(); }
        if(move==null) return false;
        owner();
        facts.Reveal=method;
        move();
        for(int i=0;i<6;i++) {
            settle();
            owner();
            if(visible()) return true;
        }
        return false;
    }

    // Only the public compilation supplies a wheel operation. Neither an
    // uncertain provider call nor a failed ScrollIntoView permits another action.
    static partial void MoveRows(WindowFacts facts,TableFacts table,AutomationElement node,GridPattern grid,
                                 IntPtr list,int pid,Action guard,Action owner,ref bool exposed);

    static bool Expose(WindowFacts facts,TableFacts table,AutomationElement root,AutomationElement node,GridPattern grid,
                       int row,IntPtr list,int pid,Action guard,Action owned,WorkspaceScope scope) {
        Require(scope.Batch!=null && row>=0 && row<32 && facts.Row==-1);
        facts.Row=row;
        AutomationElement clipped=null;
        WindowPattern window=null;
        Action owner=delegate {
            owned();
            Require(root.Current.ProcessId==pid && root.Current.NativeWindowHandle==list.ToInt32() &&
                    DirectedName.ActiveList(list,pid));
            scope.RequirePermission();
        };
        bool exposed=RevealOnce(facts,delegate {
            var name=DeviceTable.Cell(node,grid,row,0,pid,guard,false);
            var model=DeviceTable.Cell(node,grid,row,1,pid,guard,false);
            Require(DeviceTable.Label(name,pid,guard)==scope.RecipientName &&
                    DeviceTable.Label(model,pid,guard)=="PC-PT");
            clipped=!DirectedName.VisibleInList(name,node,list,pid,guard) ? name :
                !DirectedName.VisibleInList(model,node,list,pid,guard) ? model : null;
            return clipped==null;
        },delegate {
            object pattern;
            if(!clipped.TryGetCurrentPattern(ScrollItemPattern.Pattern,out pattern)) return null;
            return new Action(((ScrollItemPattern)pattern).ScrollIntoView);
        },delegate {
            object pattern;
            if(!root.TryGetCurrentPattern(WindowPattern.Pattern,out pattern)) return null;
            window=(WindowPattern)pattern;
            if(!window.Current.CanMaximize || window.Current.WindowVisualState!=WindowVisualState.Normal)
                return null;
            return new Action(()=>window.SetWindowVisualState(WindowVisualState.Maximized));
        },delegate {
            if(facts.Reveal=="none") {
                // Rebind the exact cell before spending the only visibility action.
                var name=DeviceTable.Cell(node,grid,row,0,pid,guard,false);
                var model=DeviceTable.Cell(node,grid,row,1,pid,guard,false);
                Require(DeviceTable.Label(name,pid,guard)==scope.RecipientName &&
                        DeviceTable.Label(model,pid,guard)=="PC-PT" &&
                        (Automation.Compare(clipped,name) || Automation.Compare(clipped,model)) &&
                        !DirectedName.VisibleInList(clipped,node,list,pid,guard));
            }
            owner();
        },()=>Thread.Sleep(120));
        if(exposed || facts.Reveal=="scroll") return exposed;
        owner();
        if(facts.Reveal=="maximize" && (window==null ||
            window.Current.WindowVisualState!=WindowVisualState.Maximized)) return false;
        MoveRows(facts,table,node,grid,list,pid,guard,owner,ref exposed);
        return exposed && facts.Changed==facts.Steps;
    }

    static void RecheckTable(TableFacts table,AutomationElement root,AutomationElement node,int row,int pid,Action guard,
                              WorkspaceScope scope) {
        var fresh=new TableFacts();
        bool same=false;
        DeviceTable.Scan(root,pid,0,fresh,guard,scope,delegate(AutomationElement candidate,GridPattern grid,int current) {
            same=row==current && Automation.Compare(candidate,node);
        });
        Require(same && scope.Actionable(fresh));
        Require(fresh.Names.Length==table.Names.Length);
        for(int i=0;i<fresh.Names.Length;i++) Require(fresh.Names[i]==table.Names[i]);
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
            // Two complete inventory passes, including up to 32 public rows.
            if (clock.ElapsedMilliseconds >= (closing ? 2500 : scope.Batch==null ? 5000 : 22000))
                throw new TimeoutException();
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
                        var batch=diagnostic.Window;
                        AutomationElement original=null;
                        Action inspect=delegate {
                            diagnostic.Step("cell");
                            name=Inspect(node,grid,row,0,pid,guard,scope);
                            model=Inspect(node,grid,row,1,pid,guard,scope);
                            diagnostic.Step("grid");
                            if(name.Enabled && name.Invoke) original=DeviceTable.Cell(node,grid,row,0,pid,guard);
                        };
                        if(batch==null) {
                            inspect();
                            if(original==null) return;
                        }
                        Action owned=delegate {
                            guard();
                            var view = OwnedView.Run(pid,ticks,document,log,"list");
                            Require(view.Attributed && view.Candidate == target.ToInt64());
                            guard();
                        };
                        // Invoke only after the full scan proved one exact table.
                        activate = delegate {
                            owned();
                            if(batch!=null) {
                                diagnostic.Step("cell");
                                if(!Expose(batch,table,root,node,grid,row,target,pid,guard,owned,scope)) {
                                    diagnostic.Stop("bounds");return;
                                }
                                inspect();
                                if(original==null || !name.Select) { diagnostic.Stop("unavailable");return; }
                            }
                            if(batch!=null && (batch.Reveal!="none" || batch.Steps!=0))
                                RecheckTable(table,root,node,row,pid,guard,scope);
                            else Require(DeviceTable.Match(node,grid,pid,guard,scope,new TableFacts())==row);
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
                            Action exact=delegate {
                                owned();
                                var a=DeviceTable.Cell(node,grid,row,0,pid,guard);
                                var b=DeviceTable.Cell(node,grid,row,1,pid,guard);
                                Require(Automation.Compare(a,cell) && DeviceTable.Label(a,pid,guard)==scope.RecipientName &&
                                        DeviceTable.Label(b,pid,guard)=="PC-PT");
                            };
                            if(batch!=null) batch.Selection=delegate {
                                scope.RequirePermission();
                                exact();
                                object selected=cell.GetCurrentPropertyValue(SelectionItemPattern.IsSelectedProperty,true);
                                return true.Equals(selected) ? 1 : false.Equals(selected) ? 0 : -1;
                            };
                            var perform = DirectedName.Prepare(click,cell,target,pid,guard,scope,diagnostic,
                                                              batch==null ? null : node,exact);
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
        if (scope.Actionable(table)) {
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
