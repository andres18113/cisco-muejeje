"""Measure the three SP-4 command windows and two HTTPS listener states."""

from dataclasses import asdict
from typing import Any

from ....domain.enterprise.models.configuration_runtime import ActionExecutionStatus
from ....domain.enterprise.models.execution import PostconditionFact
from ....domain.enterprise.models.service_plan import (
    AddDnsRecord,
    EnableDnsService,
    ServiceEvidenceKind,
    ServicePhase,
    ServiceType,
    ServiceVerificationExpectation,
    ServiceVerificationKind,
)
from ....domain.enterprise.models.service_qualification import (
    DIAGNOSTIC_ACCESS_VLAN,
    Q1_PC1,
    Q1_PC2,
    Q1_SERVER,
    Q1_SERVER_IPV4,
    Q1_SWITCH,
    MeasurementConclusion,
    ReleaseRecord,
)
from ....domain.enterprise.services.service_qualification_evidence import (
    DIAGNOSTIC_SCOPE,
    Assessment,
    assess_access_forwarding,
    marker_page_established,
)
from ...use_cases import service_access_readiness_gate as readiness_gate
from ..execution import Execution
from ..fixtures import (
    await_readiness,
    configure_web_fixture,
    diagnostic_start,
    fixture_endpoints,
)


def _path(ex: Execution, facts: dict[str, Any]) -> str:
    endpoints = fixture_endpoints(ex)
    readiness = await_readiness(
        ex,
        endpoints,
        lambda timeout: ex.probes.read_port_readiness(endpoints, timeout),
        purpose="sp4:links",
    )
    facts["links"] = readiness.facts()
    if not readiness.ready:
        return "links_not_ready"
    interfaces = tuple(port for device, port in endpoints if device == Q1_SWITCH)
    runtime = ex.run.boundaries.configuration_runtime(ex.bound)
    with ex.ledger.effect_of("sp4:forwarding"):
        available = min(
            ex.bound.remaining_seconds(), readiness_gate.READINESS_TOTAL_BUDGET_SECONDS
        )
        window = readiness_gate.READINESS_GROUP_DEADLINE_SECONDS
        interval = readiness_gate.READINESS_GROUP_INTERVAL_SECONDS
        observation = runtime.observe_access_forwarding(
            Q1_SWITCH,
            DIAGNOSTIC_ACCESS_VLAN,
            interfaces,
            max_samples=readiness_gate.READINESS_GROUP_MAX_SAMPLES,
            deadline_seconds=window,
            interval_seconds=interval,
            remaining_seconds=available,
            sample_calls=readiness_gate.READINESS_SAMPLE_CALLS,
            episode_calls=readiness_gate.READINESS_EPISODE_CALLS,
            extension_seconds=max(0.0, available - window - interval),
        )
    forwarding = assess_access_forwarding(observation, label="forwarding")
    facts.update(forwarding.facts)
    if forwarding.conclusion is not MeasurementConclusion.SUPPORTED_IN_SAMPLE:
        return "access_not_forwarding"
    resolvers = ex.probes.read_client_resolvers((Q1_PC1, Q1_PC2))
    facts["resolvers"] = asdict(resolvers)
    if not resolvers.observed or resolvers.payload["clients"] != {
        pc: {"found": True, "value": Q1_SERVER_IPV4, "error": ""}
        for pc in (Q1_PC1, Q1_PC2)
    }:
        return "resolver_mismatch"
    return ""


def _enable_dns(ex: Execution, facts: dict[str, Any], *, restore: bool) -> bool:
    common = dict(
        service_id="sp4-dns",
        service_type=ServiceType.DNS,
        host_device_id=Q1_SERVER,
        host_device_name=Q1_SERVER,
        host_model="Server-PT",
        site_id="sp4",
        required_capability="qualification:SP4-P",
    )
    label = "restore" if restore else "enable"
    actions = [EnableDnsService(id=label, phase=ServicePhase.ENABLE, **common)]
    if not restore:
        actions.append(
            AddDnsRecord(
                id="record",
                phase=ServicePhase.CONTENT,
                **common,
                hostname="web.sp4.test",
                address=Q1_SERVER_IPV4,
            )
        )
    with ex.ledger.effect_of("sp4:" + label):
        rows = ex.run.boundaries.service_runtime(ex.bound).apply_actions(actions)
    facts[label] = [row.model_dump(mode="json") for row in rows]
    return [row.action_id for row in rows] == [action.id for action in actions] and all(
        row.applied and row.postcondition is PostconditionFact.SATISFIED for row in rows
    )


