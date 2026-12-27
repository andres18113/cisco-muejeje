"""Read only the SP-3B lab accounts with P06 and P07 IPC getters."""

from __future__ import annotations

import json
import re
import secrets
from collections.abc import Callable
from dataclasses import replace
from typing import TypeVar

from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    SendMailMessage,
    mail_message_text,
)
from packet_tracer_mcp.domain.enterprise.services.mail_census import (
    MAX_ACCOUNTS,
    MAX_MESSAGES,
    MailCensus,
    ServerMailCensus,
    valid_server_mail_scope,
)

# A single evaluation avoids combining accounts observed by separate requests.
# Only opaque challenge, fixed phase names and aggregate integers may escape.
_SERVER = """
var out={binding:c.binding,reason:"server",counts:[],matches:[]};
try{(function(){
var net=ipc.network(),d=net.getDevice(c.server);
if(!d||String(d.getName())!==c.server)return;
var smtp=d.getProcess("SmtpServer"),es=d.getProcess("EmailServer");
if(!es||!smtp||smtp.isEnabled()!==c.enabled||String(smtp.getServerDomainName())!==c.domain)return;
"""
_CLIENT = """out.reason="owner";
var pc=net.getDevice(c.pc),p=pc.getProcess("EmailClient"),tx=p.getSmtpClient();
if(String(tx.getOwnerDevice().getName())!==c.pc)return;
out.reason="profile";
var u=p.getEmailUser();
if(String(u.getUser())!==c.user||String(u.getName())!==c.user||
String(u.getMailId())!==c.user+"@"+c.domain||
String(u.getSmtpServer())!==c.ip||String(u.getPop3Server())!==c.ip)return;
out.reason="missing";
if(c.missing&&es.getEmailUser(c.missing)!==null)return;
"""
_BOXES = """for(var i=0;i<c.accounts.length;i++){
 out.reason="account";
 var name=c.accounts[i],a=es.getEmailUser(name);
 if(!a||String(a.getUser())!==name)return;
 out.reason="mailbox";
 var ms=a.getMailBox().getMails();
 if(!ms||typeof ms.length!=="number")return;
 var n=ms.length,exact=0;
 out.reason="size";
 if(n<0||n>c.limit||Math.floor(n)!==n)return;
 out.reason="message";
 for(var j=0;j<n;j++){
  var m=ms[j];
  if(!m||typeof m.from!=="string"||typeof m.rcpt!=="string"||
     typeof m.subject!=="string"||typeof m.content!=="string")return;
  if(m.from===c.sender&&m.rcpt===c.recipient&&m.subject===c.text&&m.content===c.text)exact++;
 }
 if(ms.length!==n)return;
 out.counts.push(n);out.matches.push(exact);
}
out.reason="";
})();}catch(ignored){}
reportResult(JSON.stringify(out));
"""
_SCAN = (_SERVER + _CLIENT + _BOXES).replace("\n", " ")
_SERVER_SCAN = (_SERVER + _BOXES).replace("\n", " ")

_REASONS = {
    "server",
    "owner",
    "profile",
    "missing",
    "account",
    "mailbox",
    "size",
    "message",
}


