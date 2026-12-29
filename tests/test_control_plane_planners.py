"""Direct checks of the protocol planners behind ControlPlaneCompiler."""

from __future__ import annotations

import hashlib
import ipaddress

import pytest

from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigurationIssueCode,
    ConfigurationPhase,
    ConfigureTrunk,
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.domain.enterprise.models.control_plane import (
    ControlPlaneCapabilityDimension,
    ControlPlaneVerificationKind,
    DynamicRoutingProtocol,
    EtherChannelIntent,
    FirstHopRedundancyIntent,
    LinkFailureScenarioIntent,
    StpMode,
)
from packet_tracer_mcp.domain.enterprise.models.link_performance import (
    TrafficFlowIntent,
)
from packet_tracer_mcp.domain.enterprise.models.verification import PrerequisiteKind
from packet_tracer_mcp.domain.enterprise.services.control_plane_compiler import (
    ControlPlaneCompiler,
)
from packet_tracer_mcp.domain.enterprise.services.control_plane_etherchannel import (
    plan_etherchannels,
)
from packet_tracer_mcp.domain.enterprise.services.control_plane_failures import (
    plan_link_failures,
)
from packet_tracer_mcp.domain.enterprise.services.control_plane_hsrp import (
    plan_first_hop_redundancy,
)
from packet_tracer_mcp.domain.enterprise.services.control_plane_planning import (
    PlanningRecord,
    PlanningSources,
    allocate_numbers,
    path_exists,
)
from packet_tracer_mcp.domain.enterprise.services.control_plane_rip import (
    classful_network,
    route_for_destination,
    route_for_network,
)
from packet_tracer_mcp.domain.enterprise.services.control_plane_routing import (
    plan_dynamic_routing,
)
from packet_tracer_mcp.domain.enterprise.services.control_plane_stp import (
    plan_spanning_tree,
)
from packet_tracer_mcp.domain.enterprise.services.failure_domain_analyzer import (
    build_failure_domain_catalog,
)
from tests.test_enterprise_control_plane import _fixture
from tests.test_typed_ripv2_control_plane import _university_fixture

Code = ConfigurationIssueCode
Dimension = ControlPlaneCapabilityDimension
Kind = ControlPlaneVerificationKind


def _reference():
    """Return the reference intent with indexed sources and an empty record."""
    intent, topology, configuration, _ = _fixture()
    sources = PlanningSources.from_plans(topology, configuration)
    return intent, sources, PlanningRecord()


def _codes(record: PlanningRecord) -> list[ConfigurationIssueCode]:
    return [issue.code for issue in record.issues]


def _rip_sites():
    """Return the RIP reference with one site per router and a remote host."""
    intent, topology, configuration, _ = _university_fixture()
    for device, site_id in zip(topology.devices, ("a", "b", "c"), strict=True):
        device.site_id = site_id
    intent.routing_domains[0].site_id = ""
    lan = next(
        action
        for action in configuration.actions
        if action.device_id == "r3" and action.segment_id != "transit-r2-r3"
    )
    network = ipaddress.ip_interface(f"{lan.ipv4}/{lan.prefix}").network
    configuration.actions.append(
        SetEndpointStaticAddress(
            id="cfg/endpoint/host",
            phase=ConfigurationPhase.ENDPOINT_ADDRESSING,
            device_id="r3",
            device_name="host",
            site_id="c",
            interface="FastEthernet0",
            ipv4=str(network[3]),
            netmask=str(network.netmask),
            gateway=lan.ipv4,
            segment_id=lan.segment_id,
        )
    )
    return intent, PlanningSources.from_plans(topology, configuration), network


# ----------------------------------------------------------- whole-plan identity


