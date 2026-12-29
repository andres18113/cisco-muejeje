"""Exercise the registered service path with one explicit offline cohort grant."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import replace
from types import SimpleNamespace

import pytest
from campus_product_simulation import CampusPlans
from cold_http_acceptance_harness import FakeClock
from mcp.server.fastmcp import FastMCP
from service_entry_fixture import IsolationPreflight
from test_sp2_mixed_product_stage import _HybridView, _SwitchingTransport

from packet_tracer_mcp.adapters import service_session
from packet_tracer_mcp.adapters.cli.sp2_mixed_qualification import (
    sp2_mixed_product_contract,
)
from packet_tracer_mcp.adapters.mcp import service_tools
from packet_tracer_mcp.adapters.service_session import SessionControls
from packet_tracer_mcp.application.use_cases import apply_enterprise_services as entry
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigurationActionType,
    ConfigureDhcpRelay,
    ConfigureRoutedInterface,
    SetEndpointDhcp,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionApplicationResult,
    ActionExecutionStatus,
    ConfigurationApplicationResult,
    ConfigurationApplicationStatus,
    ConfigurationFailureCode,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import (
    EnvironmentFingerprint,
    build_deployment_manifest,
)
from packet_tracer_mcp.domain.enterprise.models.execution import (
    DirtyState,
    DispatchFact,
    PostconditionFact,
    ResultFact,
    TransitionFact,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import (
    ServiceEntryRefusal,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureServerDhcpPool,
    ServiceVerificationKind,
)
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    SP2_ACQUISITION_WAIT_SECONDS,
    SP2_SETTLING_SAMPLES,
    SP2_START_SAMPLES,
)
from packet_tracer_mcp.domain.enterprise.models.service_run_record import (
    SourceTreeIdentity,
)
from packet_tracer_mcp.domain.enterprise.services.dhcp_cohort_grant import (
    ServerPtDhcpCohortGrant,
)
from packet_tracer_mcp.domain.enterprise.services.dhcp_cohort_policy import (
    derive_dhcp_cohort_scope,
)
from packet_tracer_mcp.infrastructure.catalog.dhcp_cohort_grants import (
    server_pt_dhcp_cohort_grants,
)
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    capability_snapshot_hash,
    packet_tracer_service_capabilities,
)
from packet_tracer_mcp.infrastructure.execution import enterprise_service_runtime
from packet_tracer_mcp.infrastructure.execution.enterprise_configuration_runtime import (
    PacketTracerEnterpriseConfigurationRuntime,
)
from packet_tracer_mcp.infrastructure.execution.runtime_inventory import (
    normalize_runtime_inventory,
)
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    ServiceRunRecordStore,
)
from tests.service_qualification_engine import (
    SIM_SHA,
    SIM_TREE,
    NodeEngine,
    require_node,
)
from tests.test_sp2_remote_relay_stage import _RelayCampus

BUILD = "9.0.1.0858"


@pytest.fixture(scope="module")
def cohort():
    """Supply the mixed reference for the registered product controls."""
    return _cohort(capacity=False)


def _cohort(*, capacity):
    """Derive a synthetic reference from the maintained compiled fixture."""
    contract = sp2_mixed_product_contract(
        BUILD, "offline-public-cohort", capacity=capacity
    )
    pools = {
        action.service_id: action
        for action in contract.service_plan.actions
        if isinstance(action, ConfigureServerDhcpPool)
    }
    leases = [
        item
        for item in contract.service_plan.verification_expectations
        if item.kind is ServiceVerificationKind.DHCP_LEASE
    ]
    server_id = next(iter(pools.values())).host_device_id
    grant = ServerPtDhcpCohortGrant(
        "offline-cohort-example",
        derive_dhcp_cohort_scope(
            contract.configuration_plan, contract.service_plan, server_id
        ),
        BUILD,
        SIM_SHA,
        "offline-cohort-reference",
        "a" * 64,
    )
    clients = {
        item.client_device_name: pools[item.service_id].effective_pool_name
        for item in leases
    }
    return contract, clients, grant


def _invoke_handler(server, arguments):
    response = asyncio.run(server.call_tool("pt_apply_enterprise_services", arguments))
    return response[0][0].text


def _run(
    tmp_path,
    monkeypatch,
    cohort,
    grants,
    *,
    channel="file",
    with_reader=True,
    protected=False,
    wrong_interface=False,
    acquisition_throws=False,
    relay_baseline="absent",
    asks_forever=False,
    engine_config=None,
    manifest=None,
    invoke=_invoke_handler,
):
    require_node()
    contract, clients, _grant = cohort
    inventory = [item.model_dump(mode="json") for item in contract.inventory]
    names = {item.id: item.name for item in contract.topology.devices}
    fingerprint = EnvironmentFingerprint(
        backend_version=BUILD,
        bridge_transport=channel,
        runtime_mode="logical-workspace",
    )
    manifest = manifest or build_deployment_manifest(
        contract.topology,
        normalize_runtime_inventory(inventory),
        fingerprint=fingerprint,
    )
    plans = CampusPlans(
        payload=json.loads(contract.intent_json),
        intent_json=contract.intent_json,
        manifest=manifest,
        inventory=list(contract.inventory),
        configuration_plan=contract.configuration_plan,
        service_plan=contract.service_plan,
        deployed_names=names,
        device_count=len(names),
        link_count=len(contract.topology.links),
    )
    clock = FakeClock()
    campus = _RelayCampus(
        tmp_path / "campus",
        plans,
        clock,
        dns_server=_grant.scope.server_address,
        records={},
    )
    relays = [
        item
        for item in contract.configuration_plan.actions
        if isinstance(item, ConfigureDhcpRelay)
    ]
    gateways = {
        (item.device_name, item.interface): (item.ipv4, item.netmask)
        for item in contract.configuration_plan.actions
        if isinstance(item, ConfigureRoutedInterface)
    }
    _set_relay_baseline(campus, relays, gateways, relay_baseline)
    store = ServiceRunRecordStore(tmp_path / "product")
    transcript = []
    pick_calls = []

    def lookup(identifier):
        return manifest if identifier == manifest.deployment_id else None

    class ManifestStore:
        latest_by_deployment_id = staticmethod(lookup)

    def pick_channel():
        pick_calls.append(channel)
        return channel

    monkeypatch.setattr(
        service_tools, "ImportIsolationPreflight", lambda _root: IsolationPreflight()
    )
    real_session = service_tools.compose_service_session
    options = dict(
        terminals=True,
        dhcp_default_pool="native",
        default_pool_realigns_on_address=True,
        dhcp_native_start_behavior="coupled_candidate",
        dhcp_native_max_behavior="resize_candidate",
        dhcp_mode_acquires=True,
        dhcp_retry_on_server_enable=not protected,
        # Native clients leave the asking state for link-local (sealed E18).
        dhcp_failure_address="" if asks_forever else "169.254.31.42",
        dhcp_mode_acquire_after_evals=2,
        dhcp_acquire_throws=acquisition_throws,
        dhcp_client_pools=clients,
        dns_server_stub=True,
        dhcp_table_end="native",
    )
    engine = NodeEngine(tmp_path, **options | (engine_config or {}))
    try:
        for target in contract.inventory:
            engine.seed_device(target.device_name, target.model)
        switching = _SwitchingTransport(engine, campus)
        switching.observation_context = {}
        switching.clock = clock
        switching.capped_sleep = clock.sleep
        switching.remaining_seconds = lambda: 10000.0
        view = _HybridView(
            switching,
            switching,
            {
                item.name
                for item in contract.topology.devices
                if item.model not in {"Server-PT", "PC-PT"}
            },
        )

        def bind_channel(method):
            def call(script, *args):
                assert args[-1] == channel
                transcript.append(script)
                return method(script, *args[:-1])

            return call

        def query_inventory(selected, selected_channel):
            assert selected_channel == channel
            rows = [row for row in inventory if row["device_name"] in selected]
            if not wrong_interface:
                return rows
            action = next(
                item
                for item in contract.configuration_plan.actions
                if isinstance(item, ConfigureDhcpRelay)
            )
            target = manifest.binding_for(action.device_id)
            return [
                row
                | {"interfaces": [], "runtime_fingerprint": target.runtime_fingerprint}
                if row["device_name"] == target.deployed_name
                else row
                for row in rows
            ]

        def compose(**kwargs):
            return real_session(
                **(
                    kwargs
                    | {
                        "controls": SessionControls(clock=clock, sleeper=clock.sleep),
                        "observe_source_tree": lambda: SourceTreeIdentity(
                            sha=SIM_SHA, tree=SIM_TREE, dirty=not with_reader
                        ),
                    }
                )
            )

        monkeypatch.setattr(service_tools, "compose_service_session", compose)
        if grants is not None:
            monkeypatch.setattr(
                service_session, "server_pt_dhcp_cohort_grants", lambda: grants
            )
        mcp = FastMCP("public-cohort-offline")
        service_tools.register_service_tools(
            mcp,
            send_and_wait=bind_channel(view.send_and_wait),
            dispatch_and_wait=bind_channel(view.dispatch_and_wait),
            send_payload=bind_channel(view.send),
            query_inventory=query_inventory,
            pick_channel=pick_channel,
            observe_environment=lambda _selected: fingerprint,
            manifest_store_factory=ManifestStore,
            record_store_factory=lambda: store,
        )
        answer = invoke(
            mcp,
            {
                "intent_json": contract.intent_json,
                "deployment_id": manifest.deployment_id,
                "packet_tracer_version": BUILD,
                "run_label": "offline",
            },
        )
        assert pick_calls == [channel]
        result = json.loads(answer)
        record = store.load(manifest.deployment_id, result["run_id"])
        return result, record, transcript, campus, engine.snapshot()
    finally:
        engine.close()


def _set_relay_baseline(campus, relays, gateways, state):
    """Model the output before a setter can overwrite the second helper.

    `absent` is a new router: its ports have no address, so IOS prints no
    helper line at all. Every other state but `hidden` starts addressed.
    """
    if state == "absent":
        return
    if state == "hidden":
        relay = relays[-1]
        campus.preexisting_helpers[(relay.device_name, relay.interface)] = "192.0.2.99"
        return
    for item in relays:
        subject = (item.device_name, item.interface)
        campus.routers[item.device_name].interfaces[item.interface] = gateways[subject]
    if state == "addressed":
        return
    if state == "expected":
        campus.helpers.update(
            {(item.device_name, item.interface): item.server_address for item in relays}
        )
        return
    relay = relays[-1]
    output = campus._output
    expected = f"Helper address is {relay.server_address}"
    fields = {
        "foreign": "Helper address is 192.0.2.99",
        "multiple": expected + "\n  Helper address is 192.0.2.99",
        "duplicate": expected + "\n  " + expected,
        "continued": expected + "\n                    192.0.2.99",
        "unreadable": "",
        "malformed": expected + "\n  Helper address is",
        "two_interfaces": "FastEthernet9/9 is up, line protocol is up\n  " + expected,
        "rejected": "% Invalid input detected\n  " + expected,
    }

    def read(device):
        raw = output(device)
        if (
            device != relay.device_name
            or campus.commands.get(device) != f"show ip interface {relay.interface}"
            or (device, relay.interface) in campus.helpers
        ):
            return raw
        reply = json.loads(raw)
        if state == "unattributed":
            reply.update(owner_name="", owner_candidates=2)
        elif state == "wrong_interface":
            reply["output"] = reply["output"].replace(
                f"\n{relay.interface} is", "\nFastEthernet9/9 is"
            )
        else:
            reply["output"] = reply["output"].replace(
                "Helper address is not set", fields[state]
            )
        return json.dumps(reply)

    campus._output = read


@pytest.mark.parametrize(
    "state",
    [
        "foreign",
        "multiple",
        "duplicate",
        "continued",
        "unreadable",
        "malformed",
        "two_interfaces",
        "wrong_interface",
        "rejected",
        "unattributed",
    ],
)
def test_preexisting_relay_conflict_blocks_every_effect(
    tmp_path, monkeypatch, cohort, state
):
    """A problem on the second router must stop the entire configured cohort."""
    _contract, _clients, grant = cohort
    result, record, transcript, _campus, snapshot = _run(
        tmp_path, monkeypatch, cohort, (grant,), relay_baseline=state
    )
    assert not any(
        "configureIosDevice" in script or "var results=[]" in script
        for script in transcript
    ), "Preflight must refuse before the first IOS or service write."
    assert not snapshot["static_addresses"]
    assert not any(snapshot["dhcp_setter_calls"].values())
    assert record.configuration_result.preflight_errors
    assert record.configuration_result.failure_code.value == (
        "verification_failed"
        if state in {"foreign", "multiple", "duplicate"}
        else "observability_limitation"
    )
    assert not record.configuration_result.action_results
    assert record.service_result is None
    assert result["refusal_code"] == "e5_contradiction"


@pytest.mark.parametrize(
    ("state", "cause"),
    [
        ("unreadable", "relay_helper_unreadable"),
        ("wrong_interface", "relay_interface_unproven"),
    ],
)
def test_an_unreadable_baseline_keeps_the_console_text(
    tmp_path, monkeypatch, cohort, state, cause
):
    """The durable record must show what the router printed (E19 did not)."""
    _contract, _clients, grant = cohort
    result, record, _transcript, _campus, _snapshot = _run(
        tmp_path, monkeypatch, cohort, (grant,), relay_baseline=state
    )
    [error] = record.configuration_result.preflight_errors
    assert cause in error
    assert "line protocol is up" in error
    assert "Internet address is" in error
    assert result["refusal_code"] == "e5_contradiction"


def test_a_failed_relay_blocks_only_the_clients_behind_it(
    tmp_path, monkeypatch, cohort
):
    """A helper hidden until addressing contradicts one segment (S24)."""
    contract, clients, grant = cohort
    result, record, _transcript, _campus, snapshot = _run(
        tmp_path,
        monkeypatch,
        cohort,
        (grant,),
        relay_baseline="hidden",
        protected=True,
    )
    [failed] = [
        item
        for item in record.configuration_result.verification_results
        if item.status is ActionExecutionStatus.FAILED
    ]
    assert failed.evidence_method == "fresh_show_ip_interface_helper"
    relay = next(
        item
        for item in contract.configuration_plan.actions
        if item.id == failed.action_id
    )
    behind = {
        item.device_id
        for item in contract.configuration_plan.actions
        if isinstance(item, SetEndpointDhcp) and item.segment_id == relay.segment_id
    }
    assert 0 < len(behind) < len(clients)
    # Nothing was sent to the clients behind the failed relay.
    setters = snapshot["dhcp_setter_calls"]
    assert setters["configurePcIpDhcp"] == len(clients) - len(behind)
    assert len(snapshot["dhcp_runs"]) == len(clients) - len(behind)
    assert record.refusal_code is ServiceEntryRefusal.NONE
    assert result["status"] == "partial"
    assert record.dirty_state is not DirtyState.CLEAN
    assert f"e5_contradiction_contained:dhcp_relay_failed:{relay.id}" in (
        record.limitations
    )
    assert len(record.clients) == len(clients)
    for client in record.clients:
        for outcome in client.results.values():
            if client.client_device_id not in behind:
                assert outcome.status is ActionExecutionStatus.VERIFIED
                continue
            assert {check.status for check in outcome.checks} == {
                ActionExecutionStatus.DEPENDENCY_BLOCKED
            }
            assert {check.cause for check in outcome.checks} == {
                f"dhcp_relay_failed:{relay.id}"
            }


@pytest.mark.parametrize("relay_baseline", ["absent", "hidden"])
def test_an_unknown_configuration_outcome_stops_every_service(
    tmp_path, monkeypatch, cohort, relay_baseline
):
    """A failed relay does not make another action's effect known (S24)."""
    contract, _clients, grant = cohort
    route = next(
        item
        for item in contract.configuration_plan.actions
        if item.action_type is ConfigurationActionType.CONFIGURE_STATIC_ROUTE
    )
    apply = PacketTracerEnterpriseConfigurationRuntime.apply_actions

    def uncertain(self, actions):
        return [
            row.model_copy(
                update={
                    "applied": False,
                    "dispatch": DispatchFact.ACCEPTANCE_UNKNOWN,
                    "result": ResultFact.NOT_OBSERVED,
                    "postcondition": PostconditionFact.UNOBSERVED,
                    "transition": TransitionFact.UNOBSERVED,
                    "attempted": None,
                    "failure_code": ConfigurationFailureCode.OUTCOME_UNKNOWN,
                }
            )
            if row.action_id == route.id
            else row
            for row in apply(self, actions)
        ]

    monkeypatch.setattr(
        PacketTracerEnterpriseConfigurationRuntime, "apply_actions", uncertain
    )
    result, record, _transcript, _campus, snapshot = _run(
        tmp_path,
        monkeypatch,
        cohort,
        (grant,),
        relay_baseline=relay_baseline,
        protected=True,
    )
    assert record.e5_effect_uncertain is True
    assert record.refusal_code is ServiceEntryRefusal.E5_EFFECT_UNCERTAIN
    assert result["status"] == "unknown"
    assert record.service_result is None
    assert not snapshot["dhcp_runs"]


