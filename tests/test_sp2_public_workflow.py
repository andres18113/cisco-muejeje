"""Exercise both SP-2 system profiles on the counted simulated file channel."""

import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest
from campus_product_simulation import CampusPlans
from cold_http_acceptance_harness import FakeClock
from mcp.server.fastmcp import FastMCP
from service_entry_fixture import IsolationPreflight

from packet_tracer_mcp.adapters import service_session
from packet_tracer_mcp.adapters.cli import service_qualification
from packet_tracer_mcp.adapters.cli.sp2_public_qualification import sp2_public_contract
from packet_tracer_mcp.application.ports.service_qualification import OpenedTransport
from packet_tracer_mcp.application.server_service_qualification.contracts import (
    CampaignQualificationAuthority,
    campaign_admits_stage,
)
from packet_tracer_mcp.application.use_cases.qualify_server_services import (
    qualify_server_services,
)
from packet_tracer_mcp.application.use_cases.server_pt_campaign import (
    SP2_CAMPAIGN,
    SP2_CAPACITY_SUCCESSOR_CAMPAIGN,
)
from packet_tracer_mcp.application.use_cases.sp2_public_acceptance import (
    sp2_public_record_findings,
)
from packet_tracer_mcp.application.use_cases.sp2_public_forwarding_evidence import (
    forwarding_subjects_match,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import ServiceRunStatus
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureServerDhcpPool,
)
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    SP2_PUBLIC_STAGES,
    ExecutionMode,
    MeasurementConclusion,
    QualificationOutcome,
    QualificationStage,
    RefusalSubject,
    stage_definition,
)
from packet_tracer_mcp.domain.enterprise.models.service_run_record import (
    ServiceRunRecord,
    SourceTreeIdentity,
)
from tests.service_qualification_engine import (
    SIM_PROCESS_INCARNATION,
    SIM_SHA,
    SIM_TREE,
    NodeEngine,
    authorization_args,
    request_args,
    require_node,
    simulated_boundaries,
)
from tests.test_public_dhcp_cohort import BUILD, _cohort
from tests.test_sp2_mixed_product_stage import (
    SERVER,
    _HybridView,
    _InitiallyUnconfiguredL2Campus,
    _SwitchingTransport,
)
from tests.test_sp2_remote_relay_stage import _RelayCampus

RUN_ID = "public-workflow-offline"


def _request(stage):
    return service_qualification._request(
        request_args(stage.value) + authorization_args(stage.value)
    )


@pytest.mark.parametrize(
    ("stage", "clients", "ceiling", "reserve"),
    [
        (QualificationStage.SP2_PUBLIC_MIXED, 11, (3200, 3600), (39, 420)),
        (QualificationStage.SP2_PUBLIC_CAPACITY, 54, (6000, 10800), (131, 5400)),
    ],
)
def test_public_profile_binds_its_budget_and_protected_reserve(
    stage, clients, ceiling, reserve
):
    """The profile binds its client count, file channel and non-fungible reserve."""
    definition = stage_definition(stage.value)
    assert definition.profile_id == stage.value
    assert definition.profile_version == "1"
    assert definition.allowed_channels == ("file",)
    assert len(definition.selected_clients) == clients
    assert (definition.budget.max_operations, definition.budget.max_seconds) == ceiling
    assert (definition.reserve_operations, definition.budget.reserve_seconds) == reserve
    assert definition.planned_minimum_operations <= definition.budget.max_operations


