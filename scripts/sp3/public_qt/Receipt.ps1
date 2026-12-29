param(
    [Parameter(Mandatory=$true)][int]$ProcessId,
    [Parameter(Mandatory=$true)][long]$StartTicks,
    [Parameter(Mandatory=$true)][long]$Document,
    [Parameter(Mandatory=$true)][long]$LogHandle
)
$ErrorActionPreference = "Stop"
$phase = "bootstrap"
try {
    if ($env:SP3_DESK -cnotmatch '\ASP3D[0-9a-f]{32}\z' -or !$env:SP3_BATCH) {
        throw [System.InvalidOperationException]::new()
    }
    $phase = "source"
    $dir = Join-Path (Split-Path -Parent $PSScriptRoot) "private_qt"
    $code = ""
    foreach ($file in "OwnedView.cs","Workspace.cs","ViewMenu.cs","DeviceTable.cs","ListProbe.cs","Recipient.cs","DirectedName.cs","DesktopTab.cs","mail/MailSetup.cs","mail/MailProbe.cs","mail/Configured.cs") {
        $code += [Environment]::NewLine + [IO.File]::ReadAllText((Join-Path $dir $file))
    }
    $code += [Environment]::NewLine + [IO.File]::ReadAllText((Join-Path $PSScriptRoot "Receipt.cs"))
    $phase = "compile"
    Add-Type -ReferencedAssemblies @("UIAutomationClient","UIAutomationTypes","WindowsBase") -TypeDefinition $code
    $phase = "run"
    $result = [PublicReceipt]::Run($ProcessId,$StartTicks,$Document,$LogHandle)
    $phase = "serialize"
    $payload = ConvertTo-Json -InputObject $result -Compress -Depth 7
} catch {
    $cause = "exception"
    $failure = $_.Exception.GetBaseException()
    if ($phase -eq "bootstrap") { $cause = "precondition" }
    elseif ($failure -is [UnauthorizedAccessException] -or $failure -is [System.Security.SecurityException]) { $cause = "access" }
    elseif ($failure -is [TimeoutException]) { $cause = "timeout" }
    $record = @{Failure=@{Phase=$phase;Cause=$cause}}
    [Console]::Out.WriteLine((ConvertTo-Json -InputObject $record -Compress -Depth 3))
    exit 2
}
[Console]::Out.WriteLine($payload)
