"""Independent B6B qualifications cannot change the SP-3A setup snapshot."""

import hashlib
import json
from dataclasses import FrozenInstanceError
from itertools import product
from pathlib import Path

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
    ("PC-PT", "pt_request_mail_dispatch_only", "http"),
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


def test_unqualified_default_host(monkeypatch):
    """No private SMTP trial, recorded setup or status implementation is a grant."""
    monkeypatch.setattr(mail, "_QUALIFICATIONS", ())
    result = mail.mail_capabilities(_BUILD, "http")
    assert result == mail.MailCapabilities(False, False, False)
    with pytest.raises(FrozenInstanceError):
        result.status = True


@pytest.mark.parametrize("permitted", list(product([False, True], repeat=4)))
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


@pytest.mark.parametrize("index", range(4))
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
    others = tuple(_trial(i) for i in range(4) if i != index)
    expected = mail.MailCapabilities(*(i != index for i in range(4)))
    for bad in corrupt:
        monkeypatch.setattr(mail, "_QUALIFICATIONS", others + bad)
        assert mail.mail_capabilities(_BUILD, "http") == expected


def test_default_qualifications_match_native_record():
    """Pin the exact native receipt, clean shutdown and independent status read."""
    rows = mail._QUALIFICATIONS
    assert [(r.model, r.operation, r.transport) for r in rows] == list(_KEYS[:3])
    assert mail.mail_capabilities(_BUILD, "http") == mail.MailCapabilities(
        True, True, True
    )
    assert mail.mail_capabilities(_BUILD, "file") == mail.MailCapabilities(status=True)
    source = "docs/reference/server-pt/evidence/sp3b6c/sp3b6c-a1-01.json"
    evidence = json.loads((Path(__file__).resolve().parents[1] / source).read_bytes())
    request = evidence["request"]
    lookup = evidence["lookup"]
    setup = evidence["admission"]
    closing = evidence["closing"]
    for row in rows:
        assert row.source == source
        assert row.executed_sha == closing["source_sha"]
        assert row.build == setup["build"] == _BUILD
        assert row.run_id == request["configuration_run_id"] == setup["run_id"]
    assert setup["operation"] == request["operation_id"]
    assert setup["transport"] == "http"
    assert request["mode"] == "dispatch_and_observe"
    digest = request.pop("evidence_sha256")
    assert (
        digest
        == lookup["evidence_sha256"]
        == hashlib.sha256(
            json.dumps(request, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
    )
    for name in ("baseline", "dispatch", "server_copy", "delivery"):
        assert request[name]["status"] == "VERIFIED"
        assert (
            request[name]["provenance"]["record_sha256"]
            == evidence["setup"]["record_sha256"]
        )
    assert request["authentication"]["status"] == "UNKNOWN"
    assert request["client_receipt"]["status"] == "UNOBSERVABLE"
    for i, sample in enumerate(request["samples"]):
        assert sample["sequence"] == i
        assert sample["counts"] == sample["matches"] == [0, int(i > 0)]
    assert [s["elapsed_ms"] for s in request["samples"]] == [0, 9210, 14910]
    assert lookup["status"] == "VERIFIED"
    assert lookup["same_bytes"] and lookup["head_unchanged"] and lookup["revoked"]
    assert request["cleanup"] == dict(
        reader="VERIFIED", reservation_retained=True, transport_unresolved=False
    )
    assert (
        closing["controls_complete"]
        and closing["retired"]
        and evidence["lab"]["restored"]
    )
    assert closing["writer_release"] == closing["outcome"] == "VERIFIED"
