"""Probe the local HTTP queue and durable send boundary without Packet Tracer."""

import json
import re
import secrets
import subprocess
import sys
from dataclasses import asdict, replace
from http.client import HTTPConnection
from pathlib import Path

import pytest

from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.adapters.cli.sp3b_dispatch import dispatch_once
from packet_tracer_mcp.domain.enterprise.models.capabilities import CapabilityStatus
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    SendMailMessage,
    ServiceActionType,
    ServicePhase,
    ServiceType,
    ServiceVerificationKind,
)
from packet_tracer_mcp.domain.enterprise.services.mail_census import MailCensus
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    packet_tracer_service_capabilities,
)
from packet_tracer_mcp.infrastructure.execution.enterprise_service_runtime import (
    PacketTracerEnterpriseServiceRuntime,
)
from packet_tracer_mcp.infrastructure.execution.live_bridge import (
    PacketTracerHttpTransport,
)
from packet_tracer_mcp.infrastructure.execution.secret_resolver import (
    EnvironmentSecretResolver,
    secret_environment_name,
)

BUILD = "9.0.1.0858"


def _dispatch(root, nonce, submit):
    action = SendMailMessage(
        id="sp3b-" + nonce,
        message_ref="msg/" + nonce,
        nonce=nonce,
        phase=ServicePhase.MESSAGE,
        site_id="hq",
        host_device_id="pc1",
        host_device_name="PC1",
        host_model="PC-PT",
        service_id="service/hq/lab-mail",
        service_type=ServiceType.SMTP,
        required_capability="service_smtp_application",
        secret_ref="mail.user1",
        sender_mail_id="user1@lab.example",
        recipient_mail_id="user2@lab.example",
        recipient_username="user2",
        smtp_server="192.0.2.5",
    )
    # The generated baseline is a test precondition, never a PT observation.
    pre = MailCensus(
        sequence=0,
        challenge=secrets.token_hex(16),
        binding="",
        server_name="Server",
        accounts=("user1", "user2"),
        recipient_username="user2",
        smtp_enabled=True,
        missing="",
        configured_sender="user1",
        configured_server=action.smtp_server,
        counts=(0, 0),
        matches=(0, 0),
    )
    return dispatch_once(
        root,
        action,
        submit,
        channel="http",
        build=BUILD,
        deployment_id="qualification/lifetime",
        baseline=replace(pre, binding=pre.operation_binding(action)),
    )


def _http(bridge, path, body=None, *, authorized=True):
    connection = HTTPConnection("127.0.0.1", bridge.port, timeout=5)
    try:
        headers = {"X-PT-Token": bridge.token} if authorized else {}
        connection.request("GET" if body is None else "POST", path, body, headers)
        response = connection.getresponse()
        return response.status, response.read().decode()
    finally:
        connection.close()


def test_timed_out_send_survives_in_queue_but_cannot_be_resubmitted(
    tmp_path, monkeypatch, caplog
):
    """Wait expiry leaves executable work. Neither late replies nor restart release a PC."""
    token = secrets.token_hex(32)
    monkeypatch.setenv("PT_MCP_BRIDGE_TOKEN", token)
    bridge = PacketTracerHttpTransport(port=0, token=token)
    synthetic = secrets.token_hex(16)
    resolver = EnvironmentSecretResolver(
        {secret_environment_name("mail.user1"): synthetic}
    )
    runtime = PacketTracerEnterpriseServiceRuntime(
        lambda: [],
        bridge.send_and_wait,
        dispatch_and_wait=lambda js, _: bridge.dispatch_and_wait(js, 0),
        secret_resolver=resolver,
    )
    nonce = secrets.token_hex(16)
    assert bridge.start(wait_for_connection=False)
    try:
        receipt = _dispatch(tmp_path, nonce, lambda a: runtime.apply_actions([a]))
        assert receipt.status == "UNKNOWN" and receipt.channel_accepted
        assert not receipt.correlated and receipt.returned is None
        assert _http(bridge, "/next", authorized=False)[0] == 401
        status, script = _http(bridge, "/next")
        assert status == 200
        if (
            script.count(".sendMail(") != 1
            or nonce not in script
            or synthetic not in script
        ):
            pytest.fail("Timed-out SMTP request was not observed exactly once")
        (rid,) = re.findall(r"&rid=([0-9a-f]{32})", script)
        assert _http(bridge, "/result?rid=" + rid, "late", authorized=False)[0] == 401
        # A subsequent read has its own result slot. The old response cannot fill it.
        fresh = secrets.token_hex(16)
        assert _http(bridge, "/queue?rid=" + fresh, "readOnly();")[0] == 200
        assert _http(bridge, "/next") == (200, "readOnly();")
        assert _http(bridge, "/result?rid=" + rid, "late")[0] == 410
        assert _http(bridge, "/result?rid=" + fresh, "sample")[0] == 200
        assert _http(bridge, "/result?rid=" + fresh + "&wait=0") == (200, "sample")
    finally:
        bridge.stop()

    files = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert len(files) == 2
    text = (
        caplog.text
        + json.dumps(asdict(receipt))
        + "".join(v.decode() for v in files.values())
    )
    if synthetic in text or token in text:
        pytest.fail("Synthetic credential leaked into persistent or diagnostic data")
    # A new interpreter sees only disk, with no bridge, engine or inherited runtime.
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            """
import runpy
import sys
from pathlib import Path

dispatch = runpy.run_path(sys.argv[1])["_dispatch"]

def forbidden(_):
    raise SystemExit(2)

for nonce in sys.argv[3:]:
    result = dispatch(Path(sys.argv[2]), nonce, forbidden)
    if (result.status, result.reason) != ("BLOCKED", "already_reserved"):
        raise SystemExit(3)
""",
            str(Path(__file__).resolve()),
            str(tmp_path),
            nonce,
            secrets.token_hex(16),
        ],
        timeout=30,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == files


@pytest.mark.parametrize("channel", ["http", "file", ""])
@pytest.mark.parametrize("build", [BUILD, "9.0.1.9999"])
def test_public_setup_provenance_never_authorizes_behavior(build, channel):
    """Neither a supported profile nor a private measurement grants a public send."""
    catalog = packet_tracer_service_capabilities(
        build, mail_configuration_channel=channel
    )
    for model, operation in (
        ("PC-PT", ServiceActionType.SEND_MAIL_MESSAGE),
        ("PC-PT", ServiceVerificationKind.SMTP_SEND),
        ("Server-PT", ServiceVerificationKind.SMTP_DELIVERED),
        ("PC-PT", ServiceVerificationKind.POP3_RETRIEVE),
        ("PC-PT", ServiceVerificationKind.EMAIL_END_TO_END),
    ):
        assert catalog[f"{model}:{operation.value}"].support is CapabilityStatus.UNKNOWN
    if build == BUILD and channel == "http":
        setup = sp3a_fixture(1, BUILD, "sp3b4-lifetime").service_plan
        assert {a.action_type for a in setup.actions} == {
            ServiceActionType.ENABLE_SMTP,
            ServiceActionType.ENABLE_POP3,
            ServiceActionType.ENSURE_EMAIL_ACCOUNT,
            ServiceActionType.CONFIGURE_EMAIL_CLIENT,
        }
        assert {v.kind for v in setup.verification_expectations} == {
            ServiceVerificationKind.DIRECT_SERVICE_STATE,
            ServiceVerificationKind.EMAIL_CLIENT_STATE,
        }
