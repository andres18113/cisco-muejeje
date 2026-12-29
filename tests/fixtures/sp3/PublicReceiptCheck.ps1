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
    public static string Check() {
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
