# Fresh Windows PowerShell 5.1 process only, -NoProfile -NonInteractive -STA.
# No input or external target. Zero exit requires all checks and disposal.
$ErrorActionPreference = 'Stop'
if ([Threading.Thread]::CurrentThread.GetApartmentState() -ne 'STA') { throw 'STA required' }
$assemblies = foreach ($name in 'UIAutomationClient', 'UIAutomationTypes', 'WindowsBase', 'PresentationCore', 'PresentationFramework', 'System.Xaml') {
    (Add-Type -AssemblyName $name -PassThru | Select-Object -First 1).Assembly.Location
}
Add-Type -ReferencedAssemblies $assemblies -TypeDefinition @'
using System;
using System.Diagnostics;
using System.Threading;
using System.Windows;
using System.Windows.Automation;
using Condition = System.Windows.Automation.Condition;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Threading;

public static class SyntheticInbox {
    enum Outcome { ProjectedCountMatches, WrongOwner, Sensitive, Incomplete }
    static Outcome Inspect(IntPtr candidate, IntPtr owned, int expected) {
        int count;
        return Projection(candidate, owned, expected, out count);
    }

    static Outcome Projection(IntPtr candidate, IntPtr owned, int expected, out int count) {
        count = -1;
        if (candidate == IntPtr.Zero || candidate != owned) return Outcome.WrongOwner;
        AutomationElement host = AutomationElement.FromHandle(candidate);
        int pid;
        using (var current = Process.GetCurrentProcess()) pid = current.Id;
        if (host.Current.ProcessId != pid || host.Current.NativeWindowHandle != candidate.ToInt32())
            return Outcome.WrongOwner;
        var controls = host.FindAll(TreeScope.Children, Condition.TrueCondition);
        if (controls.Count != 1) return Outcome.Incomplete;
        var view = controls[0];
        if (view.Current.ProcessId != pid) return Outcome.WrongOwner;
        if (!false.Equals(view.GetCurrentPropertyValue(AutomationElement.IsPasswordProperty, true)))
            return Outcome.Sensitive;
        if (view.Current.ControlType != ControlType.List) return Outcome.Incomplete;
        var rows = view.FindAll(TreeScope.Children, Condition.TrueCondition);
        count = rows.Count;
        if (count != expected) return Outcome.Incomplete;
        foreach (AutomationElement row in rows) {
            if (row.Current.ProcessId != pid) return Outcome.WrongOwner;
            if (!false.Equals(row.GetCurrentPropertyValue(AutomationElement.IsPasswordProperty, true)))
                return Outcome.Sensitive;
            if (row.Current.ControlType != ControlType.ListItem) return Outcome.Incomplete;
        }
        if (host.Current.ProcessId != pid || host.Current.NativeWindowHandle != owned.ToInt32())
            return Outcome.WrongOwner;
        return Outcome.ProjectedCountMatches;
    }

    static void Require(Outcome actual, Outcome expected) {
        if (actual != expected) throw new InvalidOperationException(actual + " instead of " + expected);
    }

    enum Fixture { Empty, Distinct, EqualStrings, Masked }
    static HwndSource Make(Fixture kind) {
        var options = new HwndSourceParameters("Synthetic", 200, 100);
        options.WindowStyle = unchecked((int)0x80000000); // hidden popup
        var panel = new StackPanel();
        if (kind == Fixture.Masked) panel.Children.Add(new PasswordBox());
        else {
            var list = new ListBox();
            int expected = kind == Fixture.Empty ? 0 : 2;
            for (int i = 0; i < expected; i++) {
                if (kind == Fixture.EqualStrings) list.Items.Add("row");
                else list.Items.Add(new ListBoxItem { Content = "row" });
            }
            if (list.Items.Count != expected) throw new InvalidOperationException("fixture");
            panel.Children.Add(list);
        }
        var window = new HwndSource(options);
        try {
            window.RootVisual = panel;
            panel.UpdateLayout();
            return window;
        } catch { window.Dispose(); throw; }
    }

    public static string Run() {
        HwndSource target, decoy, secret, strings, empty;
        int projected = -1;
        using (target = Make(Fixture.Distinct))
        using (decoy = Make(Fixture.Distinct))
        using (strings = Make(Fixture.EqualStrings))
        using (empty = Make(Fixture.Empty))
        using (secret = Make(Fixture.Masked)) {
            IntPtr owned = target.Handle, other = decoy.Handle;
            IntPtr masked = secret.Handle, equal = strings.Handle;
            IntPtr baseline = empty.Handle;
            Exception fault = null;
            var worker = new Thread(new ThreadStart(delegate {
                try {
                    Require(Inspect(other, owned, 2), Outcome.WrongOwner);
                    Require(Inspect(baseline, baseline, 0), Outcome.ProjectedCountMatches);
                    Require(Inspect(masked, masked, 0), Outcome.Sensitive);
                    Require(Inspect(owned, owned, 3), Outcome.Incomplete);
                    Require(Inspect(owned, owned, 2), Outcome.ProjectedCountMatches);
                    // This projection varies by provider. Record its actual result.
                    int count;
                    Outcome result = Projection(equal, equal, 2, out count);
                    Require(result, count == 2 ? Outcome.ProjectedCountMatches : Outcome.Incomplete);
                    if (count < 0) throw new InvalidOperationException("projection");
                    // A UIA-derived total can agree with itself despite the hidden duplicate.
                    if (count == 1)
                        Require(Inspect(equal, equal, 1), Outcome.ProjectedCountMatches);
                    projected = count;
                } catch (Exception error) { fault = error; }
            }));
            worker.IsBackground = true;
            worker.SetApartmentState(ApartmentState.MTA);
            var clock = Stopwatch.StartNew();
            worker.Start();
            while (!worker.Join(1)) {
                if (clock.ElapsedMilliseconds > 10000) throw new TimeoutException();
                Dispatcher.CurrentDispatcher.Invoke(DispatcherPriority.Background, new Action(delegate {}));
            }
            if (fault != null) throw fault;
        }
        if (!target.IsDisposed || !decoy.IsDisposed || !secret.IsDisposed
            || !strings.IsDisposed || !empty.IsDisposed)
            throw new InvalidOperationException("cleanup");
        return "VERIFIED synthetic UIA, empty list, two item controls, three refusals, five sources disposed"
            + ". Equal string rows exposed out of two = " + projected;
    }
}
'@
try { [SyntheticInbox]::Run() }
catch {
    $cause = $_.Exception.GetBaseException()
    $reason = $cause.GetType().Name
    if ($cause.Message -match '^(fixture|cleanup|projection|[A-Za-z]+ instead of [A-Za-z]+)$') {
        $reason += ' ' + $cause.Message
    }
    throw "FAILED synthetic UIA $reason"
}
