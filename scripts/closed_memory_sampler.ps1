# Embedded only in the supervised deployment monitor. No process lookup or launch.
function Prepare-MemoryMarker($State, $Name) {
    $pending = Join-Path $State.Stage $Name
    $bytes = [Text.Encoding]::ASCII.GetBytes($State.Session)
    $stream = [IO.File]::Open($pending, 'CreateNew', 'Write', 'None')
    try { $stream.Write($bytes, 0, $bytes.Length) } finally { $stream.Dispose() }
}

function Publish-MemoryMarker($State, $Name) {
    Prepare-MemoryMarker $State $Name
    [IO.File]::Move((Join-Path $State.Stage $Name), (Join-Path $State.Box $Name))
}

function Stop-ClosedMemory($State) {
    # Reserve the bytes before the first pulse. Do not depend on logging or
    # additional file data allocation after a drain decision.
    [IO.File]::Move("$($State.Stage)/memory-drain", "$($State.Box)/memory-drain")
    $State.Done = $true
}

function Update-ClosedMemory($State, $Owner, $Process, $Record, $Now) {
    if ($State.Done) { return }
    $State.Bound = $false
    $stage = $State.Stage
    $bind = Join-Path $stage 'memory-bind.txt'
    if (!$State.Session) {
        if (![IO.File]::Exists($bind)) { return }
        $session = [IO.File]::ReadAllText($bind)
        if ($session -cnotmatch '^[a-f0-9]{32}\z' -or
            [IO.File]::ReadAllText("$stage/session.txt").Trim() -cne $session -or
            [IO.File]::ReadAllText("$stage/watcher.once") -cne $session) { throw 'Memory binding' }
        $State.Session = $session
        $State.Box = Join-Path $State.Boxes $session
        $State.Log = Join-Path $stage 'memory.csv'
        $State.Level = 'normal'
        $State.Slot = -1
        $State.Count = 0
        $State.Time = 0
        $stream = [IO.File]::Open($State.Log, 'CreateNew', 'Write', 'None')
        $stream.Dispose()
        [IO.File]::AppendAllText($State.Log, "utcMs,run,session,pid,profile,privateBytes,processPeak,jobPeak,decision" + [Environment]::NewLine)
    }
    $box = $State.Box
    if (([IO.File]::GetAttributes($box) -band [IO.FileAttributes]::ReparsePoint) -or
        !$Record.custody -or $Process.Id -ne $Record.number -or
        $Process.StartTime.ToUniversalTime().Ticks -ne [long]$Record.startTicks) { throw 'Memory identity' }
    foreach ($path in "$stage/stopping","$box/cancel","$box/result.json","$box/failure.json") {
        if ([IO.File]::Exists($path)) { $State.Done = $true; return }
    }
    $job = $Owner.InspectJob($true)
    if (!$job.Member -or $job.Active -lt 1 -or $job.Flags -ne 768 -or
        $job.ProcessBytes -ne 8GB -or $job.JobBytes -ne 10GB -or
        $Now -lt $State.Time -or $State.Count -ge 21600) { throw 'Memory custody' }
    if (!$State.Count) { Prepare-MemoryMarker $State 'memory-drain' }
    $State.Bound = $true
    $decision = Get-ClosedMemoryDecision -Previous $State.Level -Profile $State.Profile `
        -ProcessPeak ([long]$job.PeakProcess) -JobPeak ([long]$job.PeakJob) `
        -ProcessLimit ([long]$job.ProcessBytes) -JobLimit ([long]$job.JobBytes)
    if ($decision -isnot [string] -or $decision -cnotin "normal","warn","drain") { throw "Memory decision" }
    if ($decision -ceq 'drain') { Stop-ClosedMemory $State }
    $row = $Now,$Record.run,$State.Session,$Process.Id,$State.Profile,
        $Process.PrivateMemorySize64,$job.PeakProcess,$job.PeakJob,$decision
    [IO.File]::AppendAllText($State.Log, ($row -join ',') + [Environment]::NewLine)
    $State.Count++
    $State.Time = $Now
    if ($State.Done) { return }
    if ($decision -cne $State.Level) {
        Publish-MemoryMarker $State "memory-$decision"
        $State.Level = $decision
    }
    $slot = [long][Math]::Floor($Now / 2000)
    if ($slot -gt $State.Slot) {
        Publish-MemoryMarker $State "memory-$slot.txt"
        $State.Slot = $slot
    }
}