def test_a_withheld_client_keeps_its_relay_when_recovery_fails(
    tmp_path, monkeypatch, cohort
):
    """The later failure belongs to the clients that recovery handled (S24)."""
    _contract, clients, grant = cohort
    _result, record, _transcript, _campus, snapshot = _run(
        tmp_path,
        monkeypatch,
        cohort,
        (grant,),
        relay_baseline="hidden",
        protected=True,
        acquisition_throws=True,
    )
    causes = {
        client.client_device_id: {
            check.cause
            for outcome in client.results.values()
            for check in outcome.checks
        }
        for client in record.clients
    }
    behind = [
        names
        for names in causes.values()
        if any(name.startswith("dhcp_relay_failed:") for name in names)
    ]
    assert 0 < len(behind) < len(clients)
    assert all(len(names) == 1 for names in behind)
    assert not snapshot["dhcp_runs"]


@pytest.mark.parametrize("sample", [1, 2])
def test_a_confirmed_lease_that_disappears_once_is_not_verified(
    tmp_path, monkeypatch, cohort, sample
):
    """Two good samples do not erase the one without the row (S19)."""
    index = enterprise_service_runtime._lease_rows_by_address
    seen = []

    def lose_one(rows):
        found = index(rows)
        if not seen and found:
            seen.append(sorted(found)[-1])
        if seen and seen[0] in found:
            seen.append("")
            if len(seen) == sample + 1:
                del found[seen[0]]
        return found

    monkeypatch.setattr(enterprise_service_runtime, "_lease_rows_by_address", lose_one)
    result, record, _transcript, _campus, _snapshot = _run(
        tmp_path, monkeypatch, cohort, (cohort[2],), protected=True
    )
    assert result["status"] != "verified"
    lost = [
        check
        for client in record.clients
        for outcome in client.results.values()
        for check in outcome.checks
        if check.cause == "dhcp_recovery_lease_identity_changed"
    ]
    assert len(lost) == 1
    assert lost[0].status is ActionExecutionStatus.FAILED