def _lookups(ex: Execution, facts: dict[str, Any]) -> str:
    capture = ex.run.boundaries.sp4_lookup
    if capture is None or not _enable_dns(ex, facts, restore=False):
        return "dns_setup_unconfirmed"
    samples = facts["lookups"] = {}
    for name in ("GOOD", "MISSING", "STOPPED"):
        if name == "STOPPED":
            with ex.ledger.effect_of("sp4:disable_dns"):
                off = ex.probes.disable_dns(Q1_SERVER)
            facts["disabled"] = asdict(off)
            if (
                not off.observed
                or off.payload.get("before") is not True
                or off.payload.get("after") is not False
            ):
                return "dns_stop_unconfirmed"
        samples[name] = capture(name, ex.bound)
        if samples[name]["reason"]:
            return name + ":" + samples[name]["reason"]
        if not ex.run.transition("sp4:captured:" + name):
            return "capture_not_saved"
    facts["dns_restored"] = _enable_dns(ex, facts, restore=True)
    return "" if facts["dns_restored"] else "dns_restore_unconfirmed"


def _web(ex: Execution, facts: dict[str, Any]) -> str:
    marker = ex.probes.page_marker_texts()["http_marker"]
    with ex.ledger.effect_of("sp4:marker"):
        page = ex.probes.prepare_marker_page(Q1_SERVER, marker)
    facts["page"] = asdict(page)
    if not marker_page_established(page):
        return "page_not_established"
    facts["web"] = []
    for http, pc in ((True, Q1_PC1), (False, Q1_PC2)):
        if not http:
            with ex.ledger.effect_of("sp4:disable_http"):
                off = ex.probes.disable_http(Q1_SERVER)
            facts["http_off"] = asdict(off)
            if not off.observed or off.payload["error"]:
                return "http_stop_unconfirmed"
        reading = ex.probes.read_listener_readiness(Q1_SERVER, fixture_endpoints(ex))
        row = {"listeners": asdict(reading)}
        facts["web"].append(row)
        flags = reading.payload.get("listeners", {})
        if (
            not reading.observed
            or flags.get("http_enabled") is not http
            or flags.get("https_enabled") is not True
        ):
            return "listener_state_unconfirmed"
        row["http_enabled"] = http
        expectation = ServiceVerificationExpectation(
            id="sp4-" + pc,
            service_id="sp4-https",
            action_id="sp4-marker",
            kind=ServiceVerificationKind.HTTPS_FETCH,
            evidence_kind=ServiceEvidenceKind.BEHAVIORAL,
            host_device_id=Q1_SERVER,
            host_device_name=Q1_SERVER,
            host_model="Server-PT",
            client_device_id=pc,
            client_device_name=pc,
            client_model="PC-PT",
            expected={"scheme": "https", "address": Q1_SERVER_IPV4, "marker": marker},
        )
        with ex.ledger.effect_of("sp4:fetch"):
            result = ex.run.boundaries.service_runtime(ex.bound).verify(expectation)
        row["result"] = result.model_dump(mode="json")
        release = str(result.observed.get("released", "unknown"))
        ex.record.releases.append(
            ReleaseRecord(resource=pc, kind="client", outcome=release, detail="")
        )
        if release != "released":
            ex.record.engine_residue.append("client:" + pc + ":" + release)
            return "client_release_unconfirmed"
        if (
            result.status is not ActionExecutionStatus.VERIFIED
            or not result.fresh_evidence
        ):
            return "https_not_verified"
    return ""


def run_sp4_probe(execution: Execution) -> None:
    """Stop at the first unconfirmed boundary and preserve the full reading."""
    ids = ("M-SP4-P",)
    if not diagnostic_start(execution) or not configure_web_fixture(execution):
        return
    if not execution.begin(ids, "SP4_PROBE"):
        return
    with execution.procedure(ids):
        facts = execution.measurement(ids[0]).facts
        reason = (
            _path(execution, facts)
            or _lookups(execution, facts)
            or _web(execution, facts)
        )
        execution.conclude(
            ids[0],
            Assessment(
                MeasurementConclusion.INCONCLUSIVE,
                facts=facts,
                causes=[reason] if reason else [],
                limitations=[DIAGNOSTIC_SCOPE],
            ),
        )
        if reason:
            execution.stop("sp4:" + reason)
    execution.finish("SP4_PROBE")