def _distinct(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate response key")
    return result


_Sample = TypeVar("_Sample", bound=MailCensus)


def _parse(sample: _Sample, raw: str | None) -> _Sample:
    if not isinstance(raw, str) or not raw or len(raw) > 2048:
        return replace(sample, reason="no_reading")
    try:
        data = json.loads(raw, object_pairs_hook=_distinct)
    except (ValueError, RecursionError):
        data = None
    if type(data) is not dict or data.keys() != {
        "binding",
        "reason",
        "counts",
        "matches",
    }:
        return replace(sample, reason="shape")
    if data["binding"] != sample.binding:
        return replace(sample, reason="correlation")
    reason = data["reason"]
    if type(reason) is str and reason in _REASONS:
        return replace(sample, reason=reason)
    if reason == "" and type(data["counts"]) is list and type(data["matches"]) is list:
        result = replace(
            sample, counts=tuple(data["counts"]), matches=tuple(data["matches"])
        )
        if result.complete:
            return result
    return replace(sample, reason="shape")


def read_mail_census(
    send_and_wait: Callable[[str, float], str | None],
    action: SendMailMessage,
    server_name: str,
    accounts: tuple[str, ...],
    *,
    sequence: int,
    smtp_enabled: bool = True,
    missing: str = "",
    configured_sender: str = "",
    configured_server: str = "",
    timeout: float = 5.0,
    challenge: str | None = None,
) -> MailCensus:
    """Issue one fresh read through the caller's fixed authenticated HTTP port.

    The controls may address a nonexistent account or another IP. Still require
    the original PC profile and exact server identities before sampling.
    """
    sender, _, domain = action.sender_mail_id.partition("@")
    target = action.recipient_username
    user = configured_sender or sender
    ip = configured_server or action.smtp_server
    key = secrets.token_hex(16) if challenge is None else challenge
    sample = MailCensus(
        sequence,
        key if type(key) is str and re.fullmatch("[0-9a-f]{32}", key) else "",
        "",
        server_name,
        tuple(accounts),
        target,
        smtp_enabled,
        missing,
        user,
        ip,
    )
    if not (
        sample.challenge
        and (challenge is None or sample.challenge != action.nonce)
        and type(sequence) is int
        and sequence >= 0
        and type(smtp_enabled) is bool
        and type(timeout) in (int, float)
        and 0 < timeout <= 10
        and all(
            (
                action.id,
                action.message_ref,
                action.nonce,
                action.host_device_name,
                server_name,
                ip,
                sender,
                target,
                domain,
            )
        )
        and "@" not in domain
        and action.recipient_mail_id == target + "@" + domain
        and 1 <= len(accounts) <= MAX_ACCOUNTS
        and all(type(x) is str and x for x in accounts)
        and len({a.casefold() for a in accounts}) == len(accounts)
        and user in accounts
        and (sender == user or sender == missing)
        and (target in accounts or target == missing)
        and (
            missing == ""
            or (
                missing in (sender, target)
                and missing.casefold() not in {a.casefold() for a in accounts}
            )
        )
    ):
        return replace(sample, reason="invalid_scope")
    sample = replace(sample, binding=sample.operation_binding(action))
    config = dict(
        binding=sample.binding,
        pc=action.host_device_name,
        server=server_name,
        accounts=accounts,
        user=user,
        domain=domain,
        ip=ip,
        enabled=smtp_enabled,
        missing=missing,
        sender=action.sender_mail_id,
        recipient=action.recipient_mail_id,
        text=mail_message_text(action.nonce),
        limit=MAX_MESSAGES,
    )
    return _issue(send_and_wait, sample, config, _SCAN, timeout)


def _issue(
    send_and_wait: Callable[[str, float], str | None],
    sample: _Sample,
    config: dict[str, object],
    script: str,
    timeout: float,
) -> _Sample:
    try:
        raw = send_and_wait("var c=" + json.dumps(config) + ";" + script, timeout)
    except Exception:
        return replace(sample, reason="transport")
    return _parse(sample, raw)


def read_server_mail_census(
    send_and_wait: Callable[[str, float], str | None],
    action: SendMailMessage,
    server_name: str,
    accounts: tuple[str, ...],
    *,
    sequence: int,
    scope_digest: str,
    timeout: float = 5.0,
) -> ServerMailCensus:
    """Read one complete owned cohort over the caller's authenticated HTTP port.

    The trusted caller binds the deployment, owner and message, and checks the
    PC separately. No IPC user enumeration, password or client access occurs.
    The documented getter returns the entire vector before the scan limit
    can be checked. Oversize mailboxes therefore yield no evidence.
    """
    if not (
        type(sequence) is int
        and sequence >= 0
        and type(timeout) in (int, float)
        and 0 < timeout <= 5
        and valid_server_mail_scope(action, server_name, accounts, scope_digest)
    ):
        return ServerMailCensus(
            0, "", "", "", (), "", True, "", "", "", reason="invalid_scope"
        )
    sender, _, domain = action.sender_mail_id.partition("@")
    sample = ServerMailCensus(
        sequence,
        secrets.token_hex(16),
        "",
        server_name,
        accounts,
        action.recipient_username,
        True,
        "",
        sender,
        action.smtp_server,
        scope_digest=scope_digest,
    )
    sample = replace(sample, binding=sample.operation_binding(action))
    config = dict(
        binding=sample.binding,
        server=server_name,
        accounts=accounts,
        domain=domain,
        enabled=True,
        sender=action.sender_mail_id,
        recipient=action.recipient_mail_id,
        text=mail_message_text(action.nonce),
        limit=MAX_MESSAGES,
    )
    return _issue(send_and_wait, sample, config, _SERVER_SCAN, timeout)
