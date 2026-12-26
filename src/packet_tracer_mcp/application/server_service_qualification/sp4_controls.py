"""Isolated SP-4 listener and negative controls on the owned fixture."""

from dataclasses import asdict
from typing import Any

from ...domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    ConfigurationApplicationStatus,
)
from ...domain.enterprise.models.service_plan import (
    ServiceVerificationExpectation,
)
from ...domain.enterprise.models.service_plan import (
    ServiceVerificationKind as Kind,
)
from ...domain.enterprise.models.service_qualification import ReleaseRecord
from ...domain.enterprise.models.service_runtime import (
    ObservationFact,
    RuntimeServiceVerification,
    ServiceApplicationResult,
)
from ...domain.enterprise.services.service_qualification_evidence import (
    listener_toggle_established,
)
from .contracts import Sp4Fixture
from .execution import Execution


def prepare_listeners(
    execution: Execution, fixture: Sp4Fixture, facts: dict[str, Any]
) -> str:
    """Disable only the unwanted listener before the public tool enables its own."""
    facts["listener_preparation"] = {}
    for mode, host in fixture.web_hosts.items():
        if mode == "both":
            continue
        with execution.ledger.effect_of("sp4:prepare:" + mode):
            result = (
                execution.probes.disable_http(host)
                if mode == "https"
                else execution.probes.disable_https(host)
            )
        facts["listener_preparation"][host] = asdict(result)
        disabled = "http_enabled" if mode == "https" else "https_enabled"
        if (
            not result.observed
            or result.payload.get("error") != ""
            or result.payload.get(disabled) is not False
        ):
            return "listener_preparation_unconfirmed"
    return ""


def _check_listener(execution, host, mode, records):
    with execution.ledger.purpose_of("sp4:read_listeners"):
        reading = execution.probes.read_listener_readiness(host, ())
    records[host] = asdict(reading)
    flags = reading.payload.get("listeners", {})
    return (
        reading.observed
        and flags.get("http_enabled") is (mode in {"http", "both"})
        and flags.get("https_enabled") is (mode in {"https", "both"})
    )


def verify_listeners(
    execution: Execution, fixture: Sp4Fixture, facts: dict[str, Any]
) -> str:
    """Require an independent post-tool read of both flags for every web host."""
    facts["listeners"] = {}
    for mode, host in fixture.web_hosts.items():
        if not _check_listener(execution, host, mode, facts["listeners"]):
            return "listener_state_unconfirmed"
    return ""


def _inputs(fixture, product, pc):
    """Bind a negative to this PC's two positive requests and missing-name query."""
    selected = {}
    for item in fixture.contract.service_plan.verification_expectations:
        if item.client_device_name != pc:
            continue
        if item.kind is Kind.NSLOOKUP and item.expected.get("must_resolve") is False:
            if item.host_device_name != fixture.dns_host:
                return None
        elif not (
            item.kind in {Kind.HTTPS_FETCH, Kind.HTTPS_BY_HOSTNAME}
            and item.host_device_name == fixture.web_hosts["https"]
        ):
            continue
        rows = [r for r in product.verification_results if r.expectation_id == item.id]
        if len(rows) != 1 or item.kind in selected:
            return None
        row = rows[0]
        if (
            row.service_id != item.service_id
            or row.status is not ActionExecutionStatus.VERIFIED
            or row.observation is not ObservationFact.OBSERVED
            or not row.fresh_evidence
        ):
            return None
        seen = row.observed
        if item.kind is Kind.NSLOOKUP:
            if (
                seen.get("client") != pc
                or seen.get("lookup_result") != "name_not_found"
                or seen.get("hostname") != item.expected.get("hostname")
            ):
                return None
        else:
            target = item.expected.get("hostname") or item.expected.get("address")
            if (
                seen.get("owner_device") != pc
                or seen.get("client_mode") != "https"
                or seen.get("request_started") is not True
                or seen.get("selected_url") != f"https://{target}/"
                or seen.get("released") != "released"
            ):
                return None
        selected[item.kind] = (item, seen)
    if len(selected) != 3:
        return None
    by_ip, ip_result = selected[Kind.HTTPS_FETCH]
    by_name, name_result = selected[Kind.HTTPS_BY_HOSTNAME]
    marker = ip_result.get("marker")
    if (
        not isinstance(marker, str)
        or not marker.strip()
        or marker != name_result.get("marker")
    ):
        return None
    missing, _ = selected[Kind.NSLOOKUP]
    wrong_name = missing.expected["hostname"]
    if wrong_name == by_name.expected["hostname"]:
        return None
    return by_name, by_ip, wrong_name, marker


