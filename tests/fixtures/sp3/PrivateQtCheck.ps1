# Compile the isolated worker without starting a lab or sending input.
$ErrorActionPreference = "Stop"
$dir = (Resolve-Path "scripts/sp3/private_qt").ProviderPath
$code = ""
foreach ($file in "OwnedView.cs","Workspace.cs","ViewMenu.cs","DeviceTable.cs","ListProbe.cs","Recipient.cs","DirectedName.cs","DesktopTab.cs") {
    $code += [Environment]::NewLine + [IO.File]::ReadAllText((Join-Path $dir $file))
}
foreach ($file in "mail/MailSetup.cs","mail/MailProbe.cs") {
    $code += [Environment]::NewLine + [IO.File]::ReadAllText((Join-Path $dir $file))
}
$code += [Environment]::NewLine + [IO.File]::ReadAllText((Resolve-Path "tests/fixtures/sp3/SetupCheck.cs").ProviderPath)
$code += @'

public static class CheckPrivate {
    public static void Check() {
        try {
            OwnedView.Bind(0,0,IntPtr.Zero,IntPtr.Zero);
            throw new Exception("unbound desktop accepted");
        } catch (InvalidOperationException) {}
        for (int mask=0; mask<16; mask++) {
            var facts=new ClickFacts();
            int down=0,up=0,calls=0;
            DirectedName.Pair(facts,
                () => ++calls==1 || (mask & 1)==0,
                press => {
                    if(press) { down++; return (mask & 2)==0; }
                    up++;
                    return (mask & 4)==0;
                }, () => (mask & 8)==0);
            if (!facts.Bound || down!=1 || up!=1-(mask & 1) ||
                facts.Down!=((mask & 2)==0) || facts.Up!=((mask & 5)==0) ||
                facts.CaptureFree!=((mask & 9)==0))
                throw new Exception("click receipt");
            try {
                DirectedName.Pair(facts,()=>true,press=>true,()=>true);
                throw new Exception("replay");
            } catch (InvalidOperationException) {}
        }
    }
}
'@
Add-Type -ReferencedAssemblies @("UIAutomationClient","UIAutomationTypes","WindowsBase") -TypeDefinition $code
[CheckPrivate]::Check()
[SetupCheck]::Check()
"VERIFIED private Qt controls"
