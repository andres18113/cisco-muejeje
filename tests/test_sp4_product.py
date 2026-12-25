"""Exercise opt-in lookup, web attribution and legacy compatibility through E6."""

import hashlib

import pytest
from service_entry_fixture import intent_payload
from test_apply_enterprise_services import _harness
from test_service_https_content import _compose

from packet_tracer_mcp.application.use_cases.apply_enterprise_services import (
    TransportSelection,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import SetHttpContent
from packet_tracer_mcp.domain.enterprise.models.service_runtime import ObservationFact


def named_intent():
    """Select native lookup and both web protocols on the same server."""
    payload = intent_payload(include_https=True, https_required=True)
    dns, http, https = payload["sites"][0]["services"]
    dns["nslookup"] = True
    http["verify_by_name"] = True
    https.update(verify_by_name=True, hostname=http["hostname"])
    return payload


@pytest.mark.parametrize(
    "https,digest",
    [
        (False, "0f75655abfb1800e0031f40655ea2b2d4890a329e49ff4552f3c55673529196e"),
        (True, "ed03fc38640963fbfa633b5457fa80f60a9a0d6fd2fcf0aeab377c108cf2278a"),
    ],
)
def test_legacy_plan_bytes(https, digest):
    """Compare every serialized byte against the pre-SP4 product compiler."""
    plan = _compose(intent_payload(include_https=https)).services
    assert hashlib.sha256(plan.model_dump_json().encode()).hexdigest() == digest
    assert not plan.operation_nonce_refs()


def test_one_fresh_page_per_host_per_invocation(tmp_path, monkeypatch):
    """Observe the actual page written and checked in two executions."""
    payload = named_intent()
    harness = _harness(tmp_path, payload)
    harness.transport = TransportSelection(channel="file")
    actions, checks = [], []
    mutate = harness.services.apply_actions
    verify = harness.services.verify

    def apply(batch):
        actions.extend(item for item in batch if isinstance(item, SetHttpContent))
        return mutate(batch)

    def observe(row):
        checks.append(row)
        return verify(row)

    monkeypatch.setattr(harness.services, "apply_actions", apply)
    monkeypatch.setattr(harness.services, "verify", observe)
    markers = set()
    for run in range(2):
        checks.clear()
        result = harness.run()
        assert result.status.value == "verified", (
            result.refusal_code,
            result.limitations,
        )
        assert len(actions) == run + 1
        page = actions[-1]
        assert "SAMPLE_WEB_PAGE" in page.content
        assert page.content_sha256 == hashlib.sha256(page.content.encode()).hexdigest()
        markers.add(page.content)
        assert len(markers) == run + 1
        assert {c.expected["marker"] for c in checks if "marker" in c.expected} == {
            page.content
        }
        assert len([c for c in checks if c.kind.value == "https_by_hostname"]) == 2
        assert not any(
            c.kind.value in {"dns_resolution", "dns_negative_control"} for c in checks
        )
        stored = harness.record_store.load(result.deployment_id, result.run_id)
        assert any(value in page.content for value in stored.nonces.values())


@pytest.mark.parametrize("fault", ["nslookup", "https_fetch", "client_dns_server"])
def test_no_dependent_request_after_failed_prerequisite(tmp_path, monkeypatch, fault):
    """One failed PC blocks only the dependent requests for that PC."""
    harness = _harness(tmp_path, named_intent())
    harness.transport = TransportSelection(channel="file")
    seen = []
    verify = harness.services.verify

    def observe(row):
        result = verify(row)
        if row.client_device_id:
            seen.append((row.client_device_id, row.kind.value))
            if row.kind.value == fault and row.client_device_id.endswith("/001"):
                result = result.model_copy(
                    update=dict(
                        status=ActionExecutionStatus.FAILED,
                        observation=ObservationFact.CONTRADICTED,
                    )
                )
        return result

    monkeypatch.setattr(harness.services, "verify", observe)
    result = harness.run()
    assert result.status.value != "verified"
    assert any(pc.endswith("/001") and kind == fault for pc, kind in seen)
    assert [
        pc.rsplit("/", 1)[1] for pc, kind in seen if kind == "https_by_hostname"
    ] == ["002"]
    if fault == "client_dns_server":
        assert not any(pc.endswith("/001") and kind == "nslookup" for pc, kind in seen)


@pytest.mark.parametrize("channel", ["http", "unmeasured", "file"])
@pytest.mark.parametrize("named_web", [False, True])
def test_selected_sp4_operations_require_the_measured_channel(
    tmp_path, channel, named_web
):
    """A recorded transport does not authenticate the runtime selection."""
    payload = named_intent() if named_web else intent_payload()
    payload["sites"][0]["services"][0]["nslookup"] = True
    harness = _harness(tmp_path, payload)
    result = harness.run(transport_selection=TransportSelection(channel=channel))
    if channel == "file":
        assert result.status.value == "verified"
        assert harness.mutating_calls
    else:
        assert result.refusal_code.value == "service_path_unsupported"
        assert not harness.mutating_calls
        stored = harness.record_store.load(result.deployment_id, result.run_id)
        assert stored.transport == channel


def test_legacy_ping_and_http_still_admit_http(tmp_path):
    """Legacy callers do not need the opt-in file capability."""
    harness = _harness(tmp_path)
    result = harness.run(transport_selection=TransportSelection(channel="http"))
    assert result.status.value == "verified"
    assert harness.mutating_calls
