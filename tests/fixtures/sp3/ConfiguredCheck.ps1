# Compile the configured sources and run pure controls. No launcher or worker entry.
$ErrorActionPreference = "Stop"
$dir = (Resolve-Path (Join-Path $PSScriptRoot "../../../scripts/sp3/private_qt")).ProviderPath
$code = ""
foreach ($file in "OwnedView.cs","Workspace.cs","ViewMenu.cs","DeviceTable.cs","ListProbe.cs","Recipient.cs","DirectedName.cs","DesktopTab.cs","mail/MailSetup.cs","mail/MailProbe.cs","mail/Configured.cs") {
    $code += [Environment]::NewLine + [IO.File]::ReadAllText((Join-Path $dir $file))
}
$code += @'

internal sealed partial class WorkspaceScope {
    internal void TestInventory(int count) {
        var names=new List<string>(inventory.Keys);
        names.Reverse();
        int target=names.IndexOf(RecipientName);
        Func<int,string> name=i=>names[i];
        Func<int,string> model=i=>inventory[names[i]];
        if (names.Count!=count || target<0 || model(target)!="PC-PT") throw new Exception("inventory");
        for(int width=0; width<=8; width++) {
            int expected=width==5 || width==7 ? target : -1;
            if(Match(count,width,name,model,new TableFacts())!=expected)
                throw new Exception("width");
        }
        for(int n=0;n<=count+2;n++) {
            if(n!=count && Match(n,5,name,model,new TableFacts())!=-1)
                throw new Exception("size");
        }
        for(int row=0;row<count;row++) {
            string[] wrong={null,name(row).ToLowerInvariant(),name(row)+" ",name((row+1)%count)};
            foreach(var replacement in wrong) {
                if(Match(count,5,i=>i==row?replacement:name(i),model,new TableFacts())!=-1)
                    throw new Exception("identity");
            }
            if(Match(count,5,name,i=>i==row?"other":model(i),new TableFacts())!=-1)
                throw new Exception("model");
        }
        var facts=new TableFacts { Grids=1, Tables=1 };
        if(Match(count,7,name,model,facts)!=target || !Actionable(facts))
            throw new Exception("missing target");
        facts.Private++;
        if(Actionable(facts)) throw new Exception("privacy");
        facts.Private=0;
        facts.Grids++;
        if(Actionable(facts)) throw new Exception("extra grid");
        // The original A1-29 list had three grids and one skipped sibling.
        var native=new TableFacts { Private=1 };
        ++native.Grids;
        native.Dimension(0,2,false);
        ++native.Grids;
        native.Dimension(count,7,true);
        ++native.Tables;
        if(Match(count,7,name,model,native)!=target) throw new Exception("mapping");
        ++native.Grids;
        native.Dimension(2,3,false);
        if(!Actionable(native)) throw new Exception("native list");
        var list=new ListFacts();
        var cell=new CellFacts { Enabled=true, Invoke=true, Select=true };
        ListProbe.Retain(list,native,cell,cell,this,new WorkerDiagnostic());
        if(list.RecipientName!=cell || list.RecipientModel!=cell || list.Private!=1 ||
           list.Grids!=3 || list.Tables!=1) throw new Exception("retention");
        ++native.Private;
        if(Actionable(native)) throw new Exception("extra sibling");
        --native.Private;
        native.Shapes[0]=count;
        native.Shapes[1]=5;
        if(Actionable(native)) throw new Exception("duplicate shape");
        native.Shapes[0]=-1;
        if(Actionable(native)) throw new Exception("unknown grid");
    }
}

public static class ConfiguredCheck {
    static void Refused(Action action) {
        try { action(); }
        catch(InvalidOperationException) { return; }
        throw new Exception("accepted");
    }
    public static void Check() {
        foreach(var profile in new string[] {null,"A4","A2-reply","a1-reply","A1-Reply","A1-reply ","a2","A1 ","A3\n"}) {
            Refused(()=>WorkspaceScope.Configured(profile,()=>true));
        }
        foreach (var state in new string[] {"recipient","unfocused","other",null}) {
            var facts=new RecipientFacts();
            int closed=0, opened=0;
            Recipient.Visit(facts,()=>{},()=>new IntPtr(11),()=>state,
                (h,focused)=>{closed++;if (focused) opened++;},()=>true);
            if (closed!=(state=="recipient" || state=="unfocused" ? 1 : 0) ||
                opened!=(state=="recipient" ? 1 : 0)) throw new Exception("dialog");
        }
        int n=0;
        foreach(var profile in new string[] {"A1","A1-reply","A2","A3"}) {
            bool active=true;
            var scope=WorkspaceScope.Configured(profile,()=>active);
            scope.TestInventory(new int[]{4,4,9,16}[n++]);
            if (profile=="A1-reply") {
                if (scope.Sender!="user02" || scope.RecipientName!="HQ-DEFAULT-PC-01")
                    throw new Exception("wrong direction");
                var inspect=WorkspaceScope.Configured(profile,()=>active);
                inspect.Authorize(request=>request=="inspect:A1-reply"?"allow":"stop",true);
                if (!inspect.Inspection) throw new Exception("role");
                Refused(()=>inspect.Authorize(request=>"allow"));
                Refused(()=>WorkspaceScope.Configured(profile,()=>active).Authorize(
                    request=>request=="authorize:A1"?"allow":"stop"));
            }
            string sender=scope.Sender+"@example.invalid", marker="MCP-E6-MAIL-"+new string('a',32);
            if (!Configured.Expected(scope,sender,marker) || Configured.Expected(scope,sender,marker+" ") ||
                Configured.Expected(scope,"other@example.invalid",marker) || Configured.Expected(scope,null,marker) ||
                Configured.Expected(scope,sender,null)) throw new Exception("metadata");
            Refused(()=>scope.RequirePermission());
            foreach(var reply in new string[] {null,"Allow","stop","allow "}) {
                Refused(()=>WorkspaceScope.Configured(profile,()=>true).Authorize(request=>reply));
            }
            Refused(()=>WorkspaceScope.Configured(profile,()=>active).Authorize(request=>{active=false;return "allow";}));
            Refused(()=>WorkspaceScope.Configured(profile,()=>active).Authorize(request=>{throw new Exception("cancelled");}));
            active=true;
            scope.Authorize(request=>request=="authorize:"+profile ? "allow" : "stop");
            scope.RequirePermission();
            Refused(()=>scope.Authorize(request=>{throw new Exception("replay");}));
            active=false;
            Refused(()=>scope.RequirePermission());
        }
    }
}
'@
Add-Type -ReferencedAssemblies @("UIAutomationClient","UIAutomationTypes","WindowsBase") -TypeDefinition $code
[ConfiguredCheck]::Check()
"VERIFIED configured Qt controls"
