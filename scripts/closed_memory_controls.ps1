# Offline assembly. The private provisioner supplies reviewed text before
# computing its controller pins. This function cannot start a lab or issue a grant.
function New-ClosedMemoryControls {
    param([string]$Monitor, [string]$Driver, [string]$Profile)
    $ErrorActionPreference = 'Stop'
    if ($Profile -cnotin 'scale','diagnostic') { throw 'Memory profile required' }
    function Digest([string]$text) {
        $hash = [Security.Cryptography.SHA256]::Create()
        try { return [BitConverter]::ToString($hash.ComputeHash([Text.Encoding]::UTF8.GetBytes($text))).Replace('-','') }
        finally { $hash.Dispose() }
    }
    if ((Digest $Monitor) -ne 'e6c81d1289cba76d618ae4e6f770019d723113d6a5c572804e70ae627d342fc7' -or
        (Digest $Driver) -ne 'e97b59d8943ed0b307b08f3cf1fe377576f13382f9d76c1924bec1865a0b2b64') {
        throw 'Unreviewed memory control inputs'
    }
    $policy = [IO.File]::ReadAllText("$PSScriptRoot/closed_memory_policy.ps1")
    $sample = [IO.File]::ReadAllText("$PSScriptRoot/closed_memory_sampler.ps1")
    $init = @'
$memory = @{Stage=$dir; Profile='PROFILE'; Boxes=(Join-Path $env:LOCALAPPDATA 'packet-tracer-mcp/agent/v1')}
'@
    $observe = @'
            if($observedImage -eq $Image){
                try {
                    Update-ClosedMemory $memory $p $items[0] $record ([DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds())
                } catch {
                    # Withhold pulses. Keep monitoring process custody during shutdown.
                    if ($memory.Bound -and !$memory.Done) {
                        try { Stop-ClosedMemory $memory }
                        catch { $record.memoryStopError=$_.Exception.GetType().Name }
                    }
                    $memory.Done=$true
                    $record.memoryError=$_.Exception.GetType().Name
                }
                continue
            }
'@
    $gate = @'
    expires=check("entry")
    require(role=="deploy" and m["profile"]=="full", "MEMORY_SCOPE")
    pending=stage/"memory-bind.pending"
    write_once(pending,session.encode())
    os.rename(pending,stage/"memory-bind.txt")
    until=time.monotonic()+3
    while True:
        still_bound()
        require(not (box/"memory-drain").exists(), "MEMORY_DRAIN")
        now=stamp()//2000
        pulse=next((p for p in (box/f"memory-{n}.txt" for n in (now,now-1)) if p.exists()),None)
        if pulse is not None:
            require(plain(pulse).read_bytes()==session.encode(), "MEMORY_TELEMETRY_LOST")
            break
        require(time.monotonic()<until, "MEMORY_TELEMETRY_LOST")
        time.sleep(0.05)
'@
    $lf = [char]10
    $start = '$lock=[IO.File]::Open('
    $Monitor = $Monitor.Replace($start, $policy+$lf+$sample+$lf+$init.Replace('PROFILE',$Profile)+$lf+$start)
    $Monitor = $Monitor.Replace('            if($observedImage -eq $Image){continue}', $observe)
    $Driver = $Driver.Replace('    expires=check("entry")',$gate)
    if (!$Monitor.Contains($observe) -or !$Monitor.Contains($sample) -or !$Driver.Contains($gate)) {
        throw 'Memory control assembly failed'
    }
    $errors = $null
    [void][Management.Automation.Language.Parser]::ParseInput($Monitor,[ref]$null,[ref]$errors)
    if ($errors) { throw 'Invalid monitor syntax' }
    return @{Monitor=$Monitor; Driver=$Driver; DriverHash=(Digest $Driver); MonitorHash=(Digest $Monitor)}
}

# Call only on the unsealed in-memory deployment inputs, before the provisioner
# computes its asset index. Never alter an installed kit or a consumed grant.
function Set-ClosedMemoryControls {
    param([hashtable]$Patch, [hashtable]$New, [string]$Profile)
    $key = 'Run\Monitor-Private.ps1'
    $controls = New-ClosedMemoryControls $Patch[$key] $New['drive.py'] $Profile
    $old = 'E97B59D8943ED0B307B08F3CF1FE377576F13382F9D76C1924BEC1865A0B2B64'
    $pins = @{}
    foreach ($file in 'work\deploy-start.ps1','work\deploy-drive.ps1') {
        $text = $New[$file]
        if (!$text -or [regex]::Matches($text, $old).Count -ne 1) { throw 'Unexpected driver pin' }
        $pins[$file] = $text.Replace($old, $controls.DriverHash)
    }
    $Patch[$key] = $controls.Monitor
    $New['drive.py'] = $controls.Driver
    foreach ($file in $pins.Keys) { $New[$file] = $pins[$file] }
}
