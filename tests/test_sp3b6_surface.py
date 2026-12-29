"""No accidental public grants or unvalidated mail arguments."""

from dataclasses import asdict

import pytest
from test_service_tools_surface import _registered_tools
from test_sp3b6_authorization import _grant

from packet_tracer_mcp.adapters.mcp.mail_input import decode_mail_call
from packet_tracer_mcp.adapters.mcp.public_surface import PublicMcpSurface
from packet_tracer_mcp.domain.enterprise.models.capabilities import CapabilityStatus
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    packet_tracer_service_capabilities,
)


@pytest.mark.parametrize("surface", list(PublicMcpSurface))
def test_no_unqualified_registration(surface):
    """Both existing tool lists preserve the independent activation gate."""
    names = [tool.name for tool in _registered_tools(surface)]
    assert not {"pt_request_mail", "pt_mail_status"}.intersection(names)
    if surface is PublicMcpSurface.ENTERPRISE:
        assert names.count("pt_apply_enterprise_services") == 1


@pytest.mark.parametrize(
    "build,transport",
    [
        ("9.0.1.0858", "http"),
        ("9.0.1.0858", "file"),
        ("9.0.1.0858", ""),
        ("9.0.1.9999", "http"),
    ],
)
def test_default_catalog_grants_setup_only(build, transport):
    """Check operation-level records independently on the default catalog."""
    caps = packet_tracer_service_capabilities(
        build, mail_configuration_channel=transport
    )
    state = (
        CapabilityStatus.SUPPORTED
        if (build, transport) == ("9.0.1.0858", "http")
        else CapabilityStatus.UNKNOWN
    )
    for key in ["Server-PT:smtp", "Server-PT:pop3"]:
        assert (
            caps[key].application_support is caps[key].direct_readback_support is state
        )
        assert caps[key].behavioral_verification_support is CapabilityStatus.UNKNOWN
    for key in ("PC-PT:configure_email_client", "PC-PT:email_client_state"):
        assert caps[key].support is state
    for key in (
        "PC-PT:send_mail_message",
        "PC-PT:smtp_send",
        "Server-PT:smtp_delivered",
        "PC-PT:pop3_retrieve",
        "PC-PT:email_end_to_end",
    ):
        assert caps[key].support is CapabilityStatus.UNKNOWN
    assert not any("mail_status" in key or "request_mail" in key for key in caps)


@pytest.mark.parametrize("name", ["pt_request_mail", "pt_mail_status"])
def test_before_sdk_coercion_accept_only_exact_fields(name):
    """Argument validation must neither reflect malformed input nor ignore extras."""
    req = _grant().request
    args = asdict(req)
    expected = req
    if name == "pt_mail_status":
        args = {k: args[k] for k in ("deployment_id", "operation_id")}
        expected = (req.deployment_id, req.operation_id)
    assert decode_mail_call(name, args) == expected
    assert decode_mail_call("pt_other", args) is None
    for key in args:
        assert (
            decode_mail_call(name, {k: v for k, v in args.items() if k != key}) is None
        )
        for value in [
            None,
            1,
            True,
            ["private"],
            {"password": "private"},
            "",
            " ",
            "a" * 257,
            "x\ny",
        ]:
            assert decode_mail_call(name, args | {key: value}) is None
    for key in (
        "password",
        "owner",
        "token",
        "secret_ref",
        "authority",
        "transport",
        "sender",
        "_meta",
    ):
        assert decode_mail_call(name, args | {key: "private"}) is None
    for invalid in ("1234", "0" * 36, "AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA"):
        assert decode_mail_call(name, args | {"operation_id": invalid}) is None
