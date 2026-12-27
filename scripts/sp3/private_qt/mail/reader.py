"""Read one synthetic mailbox via the already guarded HTTP lab supervisor.

The supervisor supplies the authorized fixture and fresh challenge. This module
opens no transport and issues no receive command. No message fields leave PT.
"""

import json
import re
from collections.abc import Callable, Sequence

from packet_tracer_mcp.adapters.cli.mail_execution import _plan
from packet_tracer_mcp.adapters.cli.mail_setup_authority import mail_clients
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.application.use_cases.mail_submission import mail_operation_keys
from packet_tracer_mcp.domain.enterprise.models.execution import OperationSemantics
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import AccountGrant
from packet_tracer_mcp.domain.enterprise.models.mail_client_receipt import (
    receipt_challenge,
    receipt_server_slot,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureEmailClient,
    SendMailMessage,
    ServiceActionType,
    ServicePhase,
    ServiceType,
    mail_message_text,
)
from packet_tracer_mcp.infrastructure.execution.mail_census import read_mail_census

CLIENT = """
var out={binding:c.binding,configured:false,count:null,matched:false};
try{(function(){
if(ipc.appWindow().getProcessId()!==c.pid)return;
var net=ipc.network(),sv=net.getDevice(c.server),es=sv.getProcess("EmailServer");
var smtp=sv.getProcess("SmtpServer"),pop=sv.getProcess("Pop3Server");
if(String(sv.getName())!==c.server||smtp.isEnabled()!==true||pop.isEnabled()!==true||String(smtp.getServerDomainName())!==c.domain)return;
var recipient=null;
for(var i=0;i<2;i++){
 var r=c.rows[i],pc=net.getDevice(r.pc),client=pc.getProcess("EmailClient"),u=client.getEmailUser();
 if(String(pc.getName())!==r.pc||String(client.getPop3Client().getOwnerDevice().getName())!==r.pc||
    String(client.getSmtpClient().getOwnerDevice().getName())!==r.pc||
    String(es.getEmailUser(r.user).getUser())!==r.user||String(u.getUser())!==r.user||
    String(u.getName())!==r.display||String(u.getMailId())!==r.mail||
    String(u.getPop3Server())!==r.ip||String(u.getSmtpServer())!==r.ip)return;
 if(i===1)recipient=u;
}
out.configured=true;
var ms=recipient.getMailBox().getMails();
if(!ms||typeof ms.length!=="number")return;
var n=ms.length;
if(n===1){
 var m=ms[0];
 if(!m||typeof m.from!=="string"||typeof m.rcpt!=="string"||
    typeof m.subject!=="string"||typeof m.content!=="string")return;
 out.matched=m.from===c.rows[0].mail&&m.rcpt===c.rows[1].mail&&m.subject===c.text&&m.content===c.text;
}
if(ms.length===n)out.count=n;
})();}catch(ignored){}
reportResult(JSON.stringify(out));
"""


def _unique(pairs: list[tuple[str, object]]) -> dict:
    """Never accept duplicate IPC fields."""
    out = dict(pairs)
    if len(pairs) != len(out):
        raise ValueError("duplicate fields")
    return out


def decode_copy(raw: object, binding: str) -> str:
    """Return a fixed state only for a freshly matched PC and complete result."""
    if (
        type(raw) is not str
        or len(raw) > 1024
        or type(binding) is not str
        or not re.fullmatch("[0-9a-f]{32}", binding)
    ):
        return "unknown"
    try:
        v = json.loads(raw, object_pairs_hook=_unique)
    except ValueError:
        return "unknown"
    if (
        type(v) is not dict
        or set(v) != {"binding", "configured", "count", "matched"}
        or v["binding"] != binding
        or v["configured"] is not True
        or type(v["count"]) is not int
        or not 0 <= v["count"] <= 64
        or type(v["matched"]) is not bool
        or (v["matched"] and v["count"] != 1)
    ):
        return "unknown"
    return "empty" if not v["count"] else "exact" if v["matched"] else "other"


# A caller may select a reviewed pair, never supply additional endpoints.
_PROFILES = {
    "A1": (
        "HQ-DEFAULT-SERVER-01",
        ("user01", "hq", "endpoint/hq/default/user_pc/001", "HQ-DEFAULT-PC-01"),
        ("user02", "hq", "endpoint/hq/default/user_pc/002", "HQ-DEFAULT-PC-02"),
    ),
    "A1-reply": (
        "HQ-DEFAULT-SERVER-01",
        ("user02", "hq", "endpoint/hq/default/user_pc/002", "HQ-DEFAULT-PC-02"),
        ("user01", "hq", "endpoint/hq/default/user_pc/001", "HQ-DEFAULT-PC-01"),
    ),
    "A2": (
        "HQ-HQ-A-LAB-SERVER-01",
        ("user04", "hq", "endpoint/hq/hq/a/lab/user_pc/004", "HQ-HQ-A-LAB-PC-04"),
        ("user01", "hq", "endpoint/hq/hq/a/lab/user_pc/001", "HQ-HQ-A-LAB-PC-01"),
    ),
    "A3": (
        "HQ-DEFAULT-SERVER-01",
        ("user07", "hq", "endpoint/hq/default/user_pc/001", "HQ-DEFAULT-PC-01"),
        ("user01", "br1", "endpoint/br1/default/user_pc/001", "BR1-DEFAULT-PC-01"),
    ),
}