@pytest.mark.parametrize("stage", SP2_PUBLIC_STAGES)
@pytest.mark.parametrize(
    "private_authority", [None, SP2_CAMPAIGN, SP2_CAPACITY_SUCCESSOR_CAMPAIGN]
)
def test_public_profiles_have_no_live_selector(tmp_path, stage, private_authority):
    """The coordinator refuses without a separately admitted public authority."""
    request = _request(stage)
    definition = stage_definition(stage.value)
    authority = None
    if private_authority:
        assert not campaign_admits_stage(private_authority.campaign_id, definition)
        auth = request.authorization
        authority = CampaignQualificationAuthority(
            private_authority.campaign_id,
            1,
            f"episode-0001-{auth.attempt_id}-qualification-admission",
            auth.attempt_id,
            auth.authorization_id,
            SIM_SHA,
            SIM_TREE,
            SIM_PROCESS_INCARNATION,
        )
    boundaries = simulated_boundaries(
        tmp_path,
        None,
        execution_mode=ExecutionMode.LIVE,
        campaign_source_authority=authority,
        open_transport=lambda _channel: pytest.fail("Unadmitted mailbox contact"),
    )
    result = qualify_server_services(
        request, boundaries, experimental_capabilities=frozenset()
    )
    assert result.outcome is QualificationOutcome.REFUSED
    assert result.refusals[0].subject is RefusalSubject.AUTHORIZATION


@pytest.mark.parametrize("stage", SP2_PUBLIC_STAGES)
def test_missing_default_grant_refuses_before_fixture_or_channel(
    tmp_path, monkeypatch, stage
):
    """Grant matching precedes write-ahead fixture creation and product calls."""
    monkeypatch.setattr(service_session, "server_pt_dhcp_cohort_grants", lambda: ())
    boundaries = simulated_boundaries(
        tmp_path,
        None,
        open_transport=lambda _channel: pytest.fail("Mailbox contact without a grant"),
    )
    result = qualify_server_services(
        _request(stage), boundaries, experimental_capabilities=frozenset()
    )
    assert result.outcome is QualificationOutcome.REFUSED
    assert result.refusals[0].subject is RefusalSubject.AUTHORIZATION
    assert "exact public SP-2 cohort" in result.refusals[0].detail
    assert result.record is None


def test_measured_mixed_grant_does_not_match_capacity(monkeypatch):
    """The shipped E12 scope cannot authorize the capacity profile."""
    [mixed] = [
        grant
        for grant in service_session.server_pt_dhcp_cohort_grants()
        if grant.grant_id == "sp2/e12/mixed-v2"
    ]
    monkeypatch.setattr(
        service_session, "server_pt_dhcp_cohort_grants", lambda: (mixed,)
    )
    assert sp2_public_contract(BUILD, RUN_ID, False) is not None
    assert sp2_public_contract(BUILD, RUN_ID, True) is None


def test_public_profile_refuses_a_substituted_open_channel(tmp_path):
    """An opened HTTP receiver cannot stand in for the admitted file receiver."""
    closed = []
    opened = OpenedTransport("http", object(), True, "substituted")
    boundaries = simulated_boundaries(
        tmp_path,
        None,
        open_transport=lambda channel: opened if channel == "file" else pytest.fail(),
        close_transport=closed.append,
    )
    result = qualify_server_services(
        _request(QualificationStage.SP2_PUBLIC_MIXED),
        boundaries,
        experimental_capabilities=frozenset(),
    )
    assert result.outcome is QualificationOutcome.REFUSED
    assert result.refusals[0].subject is RefusalSubject.TRANSPORT
    assert closed == [opened]
    assert not result.record.operations


class _PublicChannel:
    """Route product calls to the existing hybrid simulator on the same channel."""

    def __init__(self, engine, campus, clock, network_names, terminal_fault):
        self.switching = _SwitchingTransport(engine, campus)
        self.switching.observation_context = None
        self.switching.clock = clock
        self.switching.capped_sleep = clock.sleep
        self.switching.remaining_seconds = lambda: 1000.0
        self.product = _HybridView(self.switching, self.switching, network_names)
        self.phase = "setup"
        self.terminal_fault = terminal_fault
        self.calls = []

    def _call(self, method, script, *args):
        self.calls.append((self.phase, method, script))
        receiver = (
            self.product
            if self.phase == "product" and ",wanted={},arr=[];" not in script
            else self.switching
        )
        outcome = getattr(receiver, method)(script, *args)
        if (
            self.phase == "terminal"
            and self.terminal_fault
            and method == "dispatch_and_wait"
            and 'step:"client_bindings"' in script
        ):
            return replace(outcome, body="")
        return outcome

    def send_and_wait(self, script, timeout):
        return self._call("send_and_wait", script, timeout)

    def dispatch_and_wait(self, script, timeout):
        return self._call("dispatch_and_wait", script, timeout)

    def send(self, script):
        return self._call("send", script)


