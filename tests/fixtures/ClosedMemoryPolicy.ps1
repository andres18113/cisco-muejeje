# Offline tests for scripts/closed_memory_policy.ps1.
# Run: powershell.exe -NoProfile -File tests/fixtures/ClosedMemoryPolicy.ps1
# Exit code 0 means every check passed.

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
. (Join-Path (Join-Path $root 'scripts') 'closed_memory_policy.ps1')

$script:passed = 0
$script:failed = 0

function Add-Result([bool]$Ok, [string]$Label) {
    if ($Ok) {
        $script:passed++
    }
    else {
        $script:failed++
        Write-Output "FAIL $Label"
    }
}

function New-Sample([hashtable]$Change = @{}) {
    $sample = @{
        Previous     = 'normal'
        ProcessPeak  = 1GB
        JobPeak      = 1GB
        ProcessLimit = 8GB
        JobLimit     = 10GB
        Profile      = 'scale'
    }
    foreach ($key in $Change.Keys) { $sample[$key] = $Change[$key] }
    $sample
}

function Test-Decision([string]$Expected, [hashtable]$Change, [string]$Label) {
    $sample = New-Sample $Change
    try { $actual = @(Get-ClosedMemoryDecision @sample) }
    catch { $actual = @("threw: $_") }
    $ok = $actual.Count -eq 1 -and $actual[0] -is [string] -and $actual[0] -ceq $Expected
    Add-Result $ok "$Label expected=$Expected actual=$($actual -join ',')"
}

function Test-Rejected([hashtable]$Sample, [string]$Label) {
    $message = ''
    $actual = @()
    try { $actual = @(Get-ClosedMemoryDecision @Sample) }
    catch { $message = "$_" }
    $ok = $actual.Count -eq 0 -and $message -clike 'Memory policy: *'
    Add-Result $ok "$Label expected=policy error actual=$($actual -join ',') $message"
}

# Exact boundaries at the real 8 GiB process and 10 GiB job caps. Each row
# holds the last byte below a threshold and the first byte at or above it.
$boundaries = @(
    @('scale', 'process', 6012954214L, 'normal', 'warn'),
    @('scale', 'process', 6871947673L, 'warn', 'drain'),
    @('scale', 'job', 7516192767L, 'normal', 'warn'),
    @('scale', 'job', 8589934591L, 'warn', 'drain'),
    @('diagnostic', 'process', 4294967295L, 'normal', 'warn'),
    @('diagnostic', 'process', 5583457484L, 'warn', 'drain'),
    @('diagnostic', 'job', 5368709119L, 'normal', 'warn'),
    @('diagnostic', 'job', 6979321855L, 'warn', 'drain')
)
foreach ($row in $boundaries) {
    foreach ($step in 0, 1) {
        $peak = $row[2] + $step
        if ($row[1] -eq 'process') {
            # A huge job cap isolates the process threshold.
            $change = @{ ProcessPeak = $peak; JobPeak = $peak; JobLimit = 1024GB }
        }
        else {
            $change = @{ JobPeak = $peak }
        }
        $change.Profile = $row[0]
        Test-Decision $row[3 + $step] $change "boundary $($row[0]) $($row[1]) $peak"
    }
}

# Real cap combinations, including either cap deciding alone.
Test-Decision 'normal' @{ ProcessPeak = 5GB; JobPeak = 6GB } 'below both caps'
Test-Decision 'warn' @{ ProcessPeak = 6GB; JobPeak = 6GB } 'process cap warns alone'
Test-Decision 'warn' @{ ProcessPeak = 5GB; JobPeak = 7GB } 'job cap warns alone'
Test-Decision 'drain' @{ ProcessPeak = 7GB; JobPeak = 7GB } 'process cap drains alone'
Test-Decision 'drain' @{ ProcessPeak = 5GB; JobPeak = 8GB } 'job cap drains alone'
Test-Decision 'normal' @{ ProcessPeak = 1; JobPeak = 1 } 'smallest sample'

