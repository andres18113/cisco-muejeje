"""The typed agent has no mail or secret transport, even after a valid hello."""

import pytest
from test_agent_protocol import BUILD, CREATE, Peer, make_session

from packet_tracer_mcp.infrastructure.agent import (
    AgentError,
    AgentRequest,
    MailboxAgent,
    mailbox,
)
from packet_tracer_mcp.infrastructure.execution.secret_resolver import secret_forms


def test_agent_refuses_mail_and_embedded_credentials(tmp_path, caplog, monkeypatch):
    """Reject mail and nested secret fields before staging even transient files."""
    folder = make_session(tmp_path)
    engine = Peer(folder)
    engine.thread.start()
    client = MailboxAgent(BUILD, tmp_path)
    try:
        identity = client.identity()
    finally:
        engine.stop.set()
        engine.thread.join()
    assert identity.capabilities == {"topology.observe", "device.create"}
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    canary = 'offline-"\\?& #+@%/'
    credential = {"secret_ref": "mail.user1", "password": canary}
    attempts = [
        AgentRequest(name, credential)
        for name in (
            "EnsureEmailAccount",
            "ConfigureEmailClient",
            "SendMailMessage",
            "mail.send",
            "mail.configure",
            "secret.resolve",
        )
    ]
    for name in identity.capabilities:
        base = CREATE.args if name == CREATE.name else {}
        attempts.extend(
            [
                AgentRequest(name, {**base, **credential}),
                AgentRequest(name, {**base, "secrets": [credential]}),
                AgentRequest(name, {**base, "name": credential}),
                AgentRequest(name, {**base, "source": canary}),
            ]
        )

    def forbidden_write(*args, **kwargs):
        pytest.fail("Secret payload reached the mailbox writer")

    monkeypatch.setattr(mailbox, "persist", forbidden_write)
    for request in attempts:
        with pytest.raises(AgentError, match="INVALID_REQUEST") as caught:
            client.dispatch(request)
        assert all(form not in str(caught.value) for form in secret_forms(canary))
    after = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    assert before == after
    for form in secret_forms(canary):
        assert form not in caplog.text
        assert all(form.encode() not in content for content in after.values())