def _assert_pool_listings_are_exact(record, contract, manifest, capacity):
    """Take the native order as it comes; refuse a missing, doubled or foreign pool."""
    native = ["serverPool", "BR2_DATA", "BR1_DATA"]

    def findings(field, change):
        def visit(value):
            if isinstance(value, list):
                return [visit(item) for item in value]
            if not isinstance(value, dict):
                return value
            visited = {key: visit(item) for key, item in value.items()}
            for key in ("native_policy_json", "server_policy_json", "group_trace_json"):
                if isinstance(visited.get(key), str) and visited[key]:
                    visited[key] = json.dumps(visit(json.loads(visited[key])))
            if field in visited:
                assert visited[field] == native
                visited[field] = change(list(native))
            return visited

        changed = record.model_dump(mode="json")
        changed["service_result"] = visit(changed["service_result"])
        return sp2_public_record_findings(
            ServiceRunRecord.model_validate(changed),
            manifest,
            contract.configuration_plan,
            contract.service_plan,
            capacity=capacity,
        )

    refused = ("client_evidence_incomplete_or_conflicting",)
    for field in ("pool_names", "inventory"):
        assert findings(field, sorted) == ()
        assert findings(field, lambda names: names[:-1]) == refused
        assert findings(field, lambda names: [*names[:-1], names[0]]) == refused
        assert findings(field, lambda names: [*names, names[0]]) == refused
        assert findings(field, lambda names: [*names[:-1], "OTHER"]) == refused
        assert findings(field, lambda names: [*names[:-1], None]) == refused
        assert findings(field, lambda names: ",".join(names)) == refused


def _assert_every_lease_row_is_planned(record, contract, manifest, capacity):
    """Each table may hold only its own planned clients, each one once."""

    def findings(change):
        changed = record.model_dump(mode="json")
        touched = 0
        for row in changed["service_result"]["verification_results"]:
            text = row["observed"].get("group_trace_json")
            if not text:
                continue
            frames = json.loads(text)
            first = frames[0]["lease_snapshot"]
            tables = {
                scan["pool_name"]: [
                    entry["row"] for entry in scan["entries"] if entry.get("row")
                ]
                for scan in (first, *first["competing"])
            }
            touched += bool(change(first["pool_name"], tables))
            digests = {
                scan["pool_name"]: hashlib.sha256(
                    json.dumps(
                        scan["entries"], sort_keys=True, separators=(",", ":")
                    ).encode("utf-8")
                ).hexdigest()
                for scan in (first, *first["competing"])
            }
            for frame in frames[1:]:
                snapshot = frame["lease_snapshot"]
                for scan in (snapshot, *snapshot["competing"]):
                    if "entries_sha256" in scan:
                        scan["entries_sha256"] = digests[scan["pool_name"]]
            row["observed"]["group_trace_json"] = json.dumps(frames)
        return touched, sp2_public_record_findings(
            ServiceRunRecord.model_validate(changed),
            manifest,
            contract.configuration_plan,
            contract.service_plan,
            capacity=capacity,
        )

    def replace_in(owner, target, make):
        def change(leader, tables):
            if leader != owner or not tables[target]:
                return False
            tables[target][0].update(make(tables))
            return True

        return change

    keys = ("ipAddress", "macAddress", "port")

    def copy_of(pool, *names):
        return lambda tables: {key: tables[pool][0][key] for key in names}

    def fixed(**values):
        return lambda tables: values

    def exchange(leader, tables):
        """Show two planned clients of another pool with exchanged addresses."""
        if leader != "BR1_DATA":
            return False
        first, second = tables["serverPool"][:2]
        first["ipAddress"], second["ipAddress"] = (
            second["ipAddress"],
            first["ipAddress"],
        )
        return True

    assert findings(lambda leader, tables: True) == (3, ())
    # A client of another pool may still settle after this group was read.
    assert findings(exchange) == (1, ())
    refused = (1, ("client_evidence_incomplete_or_conflicting",))
    for change in (
        # The same lease in two competing tables.
        replace_in("BR1_DATA", "serverPool", copy_of("BR2_DATA", *keys)),
        # One address or one client in two competing tables.
        replace_in("BR1_DATA", "serverPool", copy_of("BR2_DATA", "ipAddress")),
        replace_in("BR1_DATA", "serverPool", copy_of("BR2_DATA", "macAddress")),
        # An address, a client or a port that the plan does not hold.
        replace_in("BR1_DATA", "serverPool", fixed(ipAddress="192.0.2.123")),
        replace_in("BR1_DATA", "serverPool", fixed(macAddress="00D0.0000.FFFE")),
        replace_in("BR1_DATA", "serverPool", fixed(port="FastEthernet9")),
    ):
        assert findings(change) == refused