@pytest.mark.parametrize(
    ("fixture", "semantic_hash", "identity_digest"),
    [
        (
            _fixture,
            "65e933b3fc2bb1c65ce8341b17aa3098608c1068f555b6339a4b054c362199ec",
            "6b42ab5b946b38a88c7889df934a5e74cfc903e05c3867ba437bb076a06cb3db",
        ),
        (
            _university_fixture,
            "b965ca51bdb8d6a10ef6737dab35213786058a87ec6efb56acfd63dfaeb5c824",
            "6ee84a374f1997b3908d2bf5aec5275c325e06fd9258d61970a0bb12d7aae02d",
        ),
    ],
)
def test_compiled_identity_matches_the_compiler_before_extraction(
    monkeypatch, fixture, semantic_hash, identity_digest
):
    """Both values were computed by the single-class compiler at dd11abe6.

    The second digest covers IDs in emission order, which the canonical sort
    of the finished plan would otherwise hide.
    """
    emitted: list[str] = []
    original = ControlPlaneCompiler._result

    def capture(plan, actions, expectations, scenarios, *rest):
        emitted.extend(item.id for item in (*actions, *expectations, *scenarios))
        return original(plan, actions, expectations, scenarios, *rest)

    monkeypatch.setattr(ControlPlaneCompiler, "_result", staticmethod(capture))
    intent, topology, configuration, capabilities = fixture()

    result = ControlPlaneCompiler().compile(
        intent, topology, configuration, capabilities=capabilities
    )

    assert result.semantic_hash == semantic_hash
    assert hashlib.sha256("\n".join(emitted).encode()).hexdigest() == identity_digest


@pytest.mark.parametrize("items", ["failure_domains", "traffic_flows"])
def test_iterators_cannot_fill_an_initially_empty_capability_catalog(items):
    """Select the fallback before consuming any caller-provided iterable."""
    intent, topology, configuration, profiles = _fixture()
    compiler = ControlPlaneCompiler()
    original = compiler.compile(intent, topology, configuration, capabilities={})
    assert original.is_valid and original.issues
    empty = {}

    def late_evidence():
        empty.update(profiles)
        yield from ()

    compiled = compiler.compile(
        intent, topology, configuration, capabilities=empty, **{items: late_evidence()}
    )
    assert empty == profiles
    assert compiled == original


def test_emitted_actions_do_not_share_mutable_state():
    """Changing one emitted action must not reach its siblings."""
    intent, sources, record = _reference()
    intent.stp_domains[0].mode = StpMode.MST
    first, second = plan_spanning_tree(intent, sources, record).actions[:2]
    before = second.model_dump()

    first.mst_instances[1].append(999)
    first.vlan_ids.append(999)

    assert second.model_dump() == before


# --------------------------------------------------------------- shared planning


def test_number_allocation_honors_explicit_values_then_fills_by_id():
    """Explicit numbers stay fixed and gaps fill in ID order."""
    record = PlanningRecord()

    allocated = allocate_numbers(
        [("c", None), ("b", 1), ("a", None)], 1, 3, Code.DEPENDENCY_CYCLE, record
    )

    assert allocated == {"b": 1, "a": 2, "c": 3}
    assert not record.issues


def test_number_allocation_refuses_conflicts_and_exhaustion():
    """A taken number or an empty range allocates nothing."""
    record = PlanningRecord()

    allocated = allocate_numbers(
        [("a", 1), ("b", 1), ("c", None)], 1, 1, Code.DEPENDENCY_CYCLE, record
    )

    assert allocated == {"a": 1}
    assert [issue.subject for issue in record.issues] == ["b", "c"]


def test_path_exists_needs_connected_edges():
    """Edges are undirected and separate components stay separate."""
    assert path_exists("a", "c", [("b", "a"), ("b", "c")])
    assert not path_exists("a", "d", [("a", "b"), ("c", "d")])


def test_latest_foundation_binding_replaces_the_earlier_hash():
    """One source identity keeps only its most recent binding."""
    record = PlanningRecord()
    record.require("endpoint_address", "cfg/1", "hash")
    record.require("endpoint_address", "cfg/1")

    (foundation,) = record.foundations.values()
    assert foundation.id == "foundation/endpoint_address/cfg/1"
    assert foundation.source_hash == ""


