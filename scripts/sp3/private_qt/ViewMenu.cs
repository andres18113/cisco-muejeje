// One private View menu. Only the separate ListProbe may request a child action.
public sealed class MenuFacts {
    public string Stage = "identity";
    public bool Attempted, Expanded, Restored, PrivateDesktop;
    public int Items, HelpMatches, Labels, Invokable, Shortcuts, Matches;
}

public static class ViewMenu {
    static void Require(bool ok) {
        if (!ok) throw new InvalidOperationException();
    }

    // A thrown Expand may have opened the menu. Never repeat either effect.
    internal static void BeginRestore(Stopwatch timer) { timer.Restart(); }

    internal static void Measure(MenuFacts f, Action expand, Func<bool> expanded,
                                 Action scan, Action collapse, Func<bool> collapsed,
                                 Func<bool> original, Action beginCleanup) {
        f.Stage = "expand";
        f.Attempted = true;
        try {
            expand();
            if (!expanded()) return;
            f.Expanded = true;
            f.Stage = "scan";
            scan();
            f.Stage = "observed";
        } finally {
            beginCleanup();
            if (expanded()) collapse();
            if (collapsed() && original()) {
                Thread.Sleep(150);
                f.Restored = collapsed() && original();
            }
        }
    }

    static IEnumerable<AutomationElement> Children(AutomationElement node, Action guard) {
        var walker = TreeWalker.RawViewWalker;
        guard();
        var item = walker.GetFirstChild(node);
        for (int i = 0; item != null; ++i) {
            Require(i < 64);
            guard();
            yield return item;
            guard();
            item = walker.GetNextSibling(item);
        }
    }

    static object Read(AutomationElement e, AutomationProperty p, Action guard) {
        guard();
        return e.GetCurrentPropertyValue(p,true);
    }

    static bool Public(AutomationElement e, int pid, Action guard) {
        Require(pid.Equals(Read(e,AutomationElement.ProcessIdProperty,guard)));
        return false.Equals(Read(e,AutomationElement.IsPasswordProperty,guard));
    }

    static bool VisibleAction(AutomationElement e, Action guard) {
        return true.Equals(Read(e,AutomationElement.IsEnabledProperty,guard))
            && false.Equals(Read(e,AutomationElement.IsOffscreenProperty,guard));
    }

    static void Bars(AutomationElement node, int pid, Action guard, int depth,
                     ref int count, ref AutomationElement bar) {
        Require(depth <= 9 && ++count <= 192);
        if (!Public(node,pid,guard)) return;
        object t = Read(node,AutomationElement.ControlTypeProperty,guard);
        if (t == ControlType.MenuBar) {
            Require(bar == null && VisibleAction(node,guard));
            bar = node;
        } else if (t == ControlType.Pane || t == ControlType.Group || depth == 0 && t == ControlType.Window) {
            foreach (var child in Children(node,guard)) Bars(child,pid,guard,depth+1,ref count,ref bar);
        }
    }

    static bool View(AutomationElement item, int pid, Action guard) {
        Require(Public(item,pid,guard));
        if (Read(item,AutomationElement.ControlTypeProperty,guard) != ControlType.MenuItem ||
            !VisibleAction(item,guard)) return false;
        var name = Read(item,AutomationElement.NameProperty,guard);
        return "View".Equals(name) || "&View".Equals(name);
    }

    internal static bool Single(WorkspaceFacts rows) {
        return rows.Invokable == 1 && rows.Labels == 1 && rows.Matches == 1 && rows.Private == 0;
    }

    static void Scan(AutomationElement parent, int pid, Action guard, WorkspaceFacts rows, int depth,
                     ref AutomationElement candidate) {
        foreach (var item in Children(parent,guard)) {
            Require(Public(item,pid,guard));
            var t = Read(item,AutomationElement.ControlTypeProperty,guard);
            if (t == ControlType.Menu && depth == 0) {
                Scan(item,pid,guard,rows,1,ref candidate);
            } else if (t == ControlType.MenuItem) {
                int before = rows.Invokable;
                Workspace.Classify(rows,pid,depth+1,true, p => Read(item,p,guard));
                if (rows.Invokable > before) candidate = item;
                Require(rows.Private == 0 && rows.Actions <= 64);
            } else Require(t == ControlType.Separator);
        }
    }

