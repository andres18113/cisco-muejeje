# One-shot MTA helper. The supervisor validates the result and enforces the outer deadline.
param(
    [Parameter(Mandatory=$true)][int]$ProcessId,
    [Parameter(Mandatory=$true)][long]$StartTicks,
    [Parameter(Mandatory=$true)][long]$Document,
    [Parameter(Mandatory=$true)][long]$LogHandle,
    [Parameter(Mandatory=$true)][ValidateSet("baseline","shown","unfocused","hidden","restored")][string]$Phase
)
$ErrorActionPreference = "Stop"
try {
    $code = [IO.File]::ReadAllText((Join-Path $PSScriptRoot "OwnedView.cs"))
    Add-Type -ReferencedAssemblies @("UIAutomationClient","UIAutomationTypes","WindowsBase") -TypeDefinition $code
    [OwnedView]::Run($ProcessId,$StartTicks,$Document,$LogHandle,$Phase) | ConvertTo-Json -Compress
} catch {
    Write-Output '{"Status":"UNKNOWN","Reason":"helper_error"}'
    exit 2
}