def test_sources_resolve_legacy_link_names_and_leave_unknown_ends_empty():
    """A legacy name resolves; an unknown one is never guessed."""
    _, sources, _ = _reference()
    link = sources.links["sw-member-a"].model_copy(
        update={"device_a_id": "", "device_b_id": "", "device_b": "ghost"}
    )

    assert sources.link_devices(link) == ("sw1", "")


# ----------------------------------------------------------------- spanning tree


def test_stp_failover_is_expected_only_with_an_alternate_link():
    """Removing the redundant link removes the failover claim."""
    intent, sources, record = _reference()
    plan = plan_spanning_tree(intent, sources, record)
    failover = [
        item.source_link_id
        for item in plan.expectations
        if item.kind is Kind.LINK_FAILURE_CONVERGENCE
    ]
    assert failover == ["sw-member-a", "sw-member-b"]

    sources.topology.links = [
        link for link in sources.topology.links if link.id != "sw-member-b"
    ]
    plan = plan_spanning_tree(intent, sources, record)
    assert Kind.LINK_FAILURE_CONVERGENCE not in {
        item.kind for item in plan.expectations
    }
    assert not record.issues


def test_stp_overlapping_domains_and_duplicate_mst_membership_are_refused():
    """The mapping fault precedes one overlap fault per switch."""
    intent, sources, record = _reference()
    overlap = intent.stp_domains[0].model_copy(
        update={
            "id": "stp/overlap",
            "mode": StpMode.MST,
            "mst_instances": {1: [10], 2: [10, 20]},
        }
    )
    intent.stp_domains.append(overlap)

    plan_spanning_tree(intent, sources, record)

    assert _codes(record) == [
        Code.CONTROL_PLANE_MST_MAPPING_INVALID,
        Code.CONTROL_PLANE_INTENT_INVALID,
        Code.CONTROL_PLANE_INTENT_INVALID,
    ]


# ------------------------------------------------------------------ EtherChannel


def test_etherchannel_follows_only_the_stp_action_it_is_given():
    """STP reaches the bundle planner as data, per device."""
    intent, sources, record = _reference()

    plan = plan_etherchannels(intent, sources, {"sw1": "cp/stp/x"}, record)

    assert [item.depends_on for item in plan.actions] == [["cp/stp/x"], []]
    assert not record.issues


def test_refused_etherchannel_claims_neither_links_nor_foundations():
    """A refused bundle leaves its valid link free for another."""
    intent, sources, record = _reference()
    refused = EtherChannelIntent(id="ec/a", member_link_ids=["sw-member-a", "absent"])
    intent.etherchannels.insert(0, refused)

    plan = plan_etherchannels(intent, sources, {}, record)

    assert _codes(record) == [Code.CONTROL_PLANE_LINK_MISSING]
    assert {item.etherchannel_id for item in plan.actions} == {"ec/hq"}

    intent.etherchannels = [refused]
    record = PlanningRecord()
    assert not plan_etherchannels(intent, sources, {}, record).actions
    assert not record.foundations


def test_admitted_etherchannel_blocks_a_later_claim_on_its_links():
    """The first admitted bundle keeps its member links."""
    intent, sources, record = _reference()
    intent.etherchannels.append(
        intent.etherchannels[0].model_copy(update={"id": "ec/later"})
    )

    plan = plan_etherchannels(intent, sources, {}, record)

    assert _codes(record) == [Code.CONTROL_PLANE_ETHERCHANNEL_CONFLICT]
    assert {item.etherchannel_id for item in plan.actions} == {"ec/hq"}


