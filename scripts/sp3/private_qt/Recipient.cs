// Private fixture only. The parent performs the independent IPC read.
public class RecipientFacts {
    public ListFacts List;
    public TabFacts Tab;
    public bool Attempted, Returned, Shown, Confirmed, CloseReturned, Released;
}

public sealed class ClickResult : RecipientFacts {
    public ClickFacts Click = new ClickFacts();
}

public static class Recipient {
    static IntPtr Dialog(int pid, long ticks, IntPtr main, IntPtr log, IntPtr list) {
        if (!OwnedView.Owned(pid,ticks,main)) return IntPtr.Zero;
        var visible=OwnedView.Visible(pid);
        var original=new HashSet<IntPtr>{main,log,list};
        if (visible.Count!=4 || original.Count!=3 || !original.IsSubsetOf(visible)) return IntPtr.Zero;
        visible.ExceptWith(original);
        var h=IntPtr.Zero;
        foreach (var candidate in visible) h=candidate;
        if (!OwnedView.Ready(h,pid)) return IntPtr.Zero;
        if (h == IntPtr.Zero || !OwnedView.SameProcess(h,pid)) return IntPtr.Zero;
        var owner = OwnedView.GetWindow(h,4);
        return owner == IntPtr.Zero || owner == main || owner == list ? h : IntPtr.Zero;
    }

    internal static void Visit(RecipientFacts facts, Action invoke, Func<IntPtr> dialog,
                               Func<string> sample, Action<IntPtr,bool> close, Func<bool> restored) {
        if (facts.Attempted) throw new InvalidOperationException();
        facts.Attempted = true;
        invoke();
        facts.Returned = true;
        var first = dialog();
        facts.Shown = first != IntPtr.Zero;
        var state = sample();
        if (facts.Shown) {
            if ((state != "recipient" && state != "unfocused") || first != dialog()) return;
            facts.Confirmed = true;
            close(first,state=="recipient");
            facts.CloseReturned = true;
        } else if (state != "absent" || dialog() != IntPtr.Zero) return;
        facts.Released = restored() && restored();
    }

    public static ClickResult ClickName(int pid, long ticks, long document, long log) {
        OwnedView.Bind(pid,ticks,new IntPtr(document),new IntPtr(log));
        return Click(pid,ticks,document,log,WorkspaceScope.Empty);
    }

    internal static ClickResult Click(int pid, long ticks, long document, long log, WorkspaceScope scope) {
        scope.RequirePermission();
        var facts = new ClickResult();
        var previous = DirectedName.SetThreadDpiAwarenessContext(new IntPtr(-4));
        if (previous == IntPtr.Zero) throw new InvalidOperationException();
        try { Observe(pid,ticks,document,log,facts,facts.Click,scope); }
        finally {
            if (DirectedName.SetThreadDpiAwarenessContext(previous) == IntPtr.Zero)
                throw new InvalidOperationException();
        }
        return facts;
    }

    static RecipientFacts Observe(int pid, long ticks, long document, long log,
                                  RecipientFacts facts, ClickFacts click, WorkspaceScope scope) {
        var main = new IntPtr(document);
        var logger = new IntPtr(log);
        facts.List = ListProbe.Observe(pid,ticks,document,log,delegate(Action perform,IntPtr list) {
            Func<IntPtr> check = () => Dialog(pid,ticks,main,logger,list);
            Visit(facts, delegate { perform(); Thread.Sleep(650); }, check,
                delegate {
                    Console.Out.WriteLine("observe");
                    Console.Out.Flush();
                    return Console.In.ReadLine();
                },
                delegate(IntPtr h,bool focused) {
                    if (check() != h) throw new InvalidOperationException();
                    if (click.Bound && click.Down && click.Up && click.CaptureFree &&
                        (scope == WorkspaceScope.Empty || focused) && scope.CanProceed())
                        facts.Tab=DesktopTab.Probe(pid,h,check,scope);
                    if (check()!=h) throw new InvalidOperationException();
                    var root = AutomationElement.FromHandle(h);
                    if (root.Current.NativeWindowHandle != h.ToInt32() || root.Current.ProcessId != pid ||
                        !false.Equals(root.GetCurrentPropertyValue(AutomationElement.IsPasswordProperty,true)))
                        throw new InvalidOperationException();
                    var window = (WindowPattern)root.GetCurrentPattern(WindowPattern.Pattern);
                    if (check() != h) throw new InvalidOperationException();
                    window.Close();
                },
                delegate {
                    Thread.Sleep(400);
                    var view = OwnedView.Run(pid,ticks,document,log,"list");
                    return view.Attributed && view.Candidate == list.ToInt64();
                });
        }, click, scope);
        return facts;
    }
}
