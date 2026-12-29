# Refuse wider users or a remote trust without touching the existing ACL.
$ErrorActionPreference="Stop"
$membership=Get-CimInstance -ClassName Win32_ComputerSystem
if($membership.PartOfDomain -ne $false){throw "host scope"}
$uid=[Security.Principal.WindowsIdentity]::GetCurrent().User
$rules=(Get-Acl -LiteralPath (Join-Path $env:LOCALAPPDATA 'packet-tracer-mcp\bridge')).GetAccessRules($true,$true,[Security.Principal.SecurityIdentifier])
$private=@($uid.Value,"S-1-5-18","S-1-5-32-544","S-1-3-4")
if(-not @($rules|Where-Object {$_.IdentityReference.Value -notin $private}).Count){
    @{uid=$uid.Value;group="";retired=@();local=@()}|ConvertTo-Json -Compress
    exit 0
}
# The original operator machine also has a measured, local inherited cohort.
$group=Get-LocalGroup -Name CodexSandboxUsers
$members=@(Get-LocalGroupMember -Group $group)
if($uid.AccountDomainSid -ne $group.SID.AccountDomainSid -or $members.Count -ne 2){throw "unbound sandbox"}
foreach($member in $members){
    $local=Get-LocalUser -SID $member.SID
    if($local.Name -notmatch '^CodexSandbox[A-Za-z0-9_-]*$' -or $local.SID.AccountDomainSid -ne $group.SID.AccountDomainSid){throw "sandbox role"}
}
$trusted=@($uid.Value,$group.SID.Value,"S-1-5-18","S-1-5-32-544")
$absent=@()
foreach($rule in $rules){
    $sid=$rule.IdentityReference
    if ($sid.Value -in $trusted){ continue }
    if($sid.Value -notmatch '^S-1-5-21-(\d+-){3}\d+$' -or $sid.AccountDomainSid -eq $uid.AccountDomainSid){throw "unknown user"}
    try{
        $null=$sid.Translate([Security.Principal.NTAccount])
        throw "active external identity"
    }catch [Security.Principal.IdentityNotMappedException]{
        $absent+=$sid.Value
    }
}
if($absent.Count -ne 2){ throw "unknown inheritance" }
@{uid=$uid.Value;group=$group.SID.Value;retired=$absent;local=@($members|ForEach-Object {$_.SID.Value} | Sort-Object)}|ConvertTo-Json -Compress
