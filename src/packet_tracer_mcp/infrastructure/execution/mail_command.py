"""Last-mile checks for the reviewed, single-message SMTP runtime script."""

import json

from packet_tracer_mcp.domain.enterprise.models.service_plan import SendMailMessage


def guard_mail_command(
    script: str, action: SendMailMessage, *, issued_ms: int, lifetime_ms: int
) -> str:
    """Require the configured PC and a short wall-clock window inside PT.

    Only wrap trusted generated source. This is defense after handoff. It
    cannot retract a script or settle a call that has already begun.
    """
    if not (
        type(issued_ms) is int
        and type(lifetime_ms) is int
        and 0 < lifetime_ms <= 10_000
        and 0 < issued_ms < 2**53 - lifetime_ms
    ):
        raise ValueError("Invalid mail execution window")
    expected = json.dumps(
        dict(
            pc=action.host_device_name,
            mail=action.sender_mail_id,
            user=action.sender_mail_id.partition("@")[0],
            smtp=action.smtp_server,
            start=issued_ms,
            end=issued_ms + lifetime_ms,
        )
    )
    # Keep the existing script's receiver, error boundary and persistent claim.
    return "".join(
        (
            "if((function(c){try{",
            "var d=ipc.network().getDevice(c.pc),u=d.getProcess('EmailClient').getEmailUser();",
            "if(String(d.getName())!==c.pc||String(u.getUser())!==c.user||",
            "String(u.getMailId())!==c.mail||String(u.getSmtpServer())!==c.smtp)return false;",
            "var now=Date.now();return typeof now==='number'&&now>=c.start&&now<c.end;",
            "}catch(ignored){return false;}})(",
            expected,
            ")){",
            script,
            "}else{reportResult(JSON.stringify({results:[]}));}",
        )
    )