def _negative(
    row: RuntimeServiceVerification,
    request: ServiceVerificationExpectation,
    target: str,
) -> str:
    """Distinguish measured marker absence from a skipped or unreadable request."""
    seen = row.observed
    if (
        row.expectation_id != request.id
        or seen.get("owner_device") != request.client_device_name
        or seen.get("client_mode") != "https"
        or seen.get("request_started") is not True
        or seen.get("selected_url") != f"https://{target}/"
    ):
        return "control_request_unconfirmed"
    if (
        any(step.marker_present for step in row.trace)
        or row.status is ActionExecutionStatus.VERIFIED
    ):
        return "control_received_marker"
    if (
        len(row.trace) < 2
        or row.trace[0].label != "start"
        or row.trace[0].outcome != "request_started"
        or any(
            not step.performed
            or step.dispatch != "accepted"
            or step.result != "correlated"
            for step in row.trace
        )
        or any(
            step.label != "inspect" or step.outcome != "content_read"
            for step in row.trace[1:]
        )
    ):
        return "control_window_unobserved"
    if (
        row.observation is ObservationFact.CONTRADICTED
        and row.trace[-1].content_changed
    ) or (
        row.observation is ObservationFact.INCONCLUSIVE
        and row.cause == "no_response_within_deadline"
    ):
        return ""
    return "control_window_inconclusive"


def _fetch(execution, facts, template, target, marker, case):
    field = "hostname" if case == "HTTPS-06" else "address"
    pc = template.client_device_name
    request = template.model_copy(
        update={
            "id": case + "-" + template.id,
            "expected": {
                "scheme": "https",
                "verify_by_name": True,
                field: target,
                "marker": marker,
            },
        }
    )
    entry = dict(
        case=case, pc=pc, target=target, marker=marker, positive_id=template.id
    )
    facts["controls"].append(entry)
    with execution.ledger.effect_of("sp4:" + case):
        row = execution.run.boundaries.service_runtime(execution.bound).verify(request)
    entry["result"] = row.model_dump(mode="json")
    release = str(row.observed.get("released", "unknown"))
    execution.record.releases.append(
        ReleaseRecord(resource=pc, kind="client", outcome=release, detail="")
    )
    if release != "released":
        execution.record.engine_residue.append("client:" + pc + ":" + release)
        return "control_release_unconfirmed"
    reason = _negative(row, request, target)
    entry["conclusion"] = reason or "marker_not_observed_in_window"
    return reason


def run_controls(
    execution: Execution,
    fixture: Sp4Fixture,
    product: ServiceApplicationResult,
    facts: dict[str, Any],
) -> str:
    """Run the wrong-name request on every selected PC, then disable HTTPS last on E1."""
    facts["controls"] = []
    if product.status is not ConfigurationApplicationStatus.VERIFIED:
        return "control_product_unverified"
    inputs = [_inputs(fixture, product, pc) for pc in fixture.clients]
    if not inputs or any(item is None for item in inputs):
        return "control_prerequisite_unconfirmed"
    for by_name, _, wrong_name, marker in inputs:
        reason = _fetch(execution, facts, by_name, wrong_name, marker, "HTTPS-06")
        if reason:
            return reason
    if "both" not in fixture.web_hosts:
        return ""
    _, by_ip, _, marker = inputs[0]
    host = fixture.web_hosts["https"]
    with execution.ledger.effect_of("sp4:disable_https"):
        off = execution.probes.disable_https(host)
    facts["https_disable"] = asdict(off)
    facts["disabled_listeners"] = {}
    if not listener_toggle_established(
        off, http=False, https=False
    ) or not _check_listener(execution, host, "off", facts["disabled_listeners"]):
        return "https_stop_unconfirmed"
    return _fetch(
        execution, facts, by_ip, by_ip.expected["address"], marker, "HTTPS-07"
    )
