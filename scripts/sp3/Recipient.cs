// Private, empty fixture only. The parent performs the independent IPC read.
public sealed class RecipientFacts {
    public ListFacts List;
    public bool Attempted, Returned, Shown, Confirmed, CloseReturned, Released;
}

public static class Recipient {
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();

    internal static IntPtr Extra(HashSet<IntPtr> visible, IntPtr main, IntPtr log,
                                 IntPtr list, IntPtr focus) {
        var baseline = new HashSet<IntPtr>{main,log,list};
        if (baseline.Count != 3 || baseline.Contains(IntPtr.Zero) || baseline.Contains(focus)
            || focus == IntPtr.Zero || visible.Count != 4 || !visible.Contains(focus)
            || !baseline.IsSubsetOf(visible)) return IntPtr.Zero;
        return focus;
    }

    static IntPtr Dialog(int pid, long ticks, IntPtr main, IntPtr log, IntPtr list) {
        if (!OwnedView.Owned(pid,ticks,main)) return IntPtr.Zero;
        var h = Extra(OwnedView.Visible(pid),main,log,list,GetForegroundWindow());
        if (h == IntPtr.Zero || !OwnedView.SameProcess(h,pid)) return IntPtr.Zero;
        var owner = OwnedView.GetWindow(h,4);
        return owner == IntPtr.Zero || owner == main || owner == list ? h : IntPtr.Zero;
    }

    internal static void Visit(RecipientFacts facts, Action invoke, Func<IntPtr> dialog,
                               Func<string> sample, Action<IntPtr> close, Func<bool> restored) {
        if (facts.Attempted) throw new InvalidOperationException();
        facts.Attempted = true;
        invoke();
        facts.Returned = true;
        var first = dialog();
        facts.Shown = first != IntPtr.Zero;
        var state = sample();
        if (facts.Shown) {
            if (state != "recipient" || first != dialog()) return;
            facts.Confirmed = true;
            close(first);
            facts.CloseReturned = true;
        } else if (state != "absent" || dialog() != IntPtr.Zero) return;
        facts.Released = restored() && restored();
    }

    public static RecipientFacts Run(int pid, long ticks, long document, long log) {
        var facts = new RecipientFacts();
        var main = new IntPtr(document);
        var logger = new IntPtr(log);
        facts.List = ListProbe.Observe(pid,ticks,document,log,delegate(InvokePattern pattern,IntPtr list) {
            Func<IntPtr> check = () => Dialog(pid,ticks,main,logger,list);
            Visit(facts, delegate { pattern.Invoke(); Thread.Sleep(650); }, check,
                delegate {
                    Console.Out.WriteLine("observe");
                    Console.Out.Flush();
                    return Console.In.ReadLine();
                },
                delegate(IntPtr h) {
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
                    var view = OwnedView.Run(pid,ticks,document,log,"unfocused");
                    return view.Attributed && view.Focused && view.Candidate == list.ToInt64();
                });
        });
        return facts;
    }
}