def test_etherchannel_refuses_members_with_different_vlans():
    """One differing trunk withholds the whole bundle."""
    intent, sources, record = _reference()
    trunk = next(
        item
        for item in sources.configuration.actions
        if isinstance(item, ConfigureTrunk)
    )
    trunk.allowed_vlans = [10]

    assert not plan_etherchannels(intent, sources, {}, record).actions
    assert _codes(record) == [Code.CONTROL_PLANE_ETHERCHANNEL_CONFLICT]


# -------------------------------------------------------------------------- HSRP


def test_refused_hsrp_group_does_not_own_its_virtual_address():
    """A refused group must not block the address for a valid one."""
    intent, sources, record = _reference()
    intent.first_hop_redundancy = [
        FirstHopRedundancyIntent(
            id="hsrp/a",
            segment_id="hq-transit",
            device_ids=["r1", "r2"],
            virtual_ipv4="10.0.10.1",
        ),
        FirstHopRedundancyIntent(
            id="hsrp/b", segment_id="hq-data", device_ids=["r1", "r2"]
        ),
    ]

    plan = plan_first_hop_redundancy(intent, sources, record)

    assert _codes(record) == [Code.CONTROL_PLANE_HSRP_VIP_INVALID]
    assert {item.redundancy_id for item in plan.actions} == {"hsrp/b"}


def test_hsrp_without_the_preferred_active_makes_no_gateway_claim():
    """A missing E4 device keeps the election but not the claim."""
    intent, sources, record = _reference()
    complete = plan_first_hop_redundancy(intent, sources, record)
    assert complete.expectations[-1].required_capability is Dimension.HSRP_BEHAVIOR

    sources.devices.pop("r1")
    record = PlanningRecord()
    plan = plan_first_hop_redundancy(intent, sources, record)

    assert _codes(record) == [Code.CONTROL_PLANE_HSRP_FOUNDATION_MISSING]
    assert [item.device_id for item in plan.actions] == ["r2"]
    assert {item.required_capability for item in plan.expectations} == {
        Dimension.HSRP_STATE
    }
    assert plan.expectations[0].expected["expected_role"] == "standby"


# ----------------------------------------------------------------------- routing


@pytest.mark.parametrize("protocol", list(DynamicRoutingProtocol))
def test_every_protocol_gates_its_process_on_the_same_state_dimension(protocol):
    """Process state is one gate, whatever the protocol."""
    intent, sources, record = _reference()
    intent.routing_domains = intent.routing_domains[:1]
    intent.routing_domains[0].protocol = protocol

    plan = plan_dynamic_routing(intent, sources, record)

    process = [item for item in plan.expectations if item.kind is Kind.ROUTING_PROCESS]
    assert [item.action_id for item in process] == [item.id for item in plan.actions]
    assert {item.required_capability for item in process} == {
        Dimension.ROUTING_PROCESS_STATE
    }
    assert {item.expected["protocol"] for item in process} == {protocol.value}


def test_routing_domains_cannot_share_a_device():
    """Each shared device is reported once."""
    intent, sources, record = _reference()
    intent.routing_domains = [
        intent.routing_domains[0],
        intent.routing_domains[0].model_copy(update={"id": "routing/second"}),
    ]

    plan_dynamic_routing(intent, sources, record)

    assert _codes(record) == [Code.CONTROL_PLANE_INTENT_INVALID] * 2


@pytest.mark.parametrize(
    ("network", "expected"),
    [
        ("10.20.30.0/24", "10.0.0.0"),
        ("150.1.100.0/30", "150.1.0.0"),
        ("192.168.7.128/25", "192.168.7.0"),
        ("127.0.0.0/8", None),
        ("239.1.1.0/24", None),
    ],
)
def test_classful_statement_follows_the_address_class(network, expected):
    """Addresses outside classes A to C have no RIP statement."""
    assert classful_network(ipaddress.IPv4Network(network)) == expected