def _relay_result(plan, *, failed=(), applied=(), errors=(), session_failed=False):
    """Describe one E5 result by the actions that failed or were not reached."""

    def status(action):
        if action.id in failed:
            return ActionExecutionStatus.FAILED
        if isinstance(action, SetEndpointDhcp) and action.id not in applied:
            return ActionExecutionStatus.DEPENDENCY_BLOCKED
        return ActionExecutionStatus.APPLIED

    failure = ConfigurationFailureCode.NONE
    if session_failed:
        failure = ConfigurationFailureCode.SESSION_FAILED
    elif failed:
        failure = ConfigurationFailureCode.APPLICATION_FAILED
    return ConfigurationApplicationResult(
        config_plan_id=plan.id,
        config_semantic_hash=plan.semantic_hash,
        source_topology_hash=plan.source_topology_hash,
        status=ConfigurationApplicationStatus.PARTIAL
        if failed
        else ConfigurationApplicationStatus.APPLIED,
        failure_code=failure,
        preflight_errors=list(errors),
        action_results=[
            ActionApplicationResult(action_id=item.id, status=status(item))
            for item in plan.actions
        ],
    )


@pytest.mark.parametrize(
    "case",
    [
        "one relay",
        "session stopped at relay",
        "every relay",
        "another failure",
        "changed client",
        "preflight",
        "nobody else selected",
        "not governed",
        "no failure",
    ],
)
def test_only_a_relay_failure_with_untouched_clients_is_contained(cohort, case):
    """Everything else keeps the stop for the whole run (S24)."""
    actions = cohort[0].configuration_plan.actions
    relays = [item for item in actions if isinstance(item, ConfigureDhcpRelay)]
    modes = [item for item in actions if isinstance(item, SetEndpointDhcp)]
    behind = [item for item in modes if item.segment_id == relays[0].segment_id]
    failed, applied, errors = {relays[0].id}, set(), []
    governed = {item.id for item in actions}
    selected = {item.device_id for item in modes}
    if case == "every relay":
        failed = {item.id for item in relays}
        behind = [item for item in modes if item.segment_id != "hq-data"]
    elif case == "another failure":
        failed.add(
            next(
                item.id
                for item in actions
                if isinstance(item, ConfigureRoutedInterface)
            )
        )
    elif case == "changed client":
        applied = {behind[-1].id}
    elif case == "preflight":
        errors = ["relay_helper_unreadable"]
    elif case == "nobody else selected":
        selected = {item.device_id for item in behind}
    elif case == "not governed":
        governed -= failed
    elif case == "no failure":
        failed = set()
    withheld = entry._withheld_by_relays(
        actions,
        _relay_result(
            cohort[0].configuration_plan,
            failed=failed,
            applied=applied,
            errors=errors,
            session_failed=case == "session stopped at relay",
        ),
        governed,
        selected,
    )
    contained = case in ("one relay", "every relay")
    assert withheld.keys() == (
        {item.device_id for item in behind} if contained else set()
    )


