# Compile exactly the configured source set. Use only injected, pure control paths.
$ErrorActionPreference = "Stop"
$dir = (Resolve-Path (Join-Path $PSScriptRoot "../../../scripts/sp3/private_qt")).ProviderPath
$code = ""
foreach ($file in "OwnedView.cs","Workspace.cs","ViewMenu.cs","DeviceTable.cs","ListProbe.cs","Recipient.cs","DirectedName.cs","DesktopTab.cs","mail/MailSetup.cs","mail/MailProbe.cs","mail/Configured.cs") {
    $code += [Environment]::NewLine + [IO.File]::ReadAllText((Join-Path $dir $file))
}
$code += @'

internal sealed partial class WorkspaceScope {
    internal TableFacts SyntheticTable(int count, bool masked) {
        var names=new List<string>(inventory.Keys);
        names.Reverse();
        var table=new TableFacts { Grids=1, Private=masked ? 1 : 0 };
        table.Dimension(count,7,Shape(count,7));
        if (Shape(count,7)) {
            ++table.Tables;
            if (Match(count,7,i=>names[i],i=>inventory[names[i]],table)!=names.IndexOf(RecipientName))
                throw new Exception("target");
        }
        if (Actionable(table)!=(count==9 && !masked)) throw new Exception("action");
        return table;
    }
}

public static class CheckDiagnostic {
    static MenuFacts Menu() {
        return new MenuFacts { Stage="observed", Attempted=true, Expanded=true,
            Restored=true, PrivateDesktop=true, Items=4, HelpMatches=1, Labels=1,
            Invokable=1, Shortcuts=1, Matches=1 };
    }
    static ListFacts Grid(WorkerDiagnostic diagnostic,int count,bool masked,bool inspection) {
        var scope=WorkspaceScope.Configured("A2",()=>true);
        scope.Authorize(request=>request==(inspection ? "inspect:A2" : "authorize:A2") ? "allow" : "stop",inspection);
        if (scope.Inspection!=inspection) throw new Exception("wrong role");
        bool repeated=true;
        try { scope.Authorize(request=>"allow",!inspection); }
        catch (InvalidOperationException) { repeated=false; }
        if (repeated) throw new Exception("replay");
        var f=new ListFacts { Menu=Menu() };
        diagnostic.Profile="A2";
        diagnostic.Step("grid");
        ListProbe.Measure(f,scope.RequirePermission,()=>f.Counts=4,delegate {
            var table=scope.SyntheticTable(count,masked);
            var cell=new CellFacts { Enabled=true, Invoke=true, Select=true };
            if (!scope.Actionable(table)) diagnostic.Stop(masked ? "private" : "shape");
            ListProbe.Retain(f,table,cell,cell,scope,diagnostic);
        },()=>{},()=>{},()=>true,diagnostic);
        return f;
    }
    public static InventoryResult Inventory(int count,bool masked) {
        var f=new InventoryResult();
        f.Inventory=Grid(f.Diagnostic,count,masked,true);
        f.Diagnostic.Finish(f.Inventory.Closed && f.Inventory.Menu.Restored);
        return f;
    }
    public static ClickResult Device(bool returned) {
        var f=new ClickResult();
        f.List=Grid(f.Diagnostic,9,false,false);
        f.Diagnostic.DpiEntered=f.Diagnostic.DpiRestored=true;
        f.Click.Stage="recheck";
        int calls=0;
        try {
            Recipient.Visit(f,delegate {
                DirectedName.Pair(f.Click,()=>returned,down=>{ ++calls; return true; },()=>true);
            },delegate { throw new TimeoutException(); },()=>null,
            (handle,focused)=>{throw new Exception("unexpected close");},()=>false,f.Click);
            throw new Exception("missing stop");
        } catch(TimeoutException error) { f.Diagnostic.Capture(error); }
          catch(InvalidOperationException error) { f.Diagnostic.Capture(error); }
        if (calls!=(returned ? 2 : 0) || f.Attempted!=returned || f.Returned!=returned ||
            f.Diagnostic.ObserveAttempted) throw new Exception("handoff");
        bool replay=true;
        try { Recipient.Visit(f,()=>{},null,null,null,null,f.Click); }
        catch (InvalidOperationException) { replay=false; }
        if (replay) throw new Exception("replayed handoff");
        return f;
    }
    public static void Signals() {
        if (!DeviceTable.Unselected(false)) throw new Exception("unselected");
        foreach (object value in new object[]{ true, null, AutomationElement.NotSupported, 0, "False" })
            if (DeviceTable.Unselected(value)) throw new Exception("selection");
        DeviceTable.RequireVisible(false);
        foreach(object offscreen in new object[] { true, null, 0, "False" }) {
            var diagnostic=new WorkerDiagnostic();
            diagnostic.Step("cell");
            try { DeviceTable.RequireVisible(offscreen); }
            catch (Exception e) { diagnostic.Capture(e); }
            diagnostic.Stop("release");
            if (diagnostic.Cause!="bounds" || diagnostic.Phase!="cell") throw new Exception("visibility");
        }
        const string path=@"C:\Private\CANCEL";
        foreach (string mode in new string[]{"cancel_access","cancelled","cancel_path","none"}) {
            var diagnostic=new WorkerDiagnostic();
            bool active=Configured.Active(path,diagnostic,delegate(string file) {
                if (mode=="cancel_access") throw new UnauthorizedAccessException();
                if (mode=="cancel_path") throw new System.IO.DirectoryNotFoundException();
                if (file!=path) return System.IO.FileAttributes.Directory;
                if (mode=="none") throw new System.IO.FileNotFoundException();
                return System.IO.FileAttributes.Normal;
            });
            if (active!=(mode=="none") || diagnostic.Cause!=mode) throw new Exception("signal");
        }
    }
}
'@
Add-Type -ReferencedAssemblies @("UIAutomationClient","UIAutomationTypes","WindowsBase") -TypeDefinition $code
[CheckDiagnostic]::Signals()
[CheckDiagnostic]::Inventory(10,$false) | ConvertTo-Json -Compress -Depth 7
[CheckDiagnostic]::Inventory(9,$true) | ConvertTo-Json -Compress -Depth 7
[CheckDiagnostic]::Device($false) | ConvertTo-Json -Compress -Depth 7
[CheckDiagnostic]::Device($true) | ConvertTo-Json -Compress -Depth 7
[CheckDiagnostic]::Inventory(9,$false) | ConvertTo-Json -Compress -Depth 7