def _assert_clients_may_settle_at_different_samples(
    record, contract, manifest, capacity
):
    """Two clients exchange addresses after the sample where the rest are stable."""
    changed = record.model_dump(mode="json")
    rows = changed["service_result"]["verification_results"]
    [leader] = [
        row
        for row in rows
        if row["observed"].get("group_trace_json")
        and row["observed"]["effective_pool_name"] == "BR1_DATA"
    ]
    group = [
        row
        for row in rows
        if row["observed"].get("group_trace_ref") == leader["expectation_id"]
        and row["observed"].get("client_readings_json")
    ]
    late = {
        row["observed"]["client_ipv4"]: other["observed"]["client_ipv4"]
        for row, other in (group[:2], group[1::-1])
    }
    assert len(late) == 2 and len(group) > 2
    frames = json.loads(leader["observed"]["group_trace_json"])
    early = json.loads(json.dumps(frames[0]))
    snapshot = early["lease_snapshot"]
    for entry in snapshot["entries"]:
        if entry.get("row"):
            address = entry["row"]["ipAddress"]
            entry["row"]["ipAddress"] = late.get(address, address)
    for client in snapshot["clients"]:
        client["ipv4"] = late.get(client["ipv4"], client["ipv4"])
    # The former first frame is no longer the one that later frames refer to.
    full = frames[0]["lease_snapshot"]
    for frame in frames[1:]:
        current = frame["lease_snapshot"]
        for scan, source in zip(
            (current, *current["competing"]),
            (full, *full["competing"]),
            strict=True,
        ):
            if "entries_ref" in scan:
                del scan["entries_ref"], scan["entries_sha256"]
                scan["entries"] = source["entries"]
    leader["observed"]["group_trace_json"] = json.dumps([early, *frames])
    for row in group:
        values = row["observed"]
        readings = json.loads(values["client_readings_json"])
        assert len(readings) == values["samples"] == values["stable_samples"]
        for reading in readings:
            reading["sample"] += 1
        first = {**readings[0], "sample": 1}
        first["ipv4"] = late.get(first["ipv4"], first["ipv4"])
        values["client_readings_json"] = json.dumps([first, *readings])
        values["samples"] += 1
        values["stable_samples"] += values["client_ipv4"] not in late

    def findings():
        return sp2_public_record_findings(
            ServiceRunRecord.model_validate(changed),
            manifest,
            contract.configuration_plan,
            contract.service_plan,
            capacity=capacity,
        )

    assert findings() == ()
    # A client that claims the early sample as stable contradicts its row.
    group[0]["observed"]["stable_samples"] += 1
    assert findings() == ("client_evidence_incomplete_or_conflicting",)