@pytest.mark.parametrize("state", ["absent", "addressed", "expected"])
def test_both_attributed_relay_reads_precede_e5(tmp_path, monkeypatch, cohort, state):
    """An empty or already-correct pair admits the actual registered effect path."""
    contract, _clients, grant = cohort
    result, _record, transcript, _campus, _snapshot = _run(
        tmp_path, monkeypatch, cohort, (grant,), relay_baseline=state
    )
    assert result["status"] == "verified", result["blocked_reason"]
    first_write = next(
        index
        for index, script in enumerate(transcript)
        if "configureIosDevice" in script
    )
    for action in contract.configuration_plan.actions:
        if isinstance(action, ConfigureDhcpRelay):
            assert any(
                action.device_name in script
                and f"show ip interface {action.interface}" in script
                for script in transcript[:first_write]
            ), action.device_name


@pytest.mark.parametrize("protected", [False, True])
@pytest.mark.parametrize("use_default", [False, True])
def test_reviewed_cohort_reaches_e5_and_e6_via_registered_handler(
    tmp_path, monkeypatch, cohort, protected, use_default
):
    """The actual registered path admits only the scoped helpers and every lease."""
    _contract, clients, grant = cohort
    baseline = capability_snapshot_hash(packet_tracer_service_capabilities(BUILD))
    defaults = server_pt_dhcp_cohort_grants()
    injected = (grant,)
    if use_default:
        [default] = [item for item in defaults if item.scope == grant.scope]
        grant = default
        injected = None
    result, record, transcript, campus, snapshot = _run(
        tmp_path, monkeypatch, cohort, injected, protected=protected
    )
    assert result["status"] == "verified", (result["blocked_reason"], result)
    assert len(campus.helpers) == 2
    assert set(campus.helpers.values()) == {grant.scope.server_address}
    assert len(record.clients) == len(clients) == 11
    assert {client.deployed_name for client in record.clients} == set(clients)
    leases = {
        check.expectation_id: client.deployed_name
        for client in record.clients
        for outcome in client.results.values()
        for check in outcome.checks
        if check.kind is ServiceVerificationKind.DHCP_LEASE
    }
    assert set(leases.values()) == set(clients)
    assert {
        leases[row.expectation_id]: row.observed["effective_pool_name"]
        for row in record.service_result.verification_results
        if row.expectation_id in leases
        and row.status.value == "verified"
        and row.claim_level == "attributed_to_effective_server_pool"
    } == clients
    steps = [
        match[1]
        for script in transcript
        if (
            match := re.search(
                r'step:"(dhcp_clients|client_bindings|dhcp_server_policy|dhcp_lease_calibration|dhcp_lease_tail)"',
                script,
            )
        )
    ]
    settling, census = steps[:1], steps[1:]
    assert settling == ["dhcp_clients"]
    subjects = ["dhcp_clients", "client_bindings", "dhcp_server_policy"]
    complete = [*subjects, "dhcp_lease_calibration"]
    short = [*subjects, "dhcp_lease_tail"]
    assert census == complete + (
        short * (len(clients) - 1) + complete if protected else []
    )
    assert any(
        row.step == "A11"
        and row.subject == "dhcp_cohort_seal"
        and row.outcome == grant.sealed_evidence_sha256
        for row in record.admission.reads
    )
    assert {row["device"] for row in snapshot["dhcp_runs"]} == (
        set(clients) if protected else set()
    )
    assert len(snapshot["dhcp_runs"]) == (len(clients) if protected else 0)
    assert record.capability_snapshot.catalog_hash != baseline
    assert (
        capability_snapshot_hash(packet_tracer_service_capabilities(BUILD)) == baseline
    )
    assert server_pt_dhcp_cohort_grants() == defaults


