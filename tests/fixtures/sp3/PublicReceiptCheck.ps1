# Compile only the production sources and run pure, synthetic controls.
$ErrorActionPreference = "Stop"
$root = (Resolve-Path (Join-Path $PSScriptRoot "../../../scripts/sp3")).ProviderPath
$dir = Join-Path $root "private_qt"
$code = ""
foreach ($file in "OwnedView.cs","Workspace.cs","ViewMenu.cs","DeviceTable.cs","ListProbe.cs","Recipient.cs","DirectedName.cs","DesktopTab.cs","mail/MailSetup.cs","mail/MailProbe.cs","mail/Configured.cs") {
    $code += [Environment]::NewLine + [IO.File]::ReadAllText((Join-Path $dir $file))
}
$code += [Environment]::NewLine + [IO.File]::ReadAllText((Join-Path (Join-Path $root "public_qt") "Receipt.cs"))
$code += @'

public static class PublicReceiptCheck {
    static void Need(bool ok) { if(!ok) throw new Exception("bad control"); }
    static void Refused(Action action) {
        try { action(); }
        catch(InvalidOperationException) { return; }
        catch(ArgumentException) { return; }
        throw new Exception("accepted");
    }
    static void Geometry() {
        var list=new System.Windows.Rect(10,10,400,500);
        var table=new System.Windows.Rect(20,70,350,200);
        var visible=new System.Windows.Rect(40,210,190,24);
        var clipped=new System.Windows.Rect(40,255,190,24);
        var footer=new System.Windows.Rect(40,300,190,24);
        Need(DirectedName.InsideTable(visible,table,list));
        Need(!DirectedName.InsideTable(clipped,table,list));
        Need(DirectedName.Interior(125,302,400,500) && !DirectedName.InsideTable(footer,table,list));
        Need(!DirectedName.InsideTable(visible,table,new System.Windows.Rect(10,10,400,200)));
        Need(!DirectedName.InsideTable(System.Windows.Rect.Empty,table,list));
        Need(!DirectedName.InsideTable(new System.Windows.Rect(380,110,30,24),table,list));
        Need(DirectedName.WheelCenter(visible,table,list));
        Need(!DirectedName.WheelCenter(new System.Windows.Rect(40,245,190,24),table,list));
        Need(!DirectedName.WheelCenter(new System.Windows.Rect(40,70,190,24),table,list));
        Need(DirectedName.ScreenPoint(-32768,32767).ToInt32()==0x7fff8000);
        Need(DirectedName.ScreenPoint(32767,-32768).ToInt32()==unchecked((int)0x80007fff));
        Refused(()=>DirectedName.ScreenPoint(-32769,0));
        Refused(()=>DirectedName.ScreenPoint(0,32768));
        var unsupported=new WindowFacts();
        Action forbidden=delegate { throw new Exception("unexpected action"); };
        Need(!ListProbe.RevealOnce(unsupported,()=>false,()=>null,()=>null,forbidden,forbidden));
        Need(unsupported.Clipped==1 && unsupported.Reveal=="none" && !unsupported.Visible);
        var names=new List<string>();
        for(int i=1;i<=20;i++) names.Add("P"+i);
        names.AddRange(new string[]{"D1","D2","D3","D4","S"});
        Func<int,string> model=i=>i<20 ? "PC-PT" : i<24 ? "2960-24TT" : "Server-PT";
        var inventory=new List<string>();
        for(int i=0;i<names.Count;i++) inventory.Add(names[i]+"="+model(i));
        string raw=new string('b',32)+"|P20|"+String.Join(";",inventory.ToArray())+
                   "|user01@example.test=Connectivity Test";
        var scope=WorkspaceScope.ForBatch(raw,1,2,3,4,()=>true);
        Need(scope.Match(25,7,i=>names[i],model,new TableFacts())==19);
        names.Reverse(0,20);
        Need(scope.Match(25,7,i=>names[i],model,new TableFacts())!=19);
        names[1]=names[0];
        Need(scope.Match(25,7,i=>names[i],model,new TableFacts())==-1);
    }
    static void Reveal(string mode) {
        int moves=0,settles=0;
        var facts=new WindowFacts();
        Func<bool> visible=()=>mode=="visible" || (mode!="blocked" && settles>=2);
        Action move=delegate {
            ++moves;
            if(mode=="lost") throw new InvalidOperationException();
        };
        Func<Action> scroll=()=>mode=="maximize" ? null : move;
        Func<Action> maximize=delegate { Need(mode=="maximize");return move; };
        Action owner=delegate { if(mode=="denied") throw new InvalidOperationException(); };
        Func<bool> once=()=>ListProbe.RevealOnce(facts,visible,scroll,maximize,owner,()=>{++settles;});
        if(mode=="lost" || mode=="denied") Refused(()=>once());
        else Need(once()==(mode!="blocked"));
        Refused(()=>once());
        Need(moves==(mode=="visible" || mode=="denied" ? 0 : 1));
        Need(facts.Clipped==(mode=="visible" ? 0 : 1));
        Need(facts.Reveal==(moves==0 ? "none" : mode=="maximize" ? "maximize" : "scroll"));
        Need(settles<=6);
    }
    static void Dialog(string mode) {
        var facts=new ClickResult();
        facts.Diagnostic.Window=new WindowFacts();
        var window=facts.Window;
        long elapsed=0;
        int sends=0,samples=0,closed=0,reads=0;
        var h=new IntPtr(41);
        window.Selection=()=>1;
        Func<IntPtr> dialog=delegate {
            ++reads;
            if(mode=="changed") return new IntPtr(40+reads);
            return (mode=="delayed" || mode=="other") && elapsed>=900 ? h : IntPtr.Zero;
        };
        Action invoke=()=>DirectedName.Pair(facts.Click,()=>true,
            down=>{Need(down==(sends==0));++sends;return true;},()=>true);
        Func<IntPtr> opening=()=>Recipient.AwaitWindow(window,dialog,()=>true,
            ()=>mode!="cancel" || elapsed<700,()=>elapsed,ms=>{elapsed+=ms;});
        Recipient.Visit(facts,invoke,dialog,delegate {
            ++samples;
            return mode=="absent" || mode=="cancel" ? "absent" : mode=="other" ? "other" : "recipient";
        },(handle,focus)=>{Need(handle==h && focus);++closed;},()=>true,facts.Click,opening);
        Need(sends==2 && samples==1 && reads<32 && window.WaitMs==elapsed && elapsed<=3000);
        Need(closed==(mode=="delayed" ? 1 : 0) && facts.Confirmed==(closed==1));
        if(mode=="delayed") Need(window.WaitMs>=1000 && window.Selected==-1);
        if(mode=="absent") Need(window.WaitMs==3000 && window.Selected==1);
        if(mode=="cancel") Need(window.WaitMs<1000);
        Refused(()=>opening());
        Refused(()=>Recipient.Visit(facts,invoke,null,null,null,null,facts.Click));
        Need(sends==2 && samples==1);
    }
    static void Progress(int n,int row,int width,int jump) {
        int first=row<width ? n-width : 0;
        int sends=0,observations=0;
        int direction=first>row ? 120 : -120;
        var facts=new WindowFacts { Row=row,Clipped=1,Reveal=jump==1 ? "none" : "maximize" };
        Func<VisibleRows> read=delegate {
            ++observations;
            return new VisibleRows { First=first,Last=first+width-1 };
        };
        Func<VisibleRows,int,Func<bool>> prepare=delegate(VisibleRows band,int delta) {
            Need(delta==direction && band.First==first && band.Last==first+width-1);
            return delegate {
                ++sends;
                Need(facts.Steps==sends && facts.Changed==sends-1);
                first=Math.Max(0,Math.Min(n-width,first+(delta<0 ? jump : -jump)));
                return true;
            };
        };
        Need(ListProbe.AdvanceRows(facts,n,read,prepare,()=>{}));
        Need(sends>0 && sends<n && observations==sends+1 && facts.Steps==sends && facts.Changed==sends);
        Need(first<=row && row<first+width && (row<facts.First || row>facts.Last));
        Refused(()=>ListProbe.AdvanceRows(facts,n,read,prepare,()=>{}));
        Need(sends==facts.Steps);
    }
    static void StopWheel(string mode) {
        int sends=0,selectionFailures=0;
        var facts=new WindowFacts { Row=9,Clipped=1,SelectionRejected=()=>{++selectionFailures;} };
        Func<VisibleRows> read=delegate {
            var band=new VisibleRows { First=3,Last=7 };
            if(mode=="missing") return new VisibleRows();
            if(mode=="horizontal") band.Last=9;
            if(mode=="unsupported") band.SelectionKnown=false;
            if(mode=="selected") band.Selection=1u<<9;
            if(sends==0 || mode=="still") return band;
            band.First=mode=="reverse" ? 0 : mode=="overshoot" ? 10 : 6;
            band.Last=band.First+4;
            if(mode=="selection") band.Selection=1u<<3;
            if(mode=="geometry") band.Area=new System.Windows.Rect(1,2,3,4);
            return band;
        };
        Func<VisibleRows,int,Func<bool>> prepare=delegate(VisibleRows band,int delta) {
            Need(delta==-120 && sends==0);
            if(mode=="cancel") throw new InvalidOperationException();
            if(mode=="no_anchor") return null;
            return delegate { ++sends;return mode!="timeout"; };
        };
        Func<bool> attempt=()=>ListProbe.AdvanceRows(facts,25,read,prepare,()=>{});
        if(mode=="cancel") Refused(()=>attempt());
        else Need(!attempt());
        bool noSend=mode=="cancel" || mode=="no_anchor" || mode=="missing" ||
            mode=="horizontal" || mode=="unsupported" || mode=="selected";
        Need(facts.Steps==sends && sends==(noSend ? 0 : 1) && facts.Changed==0);
        Need(selectionFailures==(mode=="unsupported" || mode=="selection" || mode=="selected" ? 1 : 0));
        if(mode=="missing") Need(facts.First==-1 && facts.Last==-1);
        else {
            Need(facts.First==3 && facts.Last==(mode=="horizontal" ? 9 : 7));
            Refused(()=>attempt());
        }
    }
    public static string Check() {
        Geometry();
        foreach(int n in new int[]{25,32}) for(int row=0;row<n;row++)
            foreach(int step in new int[]{1,3}) Progress(n,row,5,step);
        foreach(string mode in new string[]{"cancel","timeout","still","reverse","overshoot","selection",
                                            "geometry","missing","horizontal","unsupported","selected","no_anchor"})
            StopWheel(mode);
        foreach(string mode in new string[]{"visible","scroll","maximize","blocked","lost","denied"})
            Reveal(mode);
        foreach(string mode in new string[]{"delayed","absent","changed","other","cancel"})
            Dialog(mode);
        string raw=new string('a',32)+"|P2|P1=PC-PT;P2=PC-PT;S=Server-PT|"+
            "user01@example.test=Connectivity Test.;user02@example.test=SP3 Mail 000002;user01@example.test=Connectivity Test.";
        var scope=WorkspaceScope.ForBatch(raw,1,2,3,4,()=>true);
        Need(scope.RecipientName=="P2" && scope.Shape(3,7) && !scope.CanProceed());
        scope.Authorize(challenge=>challenge=="authorize:"+scope.Profile ? "allow" : "stop");
        Need(scope.CanProceed());
        Refused(()=>scope.Authorize(challenge=>"allow"));
        Refused(()=>WorkspaceScope.Configured(scope.Profile,()=>true));
        foreach(string bad in new string[]{null,"",raw+";",raw+"|",raw.Replace("|P2|","|S|"),
            raw.Replace("P2=PC","P1=PC"),raw.Replace("Server-PT","PC-PT"),
            raw.Replace("P2=PC","p2=PC"),raw.Replace("user01","user#1"),
            raw.Replace("000002","000002x"),raw.Replace("Test.","Test.\n")})
            Refused(()=>WorkspaceScope.ForBatch(bad,1,2,3,4,()=>true));

        var expected=scope.Batch;
        var first=expected[0];var second=expected[1];
        var reordered=new string[][] {first,first,second};
        Need(MailProbe.Matches(expected,reordered,null));
        Need(MailProbe.Matches(expected,reordered,reordered));
        Need(!MailProbe.Matches(expected,reordered,expected));
        Need(!MailProbe.Matches(expected,new string[][]{first,second},null));
        Need(!MailProbe.Matches(expected,new string[][]{first,second,second},null));
        var swapped=new string[][] {
            new string[]{first[0],second[1]},new string[]{second[0],first[1]},first};
        Need(!MailProbe.Matches(expected,swapped,null));
        for(int n=0;n<=33;++n) {
            var rows=new string[n][];
            for(int i=0;i<n;i++) rows[i]=expected[i%3];
            Need(MailProbe.Matches(rows,rows,null)==(n>0 && n<=32));
        }
        return scope.Profile;
    }
}
'@
Add-Type -ReferencedAssemblies @("UIAutomationClient","UIAutomationTypes","WindowsBase") -TypeDefinition $code
[PublicReceiptCheck]::Check()