def _identity(client: ConfigureEmailClient) -> tuple[str, str, str, str]:
    return (
        client.username,
        client.site_id,
        client.host_device_id,
        client.host_device_name,
    )


def client_script(
    pid: int,
    binding: str,
    server: str,
    domain: str,
    sender: ConfigureEmailClient,
    recipient: ConfigureEmailClient,
    action: SendMailMessage,
    *,
    profile: str = "A1",
) -> str:
    """Bind a read to the same deployment, account pair and approved message."""
    if not (
        type(profile) is str
        and _PROFILES.get(profile) == (server, _identity(sender), _identity(recipient))
        and type(pid) is int
        and pid > 0
        and type(binding) is str
        and re.fullmatch("[0-9a-f]{32}", binding)
        and action.action_type is ServiceActionType.SEND_MAIL_MESSAGE
        and action.operation is OperationSemantics.EXECUTE_ONCE
        and action.phase is ServicePhase.MESSAGE
        and action.service_type is ServiceType.SMTP
        and action.id == "sp3b-" + action.nonce
        and action.message_ref == "msg/" + action.nonce
        and action.service_id == sender.service_id == recipient.service_id
        and action.host_device_id == sender.host_device_id != recipient.host_device_id
        and action.host_model == sender.host_model == recipient.host_model == "PC-PT"
        and action.secret_ref == sender.secret_ref != recipient.secret_ref
        and action.site_id == sender.site_id
        and action.required_capability == sender.required_capability
        and sender.host_device_name == action.host_device_name
        and action.sender_mail_id == sender.mail_id == sender.username + "@" + domain
        and action.recipient_mail_id
        == recipient.mail_id
        == recipient.username + "@" + domain
        and recipient.username == action.recipient_username
        and action.smtp_server
        == sender.smtp_server
        == sender.pop3_server
        == recipient.smtp_server
        == recipient.pop3_server
        and re.fullmatch("[0-9a-f]{32}", action.nonce)
    ):
        raise ValueError("Inconsistent private mail observation")
    cfg = dict(
        pid=pid,
        binding=binding,
        server=server,
        domain=domain,
        text=mail_message_text(action.nonce),
        rows=[
            dict(
                pc=a.host_device_name,
                mail=a.mail_id,
                user=a.username,
                display=a.display_name,
                ip=a.smtp_server,
            )
            for a in (sender, recipient)
        ],
    )
    return "var c=" + json.dumps(cfg) + ";" + CLIENT.replace("\n", " ")


def read_a1(
    grant: AccountGrant,
    slot: int,
    seed: str,
    *,
    pid: int,
    send_and_wait: Callable[[str, float], str | None],
) -> tuple[str, str]:
    """Read the requested source with a challenge derived from the actual A1 grant."""
    if not (
        type(grant) is AccountGrant
        and grant.valid()
        and grant.request.mode == "dispatch_and_observe"
        and type(pid) is int
        and pid > 0
    ):
        raise ValueError("Invalid A1 observation")
    key = receipt_challenge(seed, mail_operation_keys(grant)[2], slot)
    if key == grant.message_ref[4:]:
        raise ValueError("Ambiguous A1 challenge")
    scope = grant.request.deployment_id.removeprefix("qualification/")
    fixture = sp3a_fixture(1, "9.0.1.0858", scope, private_a1=True)
    action, boxes = _plan(fixture, grant)
    if receipt_server_slot(slot):
        row = read_mail_census(
            send_and_wait,
            action,
            boxes.server_name,
            boxes.accounts,
            sequence=slot,
            challenge=key,
        )
        if not (
            row.complete
            and row.challenge == key
            and row.sequence == slot
            and row.accounts == boxes.accounts
            and row.binding == row.operation_binding(action)
        ):
            raise ValueError("Unconfirmed A1 server observation")
        return (
            row.challenge,
            "exact" if row.exact else "empty" if row.empty else "other",
        )
    sender, recipient = mail_clients(fixture, grant.request)
    profile = "A1" if sender.username == "user01" else "A1-reply"
    script = client_script(
        pid,
        key,
        fixture.mail_host,
        fixture.domain,
        sender,
        recipient,
        action,
        profile=profile,
    )
    return key, decode_copy(send_and_wait(script, 5.0), key)


def exact_sequence(samples: Sequence[tuple[str, str]]) -> bool:
    """Check four empty baselines followed by two exact copies with distinct challenges."""
    return (
        len(samples) == 6
        and all(
            type(key) is str and re.fullmatch("[0-9a-f]{32}", key) for key, _ in samples
        )
        and len({key for key, _ in samples}) == 6
        and [state for _, state in samples] == ["empty"] * 4 + ["exact"] * 2
    )