def _assert_refusal_accounts_for_clients(record, result, cohort):
    """List each selected client with the reason, or say why it is not listed (S14)."""
    contract, clients, _grant = cohort
    step, code = record.admission.refusals[-1].step, record.refusal_code
    if step == "A7":
        assert record.clients == []
        assert record.limitations == ["clients_not_listed:refused_before_selection"]
        return
    expected = {
        (client, service.id)
        for service in contract.service_plan.services
        for client in service.client_device_ids
    }
    rows = [
        (client.client_device_id, identifier, outcome)
        for client in record.clients
        for identifier, outcome in client.results.items()
    ]
    assert {(client, identifier) for client, identifier, _outcome in rows} == expected
    assert record.selected_clients == [item.client_device_id for item in record.clients]
    assert all(item.deployed_name and item.model for item in record.clients)
    for _client, _service, outcome in rows:
        assert outcome.status is ActionExecutionStatus.SKIPPED
        assert f"run_refused:{code.value}" in outcome.limitations
        assert {check.cause for check in outcome.checks} <= {
            f"run_refused:{code.value}"
        }
    assert len(result["clients"]) == len(record.clients) == len(clients)


@pytest.mark.parametrize("refusal", list(ServiceEntryRefusal))
@pytest.mark.parametrize("planned", [True, False])
def test_every_pair_carries_the_refusal_even_without_checks(cohort, refusal, planned):
    """A service may plan no check for its clients (S23)."""
    plan = cohort[0].service_plan
    if not planned:
        plan = plan.model_copy(update={"verification_expectations": []})
    rows = entry._client_rows(plan, None, plan.services, {}, {}, refusal=refusal)
    outcomes = [outcome for row in rows for outcome in row.results.values()]
    assert outcomes
    for outcome in outcomes:
        refused = f"run_refused:{refusal.value}" in outcome.limitations
        assert refused == (refusal is not ServiceEntryRefusal.NONE)
        assert ("no_client_check_planned" in outcome.limitations) == (not planned)
        assert outcome.limitations


