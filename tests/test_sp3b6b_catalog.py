"""Independent B6B qualifications cannot change the SP-3A setup snapshot."""

from dataclasses import FrozenInstanceError
from itertools import product

import pytest

import packet_tracer_mcp.infrastructure.catalog.mail_capabilities as mail
from packet_tracer_mcp.domain.enterprise.models.capabilities import CapabilityStatus
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    CapabilityProvenance,
    ClientOperationCapability,
)
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    capability_snapshot_hash,
    packet_tracer_service_capabilities,
)

_BUILD = "9.0.1.0858"
_KEYS = (
    ("PC-PT", "pt_request_mail_dispatch", "http"),
    ("Server-PT", "pt_request_mail_observe", "http"),
    ("MCP", "pt_mail_status", "stored"),
)


def _trial(index):
    model, operation, transport = _KEYS[index]
    return ClientOperationCapability(
        key=f"{model}:{operation}",
        model=model,
        operation=operation,
        support=CapabilityStatus.SUPPORTED,
        provenance=CapabilityProvenance.RECORDED_RUN,
        source="Synthetic qualification fixture",
        packet_tracer_version=_BUILD,
        build=_BUILD,
        executed_sha="a" * 40,
        transport=transport,
        run_id=f"2026-12-26T01-02-03Z-abcd123{index}",
    )


def test_unqualified_default_host():
    """No private SMTP trial, recorded setup or status implementation is a grant."""
    result = mail.mail_capabilities(_BUILD, "http")
    assert result == mail.MailCapabilities(False, False, False)
    with pytest.raises(FrozenInstanceError):
        result.status = True


@pytest.mark.parametrize("permitted", list(product([False, True], repeat=3)))
def test_independent_records_do_not_change_the_setup_catalog(monkeypatch, permitted):
    """Both execution rights are transport-bound. Stored lookup uses no PT channel."""

    def setup():
        return capability_snapshot_hash(
            packet_tracer_service_capabilities(
                _BUILD, mail_configuration_channel="http"
            )
        )

    original = setup()
    rows = tuple(_trial(i) for i, allowed in enumerate(permitted) if allowed)
    monkeypatch.setattr(mail, "_QUALIFICATIONS", rows)
    assert mail.mail_capabilities(_BUILD, "http") == mail.MailCapabilities(*permitted)
    for channel in ("file", "HTTP", "http ", "", None):
        assert mail.mail_capabilities(_BUILD, channel) == mail.MailCapabilities(
            False, False, permitted[2]
        )
    for build in ("", None, "9.0.1.9999", _BUILD + " "):
        assert mail.mail_capabilities(build, "http") == mail.MailCapabilities(
            False, False, False
        )
    assert setup() == original


@pytest.mark.parametrize("index", range(3))
def test_every_grant_requires_exact_provenance(index, monkeypatch):
    """Generated single-field mutations and duplicate records cannot authorize work."""
    valid = _trial(index)
    faults = {
        "key": ("other:operation",),
        "model": ("other",),
        "operation": ("legacy_send",),
        "support": (
            CapabilityStatus.UNKNOWN,
            CapabilityStatus.UNSUPPORTED,
            "supported",
        ),
        "provenance": (CapabilityProvenance.DOCUMENTARY_BASELINE, "recorded_run"),
        "source": ("", "  ", "x\ny", None),
        "packet_tracer_version": ("", "9.0.1.9999"),
        "build": ("", "9.0.1.9999"),
        "transport": ("", "file", "http" if index == 2 else "stored"),
        "executed_sha": ("", "not-a-sha", "A" * 40, None),
        "run_id": ("", "foreign", "2026-13-40T01-02-03Z-abcd1234", None),
        "native_policy_scope": ("unrelated",),
    }
    corrupt = [
        (valid.model_copy(update={field: value}),)
        for field, values in faults.items()
        for value in values
    ]
    corrupt.extend([(valid, valid), (valid.model_dump(),)])
    others = tuple(_trial(i) for i in range(3) if i != index)
    expected = mail.MailCapabilities(*(i != index for i in range(3)))
    for bad in corrupt:
        monkeypatch.setattr(mail, "_QUALIFICATIONS", others + bad)
        assert mail.mail_capabilities(_BUILD, "http") == expected
