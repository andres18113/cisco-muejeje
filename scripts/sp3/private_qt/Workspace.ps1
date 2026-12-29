param(
    [Parameter(Mandatory=$true)][int]$ProcessId,
    [Parameter(Mandatory=$true)][long]$StartTicks,
    [Parameter(Mandatory=$true)][long]$Document,
    [Parameter(Mandatory=$true)][long]$LogHandle
)
$ErrorActionPreference="Stop"
$phase = "bootstrap"
$status = 2
try {
    if ($env:SP3_DESK -cnotmatch '\ASP3D[0-9a-f]{32}\z') {
        $status = 3
        throw [System.InvalidOperationException]::new()
    }
    $phase = "source"
    $code=""
    foreach($file in 'OwnedView.cs','Workspace.cs','ViewMenu.cs','DeviceTable.cs','ListProbe.cs','Recipient.cs','DirectedName.cs','DesktopTab.cs') {
        $code+=[Environment]::NewLine+[IO.File]::ReadAllText((Join-Path $PSScriptRoot $file))
    }
    $phase = "compile"
    Add-Type -ReferencedAssemblies @("UIAutomationClient","UIAutomationTypes","WindowsBase") -TypeDefinition $code
    $phase = "run"
    $result = [Recipient]::ClickName($ProcessId,$StartTicks,$Document,$LogHandle)
    $phase = "serialize"
    $payload = ConvertTo-Json -InputObject $result -Compress -Depth 5
} catch {
    $cause = "exception"
    $failure = $_.Exception.GetBaseException()
    if ($status -eq 3) { $cause = "precondition" }
    elseif ($failure -is [UnauthorizedAccessException] -or $failure -is [System.Security.SecurityException]) { $cause = "access" }
    elseif ($failure -is [TimeoutException]) { $cause = "timeout" }
    $record = @{Failure=@{Phase=$phase;Cause=$cause}}
    [Console]::Out.WriteLine((ConvertTo-Json -InputObject $record -Compress -Depth 3))
    exit $status
}
[Console]::Out.WriteLine($payload)