@pytest.mark.parametrize(
    ("known", "over_budget", "reason"),
    [
        (False, False, "refused_before_selection"),
        (False, True, "reporting_budget_exceeded"),
        (True, False, "no_client_selected"),
    ],
)
def test_a_refusal_without_client_rows_says_why(cohort, known, over_budget, reason):
    """An empty list alone reads as if every client were fine (S14)."""
    contract = cohort[0]
    plan = contract.service_plan.model_copy(update={"services": []})
    run = SimpleNamespace(
        selection=(plan, contract.manifest) if known else None,
        limitations=[entry.CLIENTS_OVER_BUDGET] if over_budget else [],
        record=SimpleNamespace(clients=[], selected_clients=[], limitations=[]),
    )
    entry._list_refused_clients(run, ServiceEntryRefusal.CAPABILITY_UNKNOWN)
    assert run.record.clients == []
    assert run.record.limitations == [f"clients_not_listed:{reason}"]


@pytest.mark.parametrize(
    "case",
    [
        "empty",
        "build",
        "channel",
        "scope",
        "ambiguous",
        "target",
        "no_reader",
        "narrow_e6",
    ],
)
def test_grant_refusal_dispatches_nothing(tmp_path, monkeypatch, cohort, case):
    """Missing, foreign or incompletely selected authority refuses before E5."""
    _contract, _clients, grant = cohort
    grants = (grant,)
    if case == "empty":
        grants = ()
    elif case == "build":
        grants = (replace(grant, build="9.0.1.0999"),)
    elif case == "scope":
        grants = (
            replace(grant, scope=replace(grant.scope, server_netmask="255.255.0.0")),
        )
    elif case == "ambiguous":
        grants = (grant, replace(grant, grant_id="other-offline-grant"))
    elif case == "narrow_e6":
        narrow = entry._plan_for

        def omit_lease(*args):
            plan = narrow(*args)
            lease = next(
                item
                for item in plan.verification_expectations
                if item.kind is ServiceVerificationKind.DHCP_LEASE
            )
            return plan.model_copy(
                update={
                    "verification_expectations": [
                        item
                        for item in plan.verification_expectations
                        if item.id != lease.id
                    ]
                }
            )

        monkeypatch.setattr(entry, "_plan_for", omit_lease)

    result, record, transcript, campus, _snapshot = _run(
        tmp_path,
        monkeypatch,
        cohort,
        grants,
        channel="http" if case == "channel" else "file",
        with_reader=case != "no_reader",
        wrong_interface=case == "target",
    )
    assert result["status"] == "refused"
    steps = {"target": "A10", "narrow_e6": "A11", "no_reader": "A11"}
    assert record.admission.refusals[-1].step == steps.get(case, "A7")
    _assert_refusal_accounts_for_clients(record, result, cohort)
    assert record.configuration_result is None
    assert record.service_result is None
    assert not campus.helpers
    assert not any(
        "configureIosDevice" in script or "var results=[]" in script
        for script in transcript
    )