def test_route_selection_uses_containment_and_the_longest_prefix():
    """Selection never falls back to an unrelated route."""
    routes = [("wide", "10.0.0.0", 8), ("exact", "10.1.2.0", 24), ("bad", "x", 1)]

    assert route_for_destination(routes, "10.1.2.9") == "exact"
    assert route_for_destination(routes, "10.9.9.9") == "wide"
    assert route_for_destination(routes, "11.0.0.1") is None
    assert route_for_destination(routes, "not-an-address") is None
    assert route_for_network(routes, "10.1.2.0", 25) == "exact"
    assert route_for_network(routes, "10.1.0.0", 16) == "wide"
    assert route_for_network(routes, "10.1.2.1", 24) is None


def test_rip_flow_requires_the_destination_route_on_every_declared_hop():
    """A flow depends on its own prefix at the source and each hop."""
    intent, sources, network = _rip_sites()
    record = PlanningRecord()
    flow = TrafficFlowIntent(
        id="a-to-c",
        source_site_id="a",
        destination_site_id="c",
        explicit_link_ids=["transit-r1-r2"],
    )

    assert not [
        item
        for item in plan_dynamic_routing(intent, sources, record).expectations
        if item.kind is Kind.END_TO_END_REACHABILITY
    ]
    plan = plan_dynamic_routing(intent, sources, record, (flow,))

    routes = {
        item.id: item for item in plan.expectations if item.kind is Kind.ROUTE_PRESENT
    }
    behavior = plan.expectations[-1]
    prerequisites = behavior.verification_prerequisites
    assert behavior.source_traffic_flow_id == "a-to-c"
    assert behavior.expected["destination_ipv4"] == str(network[3])
    assert [item.kind for item in prerequisites] == [
        PrerequisiteKind.VERIFICATION_VERIFIED
    ] * 2
    required = [routes[item.reference_id] for item in prerequisites]
    assert [item.device_id for item in required] == ["r1", "r2"]
    assert {item.expected["network"] for item in required} == {
        str(network.network_address)
    }
    assert not record.issues


def test_rip_flow_without_a_route_or_a_single_router_is_refused():
    """An unattributable flow is an error, not a weaker claim."""
    intent, sources, _ = _rip_sites()
    record = PlanningRecord()
    flows = (
        # The destination is connected on its own router, so no route is learned.
        TrafficFlowIntent(id="1", source_site_id="c", destination_site_id="c"),
        TrafficFlowIntent(id="2", source_site_id="a", destination_site_id="none"),
    )

    plan = plan_dynamic_routing(intent, sources, record, flows)

    assert Kind.END_TO_END_REACHABILITY not in {item.kind for item in plan.expectations}
    assert [issue.subject for issue in record.issues] == ["1", "2"]
    assert "has no compiled route" in record.issues[0].message
    assert "exactly one of each" in record.issues[1].message


def test_compiler_keeps_flow_route_prerequisites_beside_applied_actions():
    """Finalization must not overwrite a semantic prerequisite."""
    intent, sources, _ = _rip_sites()
    *_, capabilities = _university_fixture()
    flow = TrafficFlowIntent(id="f", source_site_id="a", destination_site_id="c")

    result = ControlPlaneCompiler().compile(
        intent,
        sources.topology,
        sources.configuration,
        capabilities=capabilities,
        traffic_flows=(flow,),
    )

    assert result.plan is not None
    behavior = next(
        item
        for item in result.plan.verification_expectations
        if item.source_traffic_flow_id == "f"
    )
    assert [item.kind for item in behavior.verification_prerequisites] == [
        PrerequisiteKind.ACTION_APPLIED,
        PrerequisiteKind.ACTION_APPLIED,
        PrerequisiteKind.VERIFICATION_VERIFIED,
    ]


# ------------------------------------------------------------- failure scenarios


def _plan_failures(intent, sources, record, actions):
    catalog = build_failure_domain_catalog(sources.topology)
    return plan_link_failures(intent, sources, actions, catalog, record)