def _assert_starts_need_their_own_forwarding(record, contract, manifest):
    """Accept a started relayed client only with a forwarding row for it."""
    rows = [
        row
        for row in record.operational_readiness
        if row.get("phase") not in {"dhcp_recovery", "dhcp_recovery_forwarding"}
    ]
    prelease = [
        row
        for row in rows
        if row.get("kind") == "routed_forwarding"
        and row.get("phase") == "dhcp_prelease"
    ]
    starts = [
        {
            "phase": "dhcp_recovery",
            "event": "start_intent",
            "expectation_id": row["dependents"][0]["expectation_id"],
        }
        for row in prelease
    ]
    recovered = [{**row, "phase": "dhcp_recovery_forwarding"} for row in prelease]
    assert len(starts) == 2

    def matches(extra):
        return forwarding_subjects_match(
            record.model_copy(update={"operational_readiness": [*rows, *extra]}),
            contract.configuration_plan,
            contract.service_plan,
            {item.semantic_device_id: item for item in manifest.bindings},
            [
                item
                for item in contract.service_plan.actions
                if isinstance(item, ConfigureServerDhcpPool)
            ],
        )

    assert matches([])
    assert not matches(starts)
    assert not matches([*starts, recovered[0]])
    assert matches([*starts, *recovered])