def _events(record, phase):
    return [row for row in record.operational_readiness if row.get("phase") == phase]


#: The clients are still asking when the pools would appear without a wait.
_FAST_CONFIGURATION = {
    "dhcp_mode_acquire_after_evals": 30,
    "dhcp_asking_clients_collide_on_enable": True,
}


def test_clients_still_asking_settle_before_any_pool_exists(
    tmp_path, monkeypatch, cohort
):
    """With fast configuration, waiting prevents the E22 repeated addresses."""
    _contract, clients, grant = cohort
    result, record, _transcript, _campus, snapshot = _run(
        tmp_path,
        monkeypatch,
        cohort,
        (grant,),
        protected=True,
        engine_config=_FAST_CONFIGURATION,
    )
    assert result["status"] == "verified", result["blocked_reason"]
    [settled] = _events(record, "dhcp_settling")
    assert settled["event"] == "clients_settled"
    assert settled["states"] == {"link_local": len(clients)}
    assert settled["waited_seconds"] > 0
    assert len(snapshot["dhcp_runs"]) == len(clients)


def test_without_the_wait_the_refusal_names_the_repeated_addresses(
    tmp_path, monkeypatch, cohort
):
    """The previous order reproduces E22, and its record now explains the stop."""
    _contract, _clients, grant = cohort
    monkeypatch.setattr(entry, "settle_dhcp_clients", lambda *_args, **_kwargs: "")
    result, record, _transcript, _campus, snapshot = _run(
        tmp_path,
        monkeypatch,
        cohort,
        (grant,),
        protected=True,
        engine_config=_FAST_CONFIGURATION,
    )
    assert result["status"] != "verified"
    assert not snapshot["dhcp_runs"]
    [refusal] = _events(record, "dhcp_recovery")
    assert refusal["event"] == "shared_refusal"
    assert refusal["refused_scans"]
    for scan in refusal["refused_scans"].values():
        assert scan["cause"] == "backend_scan_refused"
        assert scan["scan_error"] == "duplicate_or_conflicting_lease_identity"
        repeated = [row["ip"] for row in scan["repeated_rows"]]
        assert repeated and all(repeated.count(ip) == 2 for ip in repeated)


def _recovery_run(tmp_path, monkeypatch, cohort, **config):
    result, record, _transcript, _campus, snapshot = _run(
        tmp_path,
        monkeypatch,
        cohort,
        (cohort[2],),
        protected=True,
        engine_config=config,
    )
    return result, _events(record, "dhcp_recovery"), snapshot


@pytest.mark.parametrize(("evaluations", "samples"), [(0, 1), (5, 2), (8, 3)])
def test_the_next_client_starts_only_after_the_last_one_holds_its_lease(
    tmp_path, monkeypatch, cohort, evaluations, samples
):
    """A slow exchange delays the next start and changes nothing else."""
    _contract, clients, _grant = cohort
    result, events, snapshot = _recovery_run(
        tmp_path, monkeypatch, cohort, dhcp_run_acquire_after_evals=evaluations
    )
    assert result["status"] == "verified", result["blocked_reason"]
    assert [row["event"] for row in events] == [
        "start_intent",
        "start_outcome",
        "start_settled",
    ] * len(clients) + ["recovery_ended"]
    settled = events[2:-1:3]
    assert {row["state"] for row in settled} == {"assigned_observer"}
    assert {row["samples"] for row in settled} == {samples}
    assert len({row["ipv4"] for row in settled}) == len(clients)
    assert len(snapshot["dhcp_runs"]) == len(clients)


