# Only synthetic jobs, synthetic mailboxes and a new temporary directory.
param([Parameter(Mandatory)][string]$Scratch)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
. "$root/scripts/closed_memory_policy.ps1"
. "$root/scripts/closed_memory_sampler.ps1"
. "$root/scripts/closed_memory_controls.ps1"

function Check($ok, $message) { if (!$ok) { throw $message } }
function Refuses($operation, $message) {
    try { & $operation } catch { return }
    throw $message
}
function Scenario($label) {
    $folder = Join-Path $Scratch $label
    $box = Join-Path $folder $session
    $null = New-Item -ItemType Directory -Path $box
    foreach ($name in 'watcher.once','session.txt') {
        [IO.File]::WriteAllText("$folder/$name", $session)
    }
    return @{Boxes=$folder;Stage=$folder;Profile='scale'}
}
function Sample($state, $time) {
    Update-ClosedMemory $state $owner $processInfo $record $time
}
function Bind($state) { [IO.File]::WriteAllText("$($state.Stage)/memory-bind.txt",$session) }

$session = 'f' * 32
$processInfo = @{Id=234;StartTime=[datetime]::UtcNow;PrivateMemorySize64=2GB}
$record = @{run=('b' * 32);number=234;startTicks=$processInfo.StartTime.Ticks;custody=$true}
$job = @{Member=$true;Active=2;Flags=768;ProcessBytes=[uint64]8GB;JobBytes=[uint64]10GB;
         PeakProcess=[uint64]2GB;PeakJob=[uint64]3GB}
$owner = [PSCustomObject]@{Job=$job}
$owner | Add-Member ScriptMethod InspectJob {
    param($live)
    if (!$live) { throw 'Missing live check' }
    return $this.Job
}

$s = Scenario 'levels'
Sample $s 1999
Check (!$s.Session) 'Wrote before binding'
Bind $s
Sample $s 2000
Sample $s 2500
$box = $s.Box
Check ([IO.File]::ReadAllBytes("$box/memory-1.txt").Length -eq 32) 'Pulse encoding'
Check ([IO.File]::ReadAllText("$box/memory-1.txt") -ceq $session) 'Pulse binding'
$job.PeakJob = [uint64]7GB
Sample $s 4000
Check ([IO.File]::ReadAllText("$box/memory-warn") -ceq $session) 'Job warning'
$job.PeakProcess = [uint64]7GB
Sample $s 6000
Check ([IO.File]::ReadAllText("$box/memory-drain") -ceq $session) 'Process drain'
Sample $s 8000
Check ($s.Done -and !(Test-Path "$box/memory-3.txt")) 'Pulse after drain'
$csv = @(Import-Csv -LiteralPath $s.Log)
Check (($csv.decision -join '/') -ceq 'normal/normal/warn/drain') 'Transitions'
Check ($csv[0].session -ceq $session -and $csv[0].run -ceq $record.run) 'Trace identity'

$job.PeakProcess = [uint64]2GB
$job.PeakJob = [uint64]3GB
foreach ($terminal in 'failure.json','result.json','cancel') {
    $s = Scenario $terminal
    Bind $s
    Sample $s 2000
    [IO.File]::WriteAllText("$($s.Box)/$terminal",'{}')
    Sample $s 4000
    Check ($s.Done -and !(Test-Path "$($s.Box)/memory-2.txt")) 'Terminal is frozen'
}
$s = Scenario 'foreign'
[IO.File]::WriteAllText("$($s.Stage)/memory-bind.txt",'e'*32)
Refuses {Sample $s 2000} 'Foreign session'
$s = Scenario 'faults'
Bind $s
Sample $s 2000
Refuses {Sample $s 1999} 'Backward clock'
$job.Member=$false
Refuses {Sample $s 4000} 'Lost job membership'
$job.Member=$true
$record.startTicks++
Refuses {Sample $s 4000} 'Reused PID'
$record.startTicks--
$job.ProcessBytes=9GB
Refuses {Sample $s 4000} 'Cap drift'
$job.ProcessBytes=8GB
[IO.File]::WriteAllText("$($s.Box)/memory-2.txt",'foreign')
Refuses {Sample $s 4000} 'Duplicate publication'
Check ([IO.File]::ReadAllText("$($s.Box)/memory-2.txt") -ceq 'foreign') 'Overwrite'
Refuses {New-ClosedMemoryControls 'unknown' 'unknown' 'scale'} 'Unpinned controls'

$s = Scenario 'blocked-log'
Bind $s
Sample $s 2000
$s.Log = $s.Stage
$job.PeakJob = [uint64]9GB
Refuses {Sample $s 4000} 'Blocked trace must report failure'
Check ([IO.File]::Exists("$($s.Box)/memory-drain")) 'Drain lost when trace write failed'

'Memory sampler checks passed'