def test_failure_anchor_prefers_the_bundle_then_the_protocol_on_the_link():
    """Ownership falls back without inventing an anchor."""
    intent, sources, record = _reference()
    stp = plan_spanning_tree(intent, sources, record).actions
    bundles = plan_etherchannels(intent, sources, {}, record).actions

    with_bundle = _plan_failures(intent, sources, record, [*stp, *bundles])
    with_stp = _plan_failures(intent, sources, record, stp)
    without_owner = _plan_failures(intent, sources, record, [])

    assert [
        plan.expectations[0].required_capability
        for plan in (with_bundle, with_stp, without_owner)
    ] == [
        Dimension.ETHERCHANNEL_FAILOVER,
        Dimension.STP_FAILOVER,
        Dimension.LINK_FAILURE_CONTROL,
    ]
    assert with_bundle.expectations[0].action_id == min(item.id for item in bundles)
    assert without_owner.expectations[0].depends_on == []


def test_routing_owns_a_failure_before_hsrp_on_the_same_devices():
    """Precedence does not depend on action order."""
    intent, sources, record = _reference()
    spare = sources.links["hq-transit"].model_copy(update={"id": "spare"})
    sources.links["spare"] = spare
    intent.failure_scenarios = [
        LinkFailureScenarioIntent(
            id="failure/transit",
            link_id="hq-transit",
            probe_source_device_id="pc1",
            probe_destination_device_id="r2",
            expected_surviving_link_ids=["spare"],
        )
    ]
    hsrp = plan_first_hop_redundancy(intent, sources, record).actions
    routing = plan_dynamic_routing(intent, sources, record).actions

    owned_by_routing = _plan_failures(intent, sources, record, [*hsrp, *routing])
    owned_by_hsrp = _plan_failures(intent, sources, record, hsrp)

    assert (
        owned_by_routing.expectations[0].required_capability
        is Dimension.ROUTING_FAILOVER
    )
    assert owned_by_hsrp.expectations[0].required_capability is Dimension.HSRP_FAILOVER


def test_restoration_depends_on_the_injected_failure():
    """Recovery cannot be verified before the fault."""
    intent, sources, record = _reference()

    plan = _plan_failures(intent, sources, record, [])

    failure, restore = plan.expectations
    assert restore.kind is Kind.RESTORE_RECOVERY
    assert restore.depends_on == [failure.id]
    assert plan.scenarios[0].verification_expectation_ids == [failure.id, restore.id]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"link_id": "absent"}, Code.CONTROL_PLANE_LINK_MISSING),
        ({"restore_required": False}, Code.CONTROL_PLANE_FAILURE_RESTORE_REQUIRED),
        (
            {"expected_surviving_link_ids": ["absent"]},
            Code.CONTROL_PLANE_LINK_MISSING,
        ),
        ({"probe_source_device_id": "absent"}, Code.CONTROL_PLANE_INTENT_INVALID),
        (
            {"probe_destination_device_id": "sw1"},
            Code.CONTROL_PLANE_FAILURE_PROBE_MISSING,
        ),
        (
            {"expected_surviving_link_ids": ["sw-member-a", "sw-member-b"]},
            Code.CONTROL_PLANE_INTENT_INVALID,
        ),
        (
            {"expected_surviving_link_ids": ["hq-transit"]},
            Code.CONTROL_PLANE_INTENT_INVALID,
        ),
        (
            {"link_id": "absent", "restore_required": False},
            Code.CONTROL_PLANE_LINK_MISSING,
        ),
    ],
)
def test_refused_failure_reports_one_fault_and_binds_nothing(change, code):
    """Admission stops at the first fault in its fixed order."""
    intent, sources, record = _reference()
    intent.failure_scenarios = [intent.failure_scenarios[0].model_copy(update=change)]

    plan = _plan_failures(intent, sources, record, [])

    assert _codes(record) == [code]
    assert not plan.scenarios
    assert not plan.expectations
    assert not record.foundations