def test_an_address_that_arrives_during_a_reading_waits_for_the_next(
    tmp_path, monkeypatch, cohort
):
    """The address was read before it arrived and the binding after it (S20)."""
    result, events, _snapshot = _recovery_run(
        tmp_path, monkeypatch, cohort, dhcp_run_acquire_after_evals=6
    )
    assert result["status"] == "verified", result["blocked_reason"]
    doubts = [row for row in events if row["event"] == "step_unconfirmed"]
    settled = [row for row in events if row["event"] == "start_settled"]
    assert len(doubts) == len(settled) == len(cohort[1])
    for doubt, start in zip(doubts, settled, strict=True):
        parts = doubt["reads"]
        name = doubt["causes"][0].removeprefix("binding_differs:")
        [shown], [bound] = (
            [row for row in parts[part]["payload"]["clients"] if row["device"] == name]
            for part in ("clients", "bindings")
        )
        assert shown["ipv4"] == "0.0.0.0"
        assert bound["ipv4"] == start["ipv4"]
        assert start["sample"] == doubt["sample"] + 1


def test_the_native_table_end_confirms_every_short_read(tmp_path, monkeypatch, cohort):
    """Packet Tracer ends a table with an exception, which each step must accept."""
    result, events, _snapshot = _recovery_run(
        tmp_path, monkeypatch, cohort, dhcp_table_end="native"
    )
    assert result["status"] == "verified", result["blocked_reason"]
    assert not [row for row in events if row["event"] == "step_unconfirmed"]
    assert events[-1]["complete_censuses"] == 2
    assert events[-1]["short_reads"] == len(cohort[1]) - 1


def test_a_start_that_stays_open_withholds_every_later_start(
    tmp_path, monkeypatch, cohort
):
    """While one client is still asking, no other client may ask."""
    result, events, snapshot = _recovery_run(
        tmp_path, monkeypatch, cohort, dhcp_run_acquire_after_evals=100_000
    )
    assert result["status"] != "verified"
    assert len(snapshot["dhcp_runs"]) == 1
    assert [row["event"] for row in events] == [
        "start_intent",
        "start_outcome",
        "step_unconfirmed",
        "start_unsettled",
        "recovery_ended",
    ]
    assert events[-2]["state"] == "ineligible:no_address"
    assert events[-2]["samples"] == SP2_START_SAMPLES


def test_a_failed_client_does_not_withhold_the_others(tmp_path, monkeypatch, cohort):
    """Back on link-local with no lease row, its exchange is over."""
    _contract, clients, _grant = cohort
    failed = next(iter(clients))
    result, events, snapshot = _recovery_run(
        tmp_path, monkeypatch, cohort, dhcp_run_failed_client=failed
    )
    assert result["status"] != "verified"
    assert len(snapshot["dhcp_runs"]) == len(clients)
    states = [row["state"] for row in events if row["event"] == "start_settled"]
    assert sorted(states) == ["assigned_observer"] * (len(clients) - 1) + ["eligible"]


def test_a_client_that_never_settles_stops_before_the_first_service_effect(
    tmp_path, monkeypatch, cohort
):
    """No pool, no server start and no client start follow an endless request."""
    _contract, clients, grant = cohort
    result, record, _transcript, _campus, snapshot = _run(
        tmp_path, monkeypatch, cohort, (grant,), protected=True, asks_forever=True
    )
    assert result["status"] == "unknown"
    assert result["blocked_reason"].startswith("dhcp_clients_not_settled:11:")
    [event] = _events(record, "dhcp_settling")
    assert event["states"] == {"no_address": len(clients)}
    assert set(event["asking"]) == set(clients)
    assert event["waited_seconds"] == (
        (SP2_SETTLING_SAMPLES - 1) * SP2_ACQUISITION_WAIT_SECONDS
    )
    assert record.service_result is None
    assert not snapshot["dhcp_runs"]
    assert not any(
        row["effect"] != "clientMode" for row in snapshot["dhcp_timeline"]
    ), snapshot["dhcp_timeline"]


def test_unknown_recovery_start_withholds_later_starts_and_requests(
    tmp_path, monkeypatch, cohort
):
    """The actual session reports the uncertain effect and spends no later start."""
    _contract, _clients, grant = cohort
    _result, record, _transcript, _campus, snapshot = _run(
        tmp_path, monkeypatch, cohort, (grant,), protected=True, acquisition_throws=True
    )
    events = [
        row
        for row in record.operational_readiness
        if row.get("phase") == "dhcp_recovery"
    ]
    assert [row["event"] for row in events] == ["start_intent", "start_outcome"]
    assert events[1]["outcome"] == "unknown"
    assert record.service_result is not None
    assert not snapshot["dhcp_runs"]
    checks = [
        check
        for client in record.clients
        for service in client.results.values()
        for check in service.checks
    ]
    assert any(check.cause == "dhcp_recovery_outcome_unknown" for check in checks)
    assert all(
        check.status.value != "verified"
        for check in checks
        if check.kind
        in {
            ServiceVerificationKind.DHCP_LEASE,
            ServiceVerificationKind.HTTP_FETCH,
            ServiceVerificationKind.DNS_RESOLUTION,
            ServiceVerificationKind.HTTP_BY_HOSTNAME,
        }
    )
