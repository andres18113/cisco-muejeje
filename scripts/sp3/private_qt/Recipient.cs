// Fixed phases and aggregate observations only. Keep the first failure through release.
public sealed class WorkerDiagnostic {
    internal WindowFacts Window { get; set; }
    public string Profile="Empty", Phase="bind", Cause="none";
    public int Rows=-1, Columns=-1, Matched;
    public List<int> Shapes=new List<int>();
    public bool ObserveAttempted, ObserveReturned, DpiEntered, DpiRestored;
    internal void Step(string phase) {
        if (Cause=="none") Phase=phase;
    }
    internal bool Stop(string cause) {
        if (Cause=="none") Cause=cause;
        return false;
    }
    internal void Capture(Exception error) {
        Stop(error is DeviceTable.HiddenCell ? "bounds" :
             error is TimeoutException ? "timeout" :
             error is UnauthorizedAccessException || error is System.Security.SecurityException ? "access" :
             Phase=="bind" ? "identity" : "exception");
    }
    internal void Finish(bool complete) {
        if (complete) Step("complete");
        else Stop("incomplete");
    }
}

// Private fixture only. The parent performs the independent IPC read.
public class RecipientFacts {
    internal bool Entered;
    public ListFacts List;
    public TabFacts Tab;
    public WorkerDiagnostic Diagnostic=new WorkerDiagnostic();
    public bool Attempted, Returned, Shown, Confirmed, CloseReturned, Released;
}

public sealed partial class ClickResult : RecipientFacts {
    public ClickFacts Click = new ClickFacts();
}

// The public compilation alone exposes this evidence. Never serialize handles,
// screen coordinates, device names or provider values.
public sealed class WindowFacts {
    public int Row=-1, Clipped=-1, WaitMs=-1, Selected=-1;
    public int Steps, First=-1, Last=-1, Changed;
    public string Reveal="none";
    public bool Visible;
    internal Func<int> Selection { get; set; }
    internal Action SelectionRejected { get; set; }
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

    internal static IntPtr AwaitWindow(WindowFacts facts,Func<IntPtr> dialog,Func<bool> listOnly,
                                       Func<bool> allowed,Func<long> elapsed,Action<int> pause) {
        if(facts.WaitMs!=-1) throw new InvalidOperationException();
        facts.WaitMs=0;
        try {
            // Preserve the proven initial settle. Only native reads may repeat.
            if(!allowed()) return IntPtr.Zero;
            pause(650);
            IntPtr previous=IntPtr.Zero;
            for(int i=0;i<25 && elapsed()<3000 && allowed();i++) {
                var current=dialog();
                if(current==IntPtr.Zero && previous==IntPtr.Zero && !listOnly()) {
                    // A newly created dialog can straddle the two observations.
                    current=dialog();
                    if(current==IntPtr.Zero) return IntPtr.Zero;
                }
                if(previous!=IntPtr.Zero)
                    return previous==current && elapsed()<3000 && allowed() ? current : IntPtr.Zero;
                previous=current;
                long left=3000-elapsed();
                if(left<=0) break;
                pause((int)Math.Min(100,left));
            }
            return IntPtr.Zero;
        } finally { facts.WaitMs=(int)Math.Min(3000,Math.Max(0,elapsed())); }
    }

