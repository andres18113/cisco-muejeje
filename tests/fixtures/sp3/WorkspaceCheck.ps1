# Private synthetic MTA classifier check, no windows or Packet Tracer.
param([string]$Kit=$PSScriptRoot)
$ErrorActionPreference="Stop"
$refs = @("UIAutomationClient","UIAutomationTypes","WindowsBase")
$base = [IO.File]::ReadAllText((Resolve-Path scripts/sp3/OwnedView.cs).ProviderPath)
$probe = [IO.File]::ReadAllText((Resolve-Path scripts/sp3/Workspace.cs).ProviderPath)
$probe += [Environment]::NewLine + [IO.File]::ReadAllText((Resolve-Path scripts/sp3/ViewMenu.cs).ProviderPath)
foreach ($file in 'DeviceTable.cs','ListProbe.cs','Recipient.cs','DirectedName.cs') {
    $probe += [Environment]::NewLine + [IO.File]::ReadAllText((Resolve-Path (Join-Path scripts/sp3 $file)).ProviderPath)
}
Add-Type -ReferencedAssemblies $refs -TypeDefinition ($base + [Environment]::NewLine + $probe + @'

public static class MetadataCheck {
    static void Need(bool ok) {
        if (!ok) throw new InvalidOperationException("test");
    }
    static bool Node(WorkspaceFacts f, int owner, object password, ControlType kind,
                     bool scope, string label, string accelerator, bool canInvoke, bool enabled, string help = null) {
        return Workspace.Classify(f, 5, 2, scope, delegate(AutomationProperty p) {
            if (p == AutomationElement.ProcessIdProperty) return owner;
            if (owner != 5) throw new Exception("cross_process");
            if (p == AutomationElement.IsPasswordProperty) return password;
            if (!false.Equals(password)) throw new Exception("private");
            if (p == AutomationElement.ControlTypeProperty) return kind;
            if (!scope || (kind != ControlType.MenuItem && kind != ControlType.Button)) throw new Exception("unexpected_metadata");
            if (p == AutomationElement.IsEnabledProperty) return enabled;
            if (!enabled) throw new Exception("disabled");
            if (p == AutomationElement.IsOffscreenProperty) return false;
            if (p == AutomationElement.HelpTextProperty) return help;
            if (p == AutomationElement.IsExpandCollapsePatternAvailableProperty) return true;
            if (p == AutomationElement.NameProperty) return label;
            if (p == AutomationElement.AcceleratorKeyProperty) return accelerator;
            if (p == AutomationElement.IsInvokePatternAvailableProperty) return canInvoke;
            throw new Exception("property");
        });
    }
    public static void Run() {
        WorkspaceFacts f = new WorkspaceFacts();
        foreach (object flag in new object[] {true, null, AutomationElement.NotSupported})
            Need(!Node(f,5,flag,ControlType.MenuItem,true,null,null,true,true));
        foreach (ControlType kind in new ControlType[] {ControlType.Edit,ControlType.Document,ControlType.Text})
            Need(!Node(f,5,false,kind,true,null,null,true,true));
        Node(f,5,false,ControlType.Button,false,null,null,true,true);
        Node(f,5,false,ControlType.MenuItem,true,null,null,true,false);
        Node(f,5,false,ControlType.MenuItem,true,"Workspace List extra","Ctrl+Shift+W",true,true);
        Need(f.Matches == 0 && f.Labels == 0 && f.Shortcuts == 0);
        Node(f,5,false,ControlType.MenuItem,true,"Workspace List","",true,true);
        Need(f.Invokable == 1 && f.Matches == 1 && f.Labels == 1);
        Node(f,5,false,ControlType.MenuItem,true,"arbitrary","Shift+W",false,true);
        Need(f.Shortcuts == 1 && f.Matches == 2);
        WorkspaceFacts a = new WorkspaceFacts();
        const string help = "View the workspace as a tabular list of devices and links.";
        Node(a,5,false,ControlType.MenuItem,true,"Show Workspace List","Shift+W",true,true,help);
        Need(a.Labels == 1 && a.Matches == 1 && a.Invokable == 1);
        Node(a,5,false,ControlType.MenuItem,true,"Show Workspace List...","",true,true,help);
        Need(a.Labels == 1 && a.Matches == 2 && a.Invokable == 1);
        Node(a,5,false,ControlType.MenuItem,true,"View","",true,true);
        Need(a.Matches == 2 && a.HelpMatches == 2 && a.ActionLabels == 1 &&
            a.ViewMenus == 1 && a.Expandable == 1);
        WorkspaceFacts button = new WorkspaceFacts();
        Node(button,5,false,ControlType.Button,true,"Show Workspace List","",true,true);
        Need(button.Matches == 1 && button.ActionLabels == 1 && button.Invokable == 1);
        bool rejected = false;
        try { Node(f,6,false,ControlType.MenuItem,true,null,null,true,true); }
        catch (InvalidOperationException ex) { rejected = ex.Message=="provider_owner"; }
        Need(rejected);
        Workspace.Stable(10,10);
        foreach (long changed in new long[] {0,10,20,30}) {
            bool refused = false;
            try { Workspace.Stable(changed, changed == 0 ? 0 : changed + 1); }
            catch (InvalidOperationException ex) { refused = ex.Message == (changed == 0 ? "no_focus" : "focus"); }
            Need(refused);
        }
        foreach (string fault in new string[]{"none","expand","read","close","lost","after"}) {
            bool open = false;
            int expansions = 0, closes = 0, checks = 0;
            MenuFacts m = new MenuFacts();
            try {
                ViewMenu.Measure(m,
                    delegate { ++expansions; open = true; if (fault == "expand") throw new Exception(); },
                    delegate { return open; },
                    delegate { if (fault == "read") throw new Exception(); },
                    delegate { ++closes; if (fault == "close") throw new Exception(); open = false; },
                    delegate { return !open && fault != "lost"; },
                    delegate { ++checks; return fault != "after" || checks == 1; }, delegate {});
            } catch (Exception) {}
            Need(expansions == 1 && closes == 1);
            Need(m.Restored == (fault == "none" || fault == "read" || fault == "expand"));
            Need((m.Stage == "observed" && m.Restored) == (fault == "none"));
        }
        Need(!ViewMenu.Quiet(0,60000) && !ViewMenu.Quiet(1,60000));
        Need(ViewMenu.Quiet(1,60001) && ViewMenu.Quiet(1,86400000));
        Need(!ViewMenu.Quiet(1,86400001) && !ViewMenu.Quiet(70000,65000));
        Need(ViewMenu.Quiet(UInt32.MaxValue - 30000,30000));
        var mainHandle = new IntPtr(1);
        var logHandle = new IntPtr(2);
        var listHandle = new IntPtr(3);
        var deviceHandle = new IntPtr(4);
        Need(DirectedName.Interior(1,1,2,2) && !DirectedName.Interior(0,1,2,2));
        Need(!DirectedName.Interior(2,1,2,2) && !DirectedName.Interior(32768,1,40000,2));
        foreach (string fault in new string[]{"ok","lost","failed","changed","up","capture"}) {
            var click = new ClickFacts();
            var sent = new List<bool>();
            try {
                DirectedName.Pair(click,()=>fault!="changed" || sent.Count==0,delegate(bool down) {
                    sent.Add(down);
                    if (down && fault=="lost") throw new TimeoutException();
                    return down ? fault!="failed" : fault!="up";
                },()=>fault!="capture");
            } catch (TimeoutException) { Need(fault=="lost"); }
            Need(sent.Count==(fault=="changed"?1:2) && sent[0] && (sent.Count==1 || !sent[1]));
            Need((click.Down && click.Up && click.CaptureFree)==(fault=="ok"));
            bool refused=false;
            try { DirectedName.Pair(click,()=>true,null,null); }
            catch (InvalidOperationException) { refused=true; }
            Need(refused);
        }
        object[] readings = { true, false, 0, null, AutomationElement.NotSupported };
        foreach (object selected in readings) foreach (object focused in readings) {
            var facts = new SelectionFacts();
            facts.Capture(selected,focused);
            if (selected is bool && focused is bool)
                Need(facts.Selected == (bool)selected && facts.Focused == (bool)focused);
            else Need(facts.Selected == null && facts.Focused == null);
        }
        for (int mask=0; mask<32; ++mask) {
            var windows = new HashSet<IntPtr>();
            for (int i=0; i<5; ++i) if ((mask & (1<<i))!=0) windows.Add(new IntPtr(i+1));
            Need((Recipient.Extra(windows,mainHandle,logHandle,listHandle,deviceHandle)==deviceHandle) == (mask==15));
            Need(Recipient.Extra(windows,mainHandle,logHandle,listHandle,listHandle)==IntPtr.Zero);
        }
        foreach (string fault in new string[]{"ok","absent","lost","other","changed","close","restore"}) {
            int calls=0, reads=0, closes=0, checks=0;
            var probe = new RecipientFacts();
            try {
                Recipient.Visit(probe,delegate { ++calls; if (fault=="lost") throw new TimeoutException(); },
                    delegate {
                        ++reads;
                        if (fault=="absent") return IntPtr.Zero;
                        return (fault=="changed" && reads>1) ? new IntPtr(5) : deviceHandle;
                    },
                    () => (fault=="absent" || fault=="other") ? fault : "recipient",
                    delegate(IntPtr h) {
                        Need(h==deviceHandle);
                        ++closes;
                        if (fault=="close") throw new TimeoutException();
                    },
                    delegate { ++checks; return fault!="restore" || checks==1; });
            } catch (TimeoutException) { Need(fault=="lost" || fault=="close"); }
            Need(calls==1 && (probe.Released==(fault=="ok" || fault=="absent")));
            Need(closes==((fault=="ok" || fault=="close" || fault=="restore") ? 1 : 0));
            bool stopped=false;
            try { Recipient.Visit(probe,delegate { ++calls; },null,null,null,null); }
            catch (InvalidOperationException) { stopped=true; }
            Need(stopped && calls==1);
        }
        for (int mask=0; mask<16; ++mask) {
            var cells = ListProbe.Properties(delegate(AutomationProperty p) {
                if (p == AutomationElement.IsPasswordProperty) return false;
                if (p == AutomationElement.IsEnabledProperty) return (mask & 1) != 0;
                if (p == AutomationElement.IsInvokePatternAvailableProperty) return (mask & 2) != 0;
                if (p == AutomationElement.IsSelectionItemPatternAvailableProperty) return (mask & 4) != 0;
                if (p == AutomationElement.IsKeyboardFocusableProperty) return (mask & 8) != 0;
                throw new Exception();
            });
            Need(cells.Enabled == ((mask & 1) != 0) && cells.Invoke == ((mask & 2) != 0)
                && cells.Select == ((mask & 4) != 0) && cells.Focusable == ((mask & 8) != 0));
        }
        foreach (object denied in new object[]{true, null, 0, AutomationElement.NotSupported}) {
            for (int stop=0; stop<4; ++stop) {
                int reads=0;
                bool refused=false;
                try {
                    ListProbe.Properties(delegate(AutomationProperty p) {
                        if (p == AutomationElement.IsPasswordProperty) return reads == stop ? denied : (object)false;
                        ++reads;
                        return true;
                    });
                } catch (InvalidOperationException) { refused=true; }
                Need(refused && reads == stop);
            }
        }
        foreach(long initial in new long[]{0,10,20,30})
            foreach(long current in new long[]{0,10,20,30})
                foreach(uint tick in new uint[]{0,1,2})
                    Need(ViewMenu.Stable(initial,current,1,tick) ==
                        (initial != 0 && initial == current && tick == 1));
        foreach(int mask in new int[]{0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16}) {
            var marks = new HashSet<string>();
            int index = 0;
            foreach(string key in new string[]{"Add Device","Remove Device","Add Link","Remove Link"}) {
                if((mask & (1 << index++)) != 0) ListProbe.Mark(marks,key);
            }
            ListProbe.Mark(marks,"Add Device extra");
            Need((marks.Count == 4) == (mask == 15));
        }
        WorkspaceFacts exact = new WorkspaceFacts {Invokable=1,Labels=1,Matches=1};
        Need(ViewMenu.Single(exact));
        exact.Matches++;
        Need(!ViewMenu.Single(exact));
        foreach (string fault in new string[]{"ok","invoke","window_count","focus","timeout","close","confirmation"}) {
            int issued=0, closes=0;
            var visit = new ListFacts();
            long elapsed=0;
            Action start = delegate { elapsed=0; };
            try {
                ListProbe.Measure(visit,
                    delegate { ++issued; if (fault == "invoke") throw new Exception(); },
                    delegate {
                        if (fault == "window_count" || fault == "focus") {
                            visit.ListStage=fault;
                            throw new Exception();
                        }
                        visit.Counts=4;
                    },
                    delegate { elapsed=5001; if (fault == "timeout") throw new TimeoutException(); },
                    start,
                    delegate {
                        Need(elapsed==0);
                        ++closes;
                        if (fault == "close") throw new Exception();
                    },
                    delegate { return fault!="confirmation"; });
            } catch(Exception) {}
            Need(issued == 1);
            bool bound = fault=="ok" || fault=="timeout" || fault=="close" || fault=="confirmation";
            Need(visit.Bound==bound && closes==(bound?1:0));
            Need(visit.Closed==(fault=="ok" || fault=="timeout"));
            if(fault=="timeout") Need(visit.ListStage=="timeout" && visit.ReleaseStage=="closed");
            if(!bound) Need(visit.ListStage==fault);
        }
        foreach (string stage in new string[]{"focus","input","controls","timeout"}) {
            var visit = new ListFacts();
            int later = 0;
            Action unexpected = delegate { ++later; };
            try {
                ListProbe.Measure(visit,delegate {},delegate {
                    visit.ListStage=stage;
                    visit.Counts=4;
                    throw new InvalidOperationException("interrupted");
                },unexpected,unexpected,unexpected,delegate { ++later; return true; });
            } catch (InvalidOperationException ex) { Need(ex.Message=="interrupted"); }
            Need(later==0 && visit.Requested && !visit.Bound && !visit.Closed &&
                visit.Counts==4 && visit.ListStage==stage && visit.ReleaseStage=="not_bound");
        }
        var timer = Stopwatch.StartNew();
        ViewMenu.BeginRestore(timer);
        Need(timer.IsRunning && timer.ElapsedMilliseconds < 2500);
        f.Nodes = 192;
        try { Node(f,5,false,ControlType.MenuItem,true,null,null,true,true); }
        catch (InvalidOperationException ex) { Need(ex.Message=="limit"); return; }
        throw new Exception("limit");
    }
}
'@)
[MetadataCheck]::Run()
"VERIFIED synthetic metadata, scope, privacy, activation flags, ambiguity, owner, focus, limit"
