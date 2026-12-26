# Execute the actual scanner on owned hidden WPF elements only, from the repository root.
$ErrorActionPreference = 'Stop'
if ([Threading.Thread]::CurrentThread.GetApartmentState() -ne 'STA') { throw 'STA required' }
$refs = foreach ($name in 'UIAutomationClient','UIAutomationTypes','WindowsBase','PresentationCore','PresentationFramework','System.Xaml') {
    (Add-Type -AssemblyName $name -PassThru | Select-Object -First 1).Assembly.Location
}
$code = [IO.File]::ReadAllText((Resolve-Path scripts/sp3/OwnedView.cs).ProviderPath)
Add-Type -ReferencedAssemblies $refs -TypeDefinition ($code + @'

public static class OwnedViewCheck {
    static void Require(bool result, string reason) {
        if (!result) throw new InvalidOperationException(reason);
    }

    static void Projection(IntPtr window, int pid) {
        var facts = new ViewFacts();
        OwnedView.Inspect(window, pid, facts, delegate {});
        Require(facts.MailIds == 1 && facts.InvokeAvailable && facts.Excluded >= 1,
            "selector or password exclusion");
        Require(OwnedView.SameProcess(window, pid) && !OwnedView.SameProcess(window, pid + 1),
            "owner");
        foreach (string fault in new string[]{"focus","cancelled","deadline","provider","owner"}) {
            int steps = 0;
            bool refused = false;
            try {
                OwnedView.Inspect(window, fault == "owner" ? pid + 1 : pid, new ViewFacts(), delegate {
                    if (++steps == 3) {
                        if (fault == "focus") throw new InvalidOperationException("focus");
                        if (fault == "cancelled") throw new OperationCanceledException();
                        if (fault == "deadline") throw new TimeoutException();
                        if (fault == "provider") throw new ElementNotAvailableException();
                    }
                });
            } catch (Exception ex) {
                refused = (fault == "focus" && ex.Message == "focus")
                    || (fault == "cancelled" && ex is OperationCanceledException)
                    || (fault == "deadline" && ex is TimeoutException)
                    || (fault == "provider" && ex is ElementNotAvailableException)
                    || (fault == "owner" && ex.Message == "provider_owner");
            }
            Require(refused, fault);
        }
    }

    public static void Run() {
        IntPtr log = new IntPtr(20);
        IntPtr a = new IntPtr(12), b = new IntPtr(13), c = new IntPtr(14), view;
        Require(OwnedView.Candidate(new HashSet<IntPtr>{a,b,log}, a, log, true, out view) && view == b, "candidate");
        Require(!OwnedView.Candidate(new HashSet<IntPtr>{a,b,c,log}, a, log, true, out view), "ambiguous");
        Require(!OwnedView.Candidate(new HashSet<IntPtr>{b,log}, a, log, false, out view), "lost document");
        Require(OwnedView.Candidate(new HashSet<IntPtr>{a,log}, a, log, false, out view), "restoration");
        int pid;
        using (var process = Process.GetCurrentProcess()) {
            pid = process.Id;
            var rejected = OwnedView.Run(pid,process.StartTime.ToUniversalTime().Ticks,12,13,"baseline");
            Require(!rejected.Attributed && rejected.Reason == "identity", "foreign application");
        }
        var parameters = new System.Windows.Interop.HwndSourceParameters("synthetic",200,100);
        parameters.WindowStyle = unchecked((int)0x80000000);
        var source = new System.Windows.Interop.HwndSource(parameters);
        using (source) {
            var panel = new System.Windows.Controls.StackPanel();
            var btn = new System.Windows.Controls.Button();
            var masked = new System.Windows.Controls.PasswordBox();
            System.Windows.Automation.AutomationProperties.SetAutomationId(btn, "EmailBtn");
            System.Windows.Automation.AutomationProperties.SetAutomationId(masked, "EmailBtn");
            panel.Children.Add(btn);
            panel.Children.Add(masked);
            source.RootVisual = panel;
            panel.UpdateLayout();
            var window = source.Handle;
            Exception fault = null;
            var worker = new Thread(new ThreadStart(delegate {
                try { Projection(window, pid); } catch (Exception ex) { fault = ex; }
            }));
            worker.IsBackground = true;
            worker.SetApartmentState(ApartmentState.MTA);
            worker.Start();
            var clock = Stopwatch.StartNew();
            while (!worker.Join(1)) {
                Require(clock.ElapsedMilliseconds < 10000, "worker timeout");
                System.Windows.Threading.Dispatcher.CurrentDispatcher.Invoke(
                    System.Windows.Threading.DispatcherPriority.Background, new Action(delegate {}));
            }
            if (fault != null) throw fault;
        }
        Require(source.IsDisposed, "dispose");
    }
}
'@)
[OwnedViewCheck]::Run()
'VERIFIED synthetic window, owner, selector, password exclusion, focus, cancellation, deadline, provider and disposal'