    internal static void Visit(RecipientFacts facts, Action invoke, Func<IntPtr> dialog,
                               Func<string> sample, Action<IntPtr,bool> close, Func<bool> restored,
                               ClickFacts click=null, Func<IntPtr> opening=null) {
        var diagnostic=facts.Diagnostic;
        if (facts.Entered || facts.Attempted) throw new InvalidOperationException();
        facts.Entered=true;
        diagnostic.Step("click");
        // A directed guard may refuse before the first message. Bound is set
        // immediately before send(true). A lost return never permits a retry.
        facts.Attempted = click==null;
        try { invoke(); }
        finally { if (click!=null) facts.Attempted=click.Bound; }
        if (!facts.Attempted) throw new InvalidOperationException();
        facts.Returned = true;
        if (click!=null) {
            if (!click.Down || !click.Up || !click.CaptureFree) diagnostic.Stop("delivery");
            if(opening==null) Thread.Sleep(650);
        }
        diagnostic.Step("dialog");
        var first = opening==null ? dialog() : opening();
        facts.Shown = first != IntPtr.Zero;
        diagnostic.Step("observe");
        diagnostic.ObserveAttempted=true;
        var state = sample();
        diagnostic.ObserveReturned=state!=null;
        if (state==null) diagnostic.Stop("ipc");
        if (facts.Shown) {
            if ((state != "recipient" && state != "unfocused") || first != dialog()) {
                diagnostic.Stop("unconfirmed");
                return;
            }
            facts.Confirmed = true;
            close(first,state=="recipient");
            facts.CloseReturned = true;
        } else {
            diagnostic.Stop("unconfirmed");
            if (state != "absent" || dialog() != IntPtr.Zero) return;
            var window=diagnostic.Window;
            if(window!=null && window.Selection!=null) {
                try { window.Selected=window.Selection(); }
                catch(Exception) { window.Selected=-1; }
            }
        }
        diagnostic.Step("dialog_release");
        facts.Released = restored() && restored();
        if (!facts.Released) diagnostic.Stop("release");
    }

    public static ClickResult ClickName(int pid, long ticks, long document, long log) {
        var facts=new ClickResult();
        try {
            OwnedView.Bind(pid,ticks,new IntPtr(document),new IntPtr(log));
            Click(pid,ticks,document,log,WorkspaceScope.Empty,facts);
        } catch(Exception error) { facts.Diagnostic.Capture(error); }
        return facts;
    }

    internal static void Click(int pid, long ticks, long document, long log, WorkspaceScope scope,
                               ClickResult facts) {
        if (scope.Inspection || (scope.Batch!=null)!=(facts.Diagnostic.Window!=null))
            throw new InvalidOperationException();
        scope.RequirePermission();
        var diagnostic=facts.Diagnostic;
        diagnostic.Step("dpi");
        var previous = DirectedName.SetThreadDpiAwarenessContext(new IntPtr(-4));
        if (previous == IntPtr.Zero) { diagnostic.Stop("unavailable"); return; }
        diagnostic.DpiEntered=true;
        try { Observe(pid,ticks,document,log,facts,facts.Click,scope); }
        catch(Exception error) { diagnostic.Capture(error); }
        finally {
            diagnostic.Step("dpi_release");
            diagnostic.DpiRestored=DirectedName.SetThreadDpiAwarenessContext(previous)!=IntPtr.Zero;
            if (!diagnostic.DpiRestored) diagnostic.Stop("release");
        }
        diagnostic.Finish(facts.Confirmed && facts.Released && facts.Tab!=null &&
                          facts.Tab.Restored && facts.Tab.Stage=="observed");
    }

    static void Observe(int pid, long ticks, long document, long log,
                        RecipientFacts facts, ClickFacts click, WorkspaceScope scope) {
        var main = new IntPtr(document);
        var logger = new IntPtr(log);
        var diagnostic=facts.Diagnostic;
        facts.List = ListProbe.Observe(pid,ticks,document,log,delegate(Action perform,IntPtr list) {
            Func<IntPtr> check = () => Dialog(pid,ticks,main,logger,list);
            Func<IntPtr> opening=null;
            if (diagnostic.Window!=null) opening=delegate {
                var watch=Stopwatch.StartNew();
                return AwaitWindow(diagnostic.Window,check,delegate {
                    var view=OwnedView.Run(pid,ticks,document,log,"list");
                    return view.Attributed && view.Candidate==list.ToInt64();
                },scope.CanProceed,()=>watch.ElapsedMilliseconds,Thread.Sleep);
            };
            Visit(facts, perform, check,
                delegate {
                    Console.Out.WriteLine("observe");
                    Console.Out.Flush();
                    return Console.In.ReadLine();
                },
                delegate(IntPtr h,bool focused) {
                    if (check() != h) throw new InvalidOperationException();
                    diagnostic.Step("tab");
                    if (click.Bound && click.Down && click.Up && click.CaptureFree &&
                        (scope == WorkspaceScope.Empty || focused) && scope.CanProceed())
                        facts.Tab=DesktopTab.Probe(pid,h,check,scope,diagnostic);
                    else diagnostic.Stop("unconfirmed");
                    diagnostic.Step("dialog_release");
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
                },click,opening);
        }, click, scope,diagnostic);
    }
}