@pytest.mark.parametrize(
    ("stage", "fault"),
    [
        (QualificationStage.SP2_PUBLIC_MIXED, None),
        (QualificationStage.SP2_PUBLIC_CAPACITY, None),
        (QualificationStage.SP2_PUBLIC_MIXED, "terminal"),
        (QualificationStage.SP2_PUBLIC_MIXED, "grant"),
    ],
)
def test_public_system_workflow(tmp_path, monkeypatch, stage, fault):
    """Run fixture creation, the actual MCP handler, terminal observation and cleanup."""
    require_node()
    capacity = stage is QualificationStage.SP2_PUBLIC_CAPACITY
    _reference, clients, grant = _cohort(capacity=capacity)
    if capacity:
        monkeypatch.setattr(
            service_session, "server_pt_dhcp_cohort_grants", lambda: (grant,)
        )
    contract = sp2_public_contract(BUILD, RUN_ID, capacity)
    definition = stage_definition(stage.value)
    clock = FakeClock()
    server = next(
        item.ipv4
        for item in contract.configuration_plan.actions
        if item.action_type.value == "set_endpoint_static"
        and item.device_name == SERVER
    )
    campus_factory = _InitiallyUnconfiguredL2Campus if capacity else _RelayCampus
    campus = campus_factory(
        tmp_path / "campus",
        CampusPlans(
            payload=None,
            intent_json=contract.intent_json,
            manifest=contract.manifest,
            inventory=list(contract.inventory),
            configuration_plan=contract.configuration_plan,
            service_plan=contract.service_plan,
            deployed_names={item.id: item.name for item in contract.topology.devices},
            device_count=len(contract.topology.devices),
            link_count=len(contract.topology.links),
        ),
        clock,
        dns_server=server,
        records={},
        **({"physical_links": contract.topology.links} if capacity else {}),
    )
    engine = NodeEngine(
        tmp_path,
        terminals=True,
        dhcp_default_pool="native",
        default_pool_realigns_on_address=True,
        dhcp_native_start_behavior="coupled_candidate",
        dhcp_native_max_behavior="resize_candidate",
        dhcp_mode_acquires=True,
        dhcp_retry_on_server_enable=False,
        dhcp_failure_address="169.254.31.42",
        dhcp_mode_acquire_after_evals=2,
        dhcp_client_pools=clients,
        dns_server_stub=True,
        dhcp_table_end="native",
    )
    try:
        network_names = {
            item.name
            for item in definition.fixtures
            if item.model not in {"PC-PT", "Server-PT"}
        }
        channel = _PublicChannel(
            engine, campus, clock, network_names, fault == "terminal"
        )
        monkeypatch.setattr(
            service_qualification.service_tools,
            "ImportIsolationPreflight",
            lambda _: IsolationPreflight(),
        )
        monkeypatch.setattr(
            service_qualification,
            "observe_source_tree",
            lambda _: SourceTreeIdentity(sha=SIM_SHA, tree=SIM_TREE, dirty=False),
        )
        calls = []
        call_tool = FastMCP.call_tool

        async def record_call(mcp, name, arguments):
            calls.append((name, set(arguments)))
            return await call_tool(mcp, name, arguments)

        monkeypatch.setattr(FastMCP, "call_tool", record_call)

        def terminal_runtimes(bound, inventory):
            view = _HybridView(bound, channel.switching, network_names)
            return service_qualification._native_product_runtimes(view, inventory)

        boundaries = simulated_boundaries(
            tmp_path,
            channel,
            clock=clock,
            new_run_id=lambda _now: RUN_ID,
            native_product_runtimes=terminal_runtimes,
        )
        invoke = boundaries.sp2_public_product_entry
        product_manifests = []

        def on_product(bound, manifest, run_id, capacity):
            assert manifest.semantic_hash != contract.manifest.semantic_hash
            assert manifest.environment_fingerprint.bridge_transport == "file"
            product_manifests.append(manifest)
            if fault == "grant":
                monkeypatch.setattr(
                    service_session, "server_pt_dhcp_cohort_grants", lambda: ()
                )
            channel.phase = "product"
            try:
                return invoke(bound, manifest, run_id, capacity)
            finally:
                channel.phase = "terminal"

        result = qualify_server_services(
            _request(stage),
            replace(boundaries, sp2_public_product_entry=on_product),
            experimental_capabilities=frozenset(),
        )
        record = result.record
        assert record.restoration_proven, record.model_dump()
        assert calls == [
            (
                "pt_apply_enterprise_services",
                {"intent_json", "deployment_id", "packet_tracer_version", "run_label"},
            )
        ], record.primary_failure
        product, terminal = record.measurements
        assert "entry_surface" in product.facts, record.primary_failure
        assert product.facts["entry_surface"] == "registered_mcp_product"
        assert product.facts["product_device_catalog_injected"] is False
        path = Path(product.facts["product_record_path"])
        durable = ServiceRunRecord.model_validate_json(path.read_bytes())
        [manifest] = product_manifests
        assert durable.deployment_id == manifest.deployment_id
        assert durable.manifest_hash == manifest.semantic_hash
        assert record.budget.used_operations == len(channel.calls)
        assert not engine.snapshot()["devices"]
        if fault == "grant":
            assert result.outcome is QualificationOutcome.STOPPED
            assert durable.status is ServiceRunStatus.REFUSED
            assert durable.admission.refusals[-1].step == "A7"
            assert durable.configuration_result is None
            assert durable.service_result is None
            assert not product.facts["cohort_grant_id"]
            assert not campus.helpers
            return
        assert product.conclusion is MeasurementConclusion.SUPPORTED_IN_SAMPLE, (
            record.primary_failure,
            product.causes,
            product.facts.get("product_summary", {}).get("blocked_reason"),
        )
        assert set(product.facts["clients"]) == set(clients)
        assert product.facts["cohort_grant_id"] == contract.grant_id
        assert product.facts["cohort_seal"] == contract.grant_seal
        assert len(durable.clients) == (54 if capacity else 11)
        assert {
            item.resource
            for item in record.releases
            if item.kind == "claim"
            and item.outcome == "retained_until_process_retirement"
        } == {f"claim:{name}:FastEthernet0" for name in clients}
        purposes = [item.purpose for item in record.operations]
        terminal_start = next(
            i for i, purpose in enumerate(purposes) if ":final:routers" in purpose
        )
        assert (
            purposes.index("sp2:public:bind_fixture")
            < purposes.index("sp2:public:registered_product")
            < terminal_start
            < purposes.index("read:restoration:1")
            < purposes.index("read:restoration:2")
        )
        if fault == "terminal":
            assert result.outcome is QualificationOutcome.STOPPED
            assert record.primary_failure == "sp2_public_terminal_incomplete"
            assert terminal.conclusion is MeasurementConclusion.INCONCLUSIVE
        else:
            assert result.outcome is QualificationOutcome.COMPLETED, (
                record.primary_failure
            )
            assert terminal.conclusion is MeasurementConclusion.SUPPORTED_IN_SAMPLE, (
                terminal.causes
            )
            assert set(terminal.facts["client_readings"]) == set(clients)
            _assert_starts_need_their_own_forwarding(durable, contract, manifest)
            _assert_pool_listings_are_exact(durable, contract, manifest, capacity)
            _assert_every_lease_row_is_planned(durable, contract, manifest, capacity)
            _assert_clients_may_settle_at_different_samples(
                durable, contract, manifest, capacity
            )
    finally:
        engine.close()