# Spikes skip warn. Peaks at or above a cap are valid and drain.
Test-Decision 'drain' @{ ProcessPeak = 8GB; JobPeak = 8GB } 'process at cap'
Test-Decision 'drain' @{ ProcessPeak = 8GB + 1; JobPeak = 8GB + 1 } 'process over cap'
Test-Decision 'drain' @{ JobPeak = 10GB + 1 } 'job over cap'
Test-Decision 'drain' @{
    ProcessPeak = [long]::MaxValue; JobPeak = [long]::MaxValue
} 'largest overshoot'
Test-Decision 'normal' @{
    ProcessLimit = [long]::MaxValue; JobLimit = [long]::MaxValue
} 'largest caps'

# Every previous state against every sample level, for both profiles.
$states = @('normal', 'warn', 'drain')
$levels = @{ scale = @(1GB, 6GB, 7GB); diagnostic = @(1GB, 4GB, 6GB) }
foreach ($profileName in 'scale', 'diagnostic') {
    foreach ($before in 0..2) {
        foreach ($now in 0..2) {
            $peak = $levels[$profileName][$now]
            Test-Decision $states[[Math]::Max($before, $now)] @{
                Previous = $states[$before]; Profile = $profileName
                ProcessPeak = $peak; JobPeak = $peak
            } "transition $profileName $($states[$before]) to $($states[$now])"
        }
    }
}

# A carried sequence never steps back when later samples are lower.
$state = 'normal'
$trace = foreach ($peak in 1GB, 6GB, 1GB, 7GB, 6GB, 1GB) {
    $sample = New-Sample @{ Previous = $state; ProcessPeak = $peak; JobPeak = $peak }
    $state = Get-ClosedMemoryDecision @sample
    $state
}
Add-Result (($trace -join ',') -ceq 'normal,warn,warn,drain,drain,drain') "sequence $($trace -join ',')"

# Malformed samples throw, even after drain.
$badNumbers = @($null, 0, -1, [long]::MinValue, 1.5, [double]::NaN, '1073741824', '', $true, [uint64]1GB)
foreach ($field in 'ProcessPeak', 'JobPeak', 'ProcessLimit', 'JobLimit') {
    foreach ($bad in $badNumbers) {
        Test-Rejected (New-Sample @{ $field = $bad }) "$field=[$bad]"
    }
    Test-Rejected (New-Sample @{ $field = @(1GB, 1GB) }) "$field=array"
}
foreach ($bad in $null, '', 'Normal', 'DRAIN', 'unknown', 0) {
    Test-Rejected (New-Sample @{ Previous = $bad }) "Previous=[$bad]"
}
foreach ($bad in $null, '', 'Scale', 'other', 1) {
    Test-Rejected (New-Sample @{ Profile = $bad }) "Profile=[$bad]"
}
foreach ($field in @((New-Sample).Keys)) {
    $sample = New-Sample
    $sample.Remove($field)
    Test-Rejected $sample "missing $field"
}
Test-Rejected (New-Sample @{ ProcessPeak = 2GB; JobPeak = 2GB - 1 }) 'process peak over job peak'
Test-Rejected (New-Sample @{ ProcessLimit = 10GB + 1 }) 'process cap over job cap'
Test-Rejected (New-Sample @{ Previous = 'drain'; JobPeak = $null }) 'malformed after drain'
Test-Decision 'normal' @{ ProcessLimit = 10GB } 'equal caps'

# A silent caller gets an error or nothing, never a state.
$sample = New-Sample @{ JobPeak = $null }
$quiet = @()
try { $quiet = @(Get-ClosedMemoryDecision @sample -ErrorAction SilentlyContinue) } catch { $quiet = @() }
Add-Result ($quiet.Count -eq 0) "silent caller actual=$($quiet -join ',')"

Write-Output "ClosedMemoryPolicy: $script:passed passed, $script:failed failed"
if ($script:failed -gt 0) { exit 1 }
exit 0
