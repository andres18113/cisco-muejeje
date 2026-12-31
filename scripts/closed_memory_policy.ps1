# Pure memory decision for integrated deployments. Dot-source this file.
# Contract: docs/engineering/change-briefs/agent-deployment.md,
# "Controlled memory and interrupted radio operations".

function Get-ClosedMemoryDecision {
    <#
    .SYNOPSIS
    Return normal, warn or drain for one sample of job memory peaks.

    .DESCRIPTION
    The higher of the previous state and the state of either cap wins.
    Thresholds are inclusive: scale warns at 70% and drains at 80%,
    diagnostic warns at 50% and drains at 65%. A peak above its cap is a
    valid observation and drains.

    Invalid input throws and emits nothing. The caller must treat a throw
    or an empty result as missing telemetry, never as normal.

    Parameters are deliberately untyped and optional. PowerShell would
    otherwise turn a null peak into 0, round 1.5 to 2, or prompt for a
    missing value. Every value is checked below instead.
    #>
    [CmdletBinding(PositionalBinding = $false)]
    [OutputType([string])]
    param(
        $Previous,
        $ProcessPeak,
        $JobPeak,
        $ProcessLimit,
        $JobLimit,
        $Profile
    )

    Set-StrictMode -Version 2.0
    # Keep any conversion or arithmetic failure terminating.
    $ErrorActionPreference = 'Stop'

    $states = @('normal', 'warn', 'drain')
    if ($Previous -isnot [string] -or $states -cnotcontains $Previous) {
        throw 'Memory policy: Previous must be normal, warn or drain.'
    }
    if ($Profile -isnot [string] -or @('scale', 'diagnostic') -cnotcontains $Profile) {
        throw 'Memory policy: Profile must be scale or diagnostic.'
    }

    # A live process always has committed memory, so zero means no sample.
    $sample = [ordered]@{
        ProcessPeak  = $ProcessPeak
        JobPeak      = $JobPeak
        ProcessLimit = $ProcessLimit
        JobLimit     = $JobLimit
    }
    foreach ($name in $sample.Keys) {
        $value = $sample[$name]
        if (($value -isnot [long] -and $value -isnot [int]) -or $value -le 0) {
            throw "Memory policy: $name must be a positive integer byte count."
        }
    }
    if ($ProcessLimit -gt $JobLimit) {
        throw 'Memory policy: ProcessLimit exceeds JobLimit.'
    }
    if ($ProcessPeak -gt $JobPeak) {
        throw 'Memory policy: ProcessPeak exceeds JobPeak.'
    }

    if ($Profile -ceq 'scale') {
        $warnPercent = 70
        $drainPercent = 80
    }
    else {
        $warnPercent = 50
        $drainPercent = 65
    }

    # Decimal products are exact for every Int64, without overflow or rounding.
    $level = [array]::IndexOf($states, $Previous)
    foreach ($pair in @(@($ProcessPeak, $ProcessLimit), @($JobPeak, $JobLimit))) {
        $used = [decimal]$pair[0] * 100
        $cap = [decimal]$pair[1]
        if ($used -ge $cap * $drainPercent) {
            $level = 2
        }
        elseif ($used -ge $cap * $warnPercent -and $level -lt 1) {
            $level = 1
        }
    }
    $states[$level]
}
