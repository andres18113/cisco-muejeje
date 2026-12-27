param(
    [Parameter(Mandatory=$true)][int]$ProcessId,
    [Parameter(Mandatory=$true)][long]$StartTicks,
    [Parameter(Mandatory=$true)][long]$Document,
    [Parameter(Mandatory=$true)][long]$LogHandle,
    [Parameter(Mandatory=$true)][string]$Profile
)
$ErrorActionPreference = "Stop"
try {
    if ($env:SP3_DESK -cnotmatch '\ASP3D[0-9a-f]{32}\z' -or $Profile -cnotmatch '\AA[123]\z') { exit 3 }
    $dir = Split-Path -Parent $PSScriptRoot
    $code = ""
    foreach ($file in "OwnedView.cs","Workspace.cs","ViewMenu.cs","DeviceTable.cs","ListProbe.cs","Recipient.cs","DirectedName.cs","DesktopTab.cs","mail/MailSetup.cs","mail/MailProbe.cs","mail/Configured.cs") {
        $code += [Environment]::NewLine + [IO.File]::ReadAllText((Join-Path $dir $file))
    }
    Add-Type -ReferencedAssemblies @("UIAutomationClient","UIAutomationTypes","WindowsBase") -TypeDefinition $code
    [Configured]::Run($ProcessId,$StartTicks,$Document,$LogHandle,$Profile) | ConvertTo-Json -Compress -Depth 7
} catch { exit 2 }