    public static MenuFacts Run(int pid, long ticks, long document, long log) {
        return Observe(pid,ticks,document,log,WorkspaceScope.Empty,null);
    }

    internal static MenuFacts Observe(int pid, long ticks, long document, long log,
                                      WorkspaceScope scope, Action<AutomationElement,Action,Func<bool>> visit, WorkerDiagnostic diagnostic=null) {
        var f = new MenuFacts();
        var clock = Stopwatch.StartNew();
        var main = new IntPtr(document);
        Func<bool> original = () => OwnedView.Run(pid,ticks,document,log,"baseline").Status == "VERIFIED";
        try {
            Require(Thread.CurrentThread.GetApartmentState() == ApartmentState.MTA && original());
            f.Stage = "desktop";
            Func<bool> isolated = () => OwnedView.Ready(main,pid) && OwnedView.SameProcess(new IntPtr(log),pid);
            Require(isolated() && original());
            f.PrivateDesktop = true;
            bool restoring = false;
            Action guard = delegate {
                Require(clock.ElapsedMilliseconds < (restoring ? 2500 : 7500)
                    && isolated());
            };
            guard();
            f.Stage = "bar";
            var root = AutomationElement.FromHandle(main);
            Require(main.ToInt32().Equals(Read(root,AutomationElement.NativeWindowHandleProperty,guard)));
            AutomationElement bar = null, view = null;
            int count = 0;
            Bars(root,pid,guard,0,ref count,ref bar);
            Require(bar != null);
            f.Stage = "item";
            foreach (var item in Children(bar,guard)) if (View(item,pid,guard)) {
                Require(view == null);
                view = item;
            }
            Require(view != null);
            f.Stage = "state";
            guard();
            var pattern = (ExpandCollapsePattern)view.GetCurrentPattern(ExpandCollapsePattern.Pattern);
            Func<ExpandCollapseState> state = delegate {
                Require(View(view,pid,guard));
                guard();
                return pattern.Current.ExpandCollapseState;
            };
            Require(state() == ExpandCollapseState.Collapsed && original());
            guard();
            var rows = new WorkspaceFacts();
            guard();
            scope.RequirePermission();
            Measure(f, delegate { pattern.Expand(); Thread.Sleep(200); },
                () => state() == ExpandCollapseState.Expanded,
                delegate {
                    AutomationElement candidate = null;
                    Scan(view,pid,guard,rows,0,ref candidate);
                    Require(state() == ExpandCollapseState.Expanded);
                    if (visit!=null && !Single(rows) && diagnostic!=null) diagnostic.Stop("unavailable");
                    if (visit != null && Single(rows)) {
                        var check = new WorkspaceFacts();
                        Workspace.Classify(check,pid,1,true,p => Read(candidate,p,guard));
                        Require(Single(check) && Read(candidate,AutomationElement.ControlTypeProperty,guard) == ControlType.MenuItem);
                        guard();
                        visit(candidate,guard,() => OwnedView.SameProcess(main,pid));
                    }
                },
                delegate { guard(); pattern.Collapse(); Thread.Sleep(200); },
                () => state() == ExpandCollapseState.Collapsed, original,
                delegate {
                    if (diagnostic!=null && f.Stage=="observed") diagnostic.Step("menu_release");
                    restoring = true;
                    BeginRestore(clock);
                });
            if (f.Stage == "observed" && f.Restored) {
                f.HelpMatches=rows.HelpMatches; f.Items=rows.Actions; f.Labels=rows.Labels; f.Invokable=rows.Invokable;
                f.Shortcuts=rows.Shortcuts; f.Matches=rows.Matches;
            }
        } catch (Exception error) {
            if (diagnostic!=null) diagnostic.Capture(error);
        }
        if (!f.Attempted) f.Restored = original();
        return f;
    }
}
