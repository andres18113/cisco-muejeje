"""The positive Voice qualifier's collaborators, each through its direct inputs.

The end-to-end contracts stay in ``test_positive_voice_slice`` and the causal
window suites.  These tests hold the separated responsibilities on their own:
what the plan emits, which experiments are refused, how the foundation is read
and awaited, and what a phone's reads are allowed to claim.
"""

from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError
from pathlib import Path
from types import SimpleNamespace

import pytest

from packet_tracer_mcp.application.use_cases import (
    positive_voice_evidence,
    positive_voice_experiment,
    positive_voice_foundation,
    positive_voice_phones,
    positive_voice_plan,
    positive_voice_readbacks,
    positive_voice_stp,
    qualify_positive_voice_slice,
)
from packet_tracer_mcp.application.use_cases.positive_voice_evidence import (
    CONTRADICTED,
    GATE_TIMEOUT,
    NO,
    NOT_REGISTERED,
    REGISTERED,
    UNOBSERVABLE,
    VERIFIED,
    YES,
    LifecycleJournal,
    flag_status,
    flag_value_status,
    worst_status,
)
from packet_tracer_mcp.application.use_cases.positive_voice_experiment import (
    VoiceExperiment,
    access_vlan_mapping,
)
from packet_tracer_mcp.application.use_cases.positive_voice_foundation import (
    FoundationObserver,
    PositiveVoiceFoundation,
    bootstrap_foundation_status,
    network_foundation_status,
    pre_control_contrast_status,
    shared_foundation_failures,
    shared_foundation_status,
)
from packet_tracer_mcp.application.use_cases.positive_voice_phones import (
    AccessPortReadback,
    PhoneAcquisition,
    PhoneDhcpTrigger,
    edge_voice_svi_observation,
    phone_dhcp_lifecycle_evidence,
    phone_outcome,
    pre_retrigger_endpoint_state,
)
from packet_tracer_mcp.application.use_cases.positive_voice_plan import (
    DATA_VLAN_ID,
    PHONE_ADDRESSING_INTERFACE,
    VOICE_VLAN_ID,
    VoiceSlicePlan,
)
from packet_tracer_mcp.application.use_cases.positive_voice_stp import WaitBound
from tests.test_positive_voice_slice import (
    _CallControl,
    _Configuration,
    _empty_workspace,
    _Physical,
    _run,
)

COLLABORATORS = (
    positive_voice_evidence,
    positive_voice_experiment,
    positive_voice_foundation,
    positive_voice_phones,
    positive_voice_plan,
    positive_voice_readbacks,
    positive_voice_stp,
)
DATA_PAIR = (DATA_VLAN_ID, DATA_VLAN_ID)
MIXED_PAIR = (DATA_VLAN_ID, VOICE_VLAN_ID)
VOICE_PAIR = (VOICE_VLAN_ID, VOICE_VLAN_ID)
PORTS = ("FastEthernet0/1", "FastEthernet0/2")


def _plan(**overrides) -> VoiceSlicePlan:
    fields = {
        "token": "test01",
        "router_model": "2811",
        "switch_model": "3560-24PS",
        "phone_model": "7960",
        "phone_access_vlans": DATA_PAIR,
    }
    return VoiceSlicePlan(**{**fields, **overrides})


# --- Compatibility and boundaries -------------------------------------------


def test_every_published_name_is_the_collaborators_own_object():
    """Check that every published name is the collaborators own object."""
    published = qualify_positive_voice_slice.__all__

    assert len(set(published)) == len(published)
    for name in published:
        value = getattr(qualify_positive_voice_slice, name)
        for module in COLLABORATORS:
            if name in vars(module):
                assert vars(module)[name] is value, (module.__name__, name)


@pytest.mark.parametrize("module", COLLABORATORS, ids=lambda item: item.__name__)
def test_collaborators_never_reach_back_or_perform_an_effect(module):
    """Check that collaborators never reach back or perform an effect."""
    source = Path(module.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    imported = {
        node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    }
    called = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }

    assert not any("qualify_positive_voice_slice" in name for name in imported)
    assert not called & {
        "apply_actions",
        "configure_endpoint_dhcp",
        "set_endpoint_dhcp_client_state",
        "ensure_device",
        "ensure_link",
        "remove_device",
        "set_simulation_mode",
    }
    # The guard the qualifier's own file already carries, for what left it.
    assert ".pkt" not in source
    assert "save" not in source.lower()


# --- Plan -------------------------------------------------------------------


def test_the_network_batch_keeps_its_order_and_signals_voice_by_default():
    """Check that the network batch keeps its order and signals voice by default."""
    actions = _plan(phone_access_vlans=MIXED_PAIR).configuration_actions()

    assert [item.id for item in actions] == [
        "voiceab/vlan/data",
        "voiceab/vlan/voice",
        "voiceab/trunk/uplink",
        "voiceab/access/1",
        "voiceab/access/2",
        "voiceab/sub/data",
        "voiceab/sub/voice",
        "voiceab/pool/voice",
    ]
    assert [
        (item.interface, item.data_vlan_id, item.voice_vlan_id) for item in actions[3:5]
    ] == [
        (PORTS[0], DATA_VLAN_ID, VOICE_VLAN_ID),
        (PORTS[1], VOICE_VLAN_ID, VOICE_VLAN_ID),
    ]


def test_a_withheld_voice_vlan_reaches_only_the_ports_later_named():
    """Check that a withheld voice VLAN reaches only the ports later named."""
    plan = _plan(voice_vlan_withheld=True)
    initial = [item for item in plan.configuration_actions() if "access" in item.id]

    assert [item.voice_vlan_id for item in initial] == [None, None]
    signalled = plan.voice_signal_actions((PORTS[1],))
    assert [(item.id, item.interface, item.voice_vlan_id) for item in signalled] == [
        ("voiceab/access/voice/2", PORTS[1], VOICE_VLAN_ID)
    ]
    assert [item.id for item in plan.voice_signal_actions(PORTS)] == [
        "voiceab/access/voice/1",
        "voiceab/access/voice/2",
    ]
    assert plan.voice_signal_actions(("FastEthernet0/9",)) == []


@pytest.mark.parametrize(("unprepared", "prepared"), [(1, 2), (2, 1)])
def test_the_unprepared_phone_has_no_early_access_action(unprepared, prepared):
    """Check that the unprepared phone has no early access action."""
    actions = _plan(
        voice_vlan_withheld=True, unprepared_phone=unprepared
    ).configuration_actions()

    assert [item.id for item in actions if "access" in item.id] == [
        f"voiceab/access/{prepared}"
    ]


def test_the_voice_batch_binds_each_phone_the_expectations_later_name():
    """Check that the voice batch binds each phone the expectations later name."""
    plan = _plan()
    actions = plan.call_control_actions()
    expectations = plan.registration_expectations()

    assert [item.id for item in actions] == [
        "voiceab/option150",
        "voiceab/cme/source",
        "voiceab/cme/enable",
        "voiceab/cme/ext/3101",
        "voiceab/cme/ext/3102",
        "voiceab/cme/bind/3101",
        "voiceab/cme/bind/3102",
        "voiceab/cme/cnf",
    ]
    phones = [item.name for item in plan.phones()]
    assert phones == ["MCP-VOICEAB-test01_P1", "MCP-VOICEAB-test01_P2"]
    assert [item.physical_device_name for item in actions[5:7]] == phones
    assert [item.endpoint_device_name for item in expectations] == phones
    assert [item.action_id for item in expectations] == [
        item.id for item in actions[5:7]
    ]
    assert {item.endpoint_interface for item in expectations} == {
        PHONE_ADDRESSING_INTERFACE
    }


def test_edge_actions_change_portfast_alone_on_exactly_the_named_ports():
    """Check that edge actions change portfast alone on exactly the named ports."""
    (action,) = _plan().edge_port_actions((PORTS[1],))

    assert (action.interface, action.portfast, action.bpduguard) == (
        PORTS[1],
        True,
        False,
    )


def test_the_uplink_is_planned_before_every_phone_link():
    """Check that the uplink is planned before every phone link."""
    links = _plan().links()

    assert [(item.device_b, item.port_a) for item in links] == [
        ("MCP-VOICEAB-test01_SW", "FastEthernet0/0"),
        ("MCP-VOICEAB-test01_P1", PORTS[0]),
        ("MCP-VOICEAB-test01_P2", PORTS[1]),
    ]


def test_a_phone_beyond_the_planned_extensions_gets_none():
    """Check that a phone beyond the planned extensions gets none."""
    plan = _plan(phone_access_vlans=(DATA_VLAN_ID,) * 3)

    assert [plan.extension(position) for position in (1, 2, 3)] == [
        "3101",
        "3102",
        "",
    ]
    assert len(plan.registration_expectations()) == 3


# --- Experiment selection ---------------------------------------------------


@pytest.mark.parametrize(
    ("vlans", "flags", "name", "withheld", "unprepared"),
    [
        (DATA_PAIR, {}, "UNIFORM_BASELINE", False, None),
        (MIXED_PAIR, {}, "PAIRED_ACCESS_VLAN", False, None),
        (
            MIXED_PAIR,
            {"fwd_gated_fresh_dhcp": True},
            "PAIRED_ACCESS_VLAN_FWD_GATED",
            False,
            None,
        ),
        (
            DATA_PAIR,
            {"trunk_before_voice_vlan": True},
            "TRUNK_FORWARDING_BEFORE_VOICE",
            True,
            None,
        ),
        (
            DATA_PAIR,
            {
                "access_preparation_before_voice_vlan": True,
                "access_preparation_roles_reversed": True,
            },
            "DATA_ACCESS_PREPARATION_BEFORE_VOICE",
            True,
            2,
        ),
    ],
)
def test_a_selection_names_itself_and_what_it_withholds(
    vlans, flags, name, withheld, unprepared
):
    """Check that a selection names itself and what it withholds."""
    experiment = VoiceExperiment(phone_access_vlans=vlans, **flags)

    assert experiment.name == name
    assert experiment.voice_vlan_withheld is withheld
    assert experiment.unprepared_phone == unprepared


def test_reversed_roles_swap_which_port_is_the_control():
    """Check that reversed roles swap which port is the control."""
    normal = VoiceExperiment(DATA_PAIR, bootstrap_before_voice_vlan=True)
    reversed_ = VoiceExperiment(
        DATA_PAIR, bootstrap_before_voice_vlan=True, bootstrap_roles_reversed=True
    )

    assert normal.control_and_intervention(PORTS) == PORTS
    assert reversed_.control_and_intervention(PORTS) == PORTS[::-1]


@pytest.mark.parametrize(
    ("vlans", "flags", "message"),
    [
        (
            MIXED_PAIR,
            {"fwd_gated_fresh_dhcp": True, "phone_dhcp_lifecycle": True},
            "separate modes",
        ),
        (DATA_PAIR, {"trunk_roles_reversed": True}, "reversed trunk roles"),
        (
            DATA_PAIR,
            {"trunk_before_voice_vlan": True, "bootstrap_before_voice_vlan": True},
            "cannot be combined",
        ),
        (DATA_PAIR, {"edge_before_voice_vlan": True}, "control-plane runtime"),
        (MIXED_PAIR, {"trunk_before_voice_vlan": True}, "share the data access VLAN"),
        (DATA_PAIR, {"fwd_gated_fresh_dhcp": True}, "paired mapping"),
        (MIXED_PAIR, {"phone_svi_dhcp_retrigger": True}, "symmetric access 930"),
        (
            MIXED_PAIR,
            {"fwd_gated_fresh_dhcp": True, "edge_portfast": True},
            "one causal variable per run",
        ),
    ],
)
def test_a_selection_that_answers_no_single_question_is_refused(vlans, flags, message):
    """Check that a selection that answers no single question is refused."""
    with pytest.raises(ValueError, match=message):
        VoiceExperiment(phone_access_vlans=vlans, **flags)


def test_the_access_mapping_refuses_a_wrong_count_and_an_unknown_vlan():
    """Check that the access mapping refuses a wrong count and an unknown VLAN."""
    assert access_vlan_mapping(3, None) == (DATA_VLAN_ID,) * 3
    with pytest.raises(ValueError, match="got 1 for 2 phones"):
        access_vlan_mapping(2, (DATA_VLAN_ID,))
    with pytest.raises(ValueError, match="Access VLAN 20 does not exist"):
        access_vlan_mapping(2, (DATA_VLAN_ID, 20))


# --- Foundation -------------------------------------------------------------


def _trunk(**overrides) -> SimpleNamespace:
    fields = {
        "executed": True,
        "fresh_output_observed": True,
        "output_complete": True,
        "device_identity_provenance": "confirmed_unique",
        "interface": "Gig0/1",
        "status": "trunking",
        "native_vlan": 1,
        "allowed_vlans": (930, 931),
        "active_vlans": (930, 931),
        "forwarding_vlans": (930, 931),
        "failure_reason": "",
    }
    return SimpleNamespace(**{**fields, **overrides})


def _pool(**overrides) -> SimpleNamespace:
    fields = {
        "fresh_evidence": True,
        "output_complete": True,
        "identity_confirmed": True,
        "pool_present": True,
        "requested_range_covered": True,
        "available_addresses": 240,
        "requested_pool_name": "VOICEAB_VOICE",
    }
    return SimpleNamespace(**{**fields, **overrides})


class _Foundation:
    """Scripted read surfaces; the last answer of each script repeats."""

    def __init__(self, trunks=None, pools=None, table=None):
        self._trunks = list(trunks or [_trunk()])
        self._pools = list(pools or [_pool()])
        self._table = table or {
            "executed": True,
            "fresh_output_observed": True,
            "output_complete": True,
            "ephones": [],
        }
        self.reads: list[str] = []

    @staticmethod
    def _next(script):
        answer = script.pop(0) if len(script) > 1 else script[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    def read_trunk(self, device_name, interface):
        self.reads.append(f"trunk:{device_name}")
        return self._next(self._trunks)

    def read_interface_addresses(self, device_name):
        self.reads.append(f"addresses:{device_name}")
        return [
            SimpleNamespace(
                interface="Fa0/0.930",
                ip_address="10.93.0.1",
                status="up",
                protocol="up",
            )
        ]

    def read_dhcp_pool(self, device_name, pool_name, lease_start, lease_end):
        self.reads.append(f"pool:{device_name}")
        return self._next(self._pools)

    def inspect_call_control(self, device_name):
        self.reads.append(f"table:{device_name}")
        return self._table


class _Clock:
    def __init__(self):
        self.now = 50.0
        self.sleeps: list[float] = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


def _observer(runtime, clock=None, timeout=5.0) -> FoundationObserver:
    clock = clock or _Clock()
    return FoundationObserver(
        configuration=runtime,
        call_control=runtime,
        switch_name="SW",
        router_name="R",
        bound=WaitBound(
            timeout_seconds=timeout,
            interval_seconds=2.0,
            clock=clock,
            sleeper=clock.sleep,
        ),
    )


def test_a_runtime_without_the_surfaces_is_unread_and_not_an_error():
    """Check that a runtime without the surfaces is unread and not an error."""
    journal, errors = LifecycleJournal(), []

    foundation = _observer(object()).read(journal, errors, "PRE_")

    assert errors == []
    assert foundation == PositiveVoiceFoundation()
    assert [item.name for item in journal.frozen()] == [
        "PRE_SWITCH_TRUNK_OBSERVED",
        "PRE_ROUTER_VOICE_SUBINTERFACE_OBSERVED",
        "PRE_DHCP_POOL_OBSERVED",
        "PRE_CALL_CONTROL_TABLE_OBSERVED",
    ]
    assert not any(item.observed for item in journal.frozen())


def test_a_surface_that_raises_is_an_error_and_still_no_reading():
    """Check that a surface that raises is an error and still no reading."""
    runtime = _Foundation(trunks=[RuntimeError("pager stuck")])
    errors: list[str] = []

    foundation = _observer(runtime).read(LifecycleJournal(), errors)

    assert errors == ["switch_trunk_unreadable: pager stuck"]
    assert foundation.trunk_operational == UNOBSERVABLE
    assert foundation.dhcp_pool_existence == VERIFIED
    assert runtime.reads == ["trunk:SW", "addresses:R", "pool:R", "table:R"]


def test_a_non_authoritative_trunk_keeps_its_values_but_judges_nothing():
    """Check that a non authoritative trunk keeps its values but judges nothing."""
    runtime = _Foundation(trunks=[_trunk(output_complete=False)])

    foundation = _observer(runtime).read(LifecycleJournal(), [])

    assert foundation.trunk_forwarding_vlans == (930, 931)
    assert foundation.trunk_forwarding_voice == UNOBSERVABLE
    assert shared_foundation_status(foundation) == UNOBSERVABLE


def test_the_shared_wait_opens_on_one_wholly_verified_sample():
    """Check that the shared wait opens on one wholly verified sample."""
    clock = _Clock()
    not_forwarding = _trunk(forwarding_vlans=(931,))
    runtime = _Foundation(trunks=[not_forwarding, not_forwarding, _trunk()])

    foundation, wait = _observer(runtime, clock).await_shared(LifecycleJournal(), [])

    assert shared_foundation_status(foundation) == VERIFIED
    assert (wait.status, wait.samples, wait.first_verified_ms) == (VERIFIED, 3, 4000)
    # Two identical samples collapse into one transition.
    assert [item.sample for item in wait.transitions] == [1, 3]
    assert wait.trunk_forwarding_transition == "NOT_FORWARDING -> FORWARDING"
    assert clock.sleeps == [2.0, 2.0]


def test_the_shared_wait_never_adds_up_two_half_good_samples():
    # Each dimension is VERIFIED once, never both in the same sample.
    """Check that the shared wait never adds up two half good samples."""
    runtime = _Foundation(
        trunks=[_trunk(), _trunk(forwarding_vlans=(931,))],
        pools=[_pool(available_addresses=0), _pool()],
    )
    clock = _Clock()

    foundation, wait = _observer(runtime, clock).await_shared(LifecycleJournal(), [])

    assert wait.status == GATE_TIMEOUT
    assert wait.first_verified_ms is None
    assert shared_foundation_failures(foundation) == ("trunk_forwarding_voice",)
    assert wait.terminal_failure_dimensions == ("trunk_forwarding_voice",)
    assert wait.terminal_failure_reason == "trunk_forwarding_voice"
    # The last sleep is cut to the deadline instead of overrunning it.
    assert clock.sleeps == [2.0, 2.0, 1.0]
    assert wait.duration_ms == 5000


def test_the_bootstrap_wait_ignores_forwarding_and_needs_the_call_control():
    """Check that the bootstrap wait ignores forwarding and needs the call control."""
    not_forwarding = _trunk(forwarding_vlans=())
    ready = _observer(_Foundation(trunks=[not_forwarding]))
    absent = _observer(
        _Foundation(trunks=[not_forwarding], table={"executed": True}), timeout=0.0
    )

    foundation, wait = ready.await_bootstrap(LifecycleJournal(), [])
    assert bootstrap_foundation_status(foundation) == wait.status == VERIFIED
    assert wait.terminal_failure_dimensions == ()

    foundation, wait = absent.await_bootstrap(LifecycleJournal(), [])
    assert network_foundation_status(foundation) == VERIFIED
    assert (wait.status, wait.samples) == (GATE_TIMEOUT, 1)
    assert wait.terminal_failure_dimensions == ("call_control_table",)


@pytest.mark.parametrize(
    ("forwarding", "expected"),
    [((931,), VERIFIED), ((930, 931), CONTRADICTED), (None, UNOBSERVABLE)],
)
def test_the_control_contrast_needs_a_read_trunk_that_does_not_forward(
    forwarding, expected
):
    """Check that the control contrast needs a read trunk that does not forward."""
    runtime = _Foundation(trunks=[_trunk(forwarding_vlans=forwarding)])

    foundation = _observer(runtime).read(LifecycleJournal(), [])

    assert pre_control_contrast_status(foundation) == expected


# --- Phone evidence ---------------------------------------------------------


def _svi(**overrides) -> SimpleNamespace:
    fields = {
        "present": True,
        "address_channel": True,
        "dhcp_enabled": True,
        "ipv4": "",
    }
    return SimpleNamespace(**{**fields, **overrides})


def test_only_a_complete_unaddressed_enabled_svi_authorizes_the_retrigger():
    """Check that only a complete unaddressed enabled SVI authorizes the retrigger."""
    assert pre_retrigger_endpoint_state("P1", _svi()).valid is True


@pytest.mark.parametrize(
    "observation",
    [
        None,
        SimpleNamespace(),
        _svi(present=None),
        _svi(present=False),
        _svi(address_channel=None),
        _svi(dhcp_enabled=False),
        _svi(dhcp_enabled=1),
        _svi(ipv4="10.93.0.10"),
    ],
)
def test_any_missing_or_contrary_pre_fact_refuses_the_retrigger(observation):
    """Check that any missing or contrary pre fact refuses the retrigger."""
    assert pre_retrigger_endpoint_state("P1", observation).valid is False


def test_an_address_proves_its_channel_and_silence_proves_nothing():
    """Check that an address proves its channel and silence proves nothing."""
    answered = edge_voice_svi_observation(
        "M", "P1", _svi(address_channel=None, ipv4=" 10.93.0.10 ")
    )
    silent = edge_voice_svi_observation("M", "P1", _svi(address_channel=None))

    assert (answered.address_channel, answered.ipv4) == (YES, "10.93.0.10")
    assert (answered.addressed, silent.addressed) == (YES, UNOBSERVABLE)
    assert silent.address_channel == UNOBSERVABLE


def test_lifecycle_evidence_separates_an_empty_answer_from_no_answer():
    """Check that lifecycle evidence separates an empty answer from no answer."""
    empty = phone_dhcp_lifecycle_evidence("M", "P1", _svi())
    unread = phone_dhcp_lifecycle_evidence("M", "P1", None)

    assert (empty.svi_ipv4, unread.svi_ipv4) == ("NONE", UNOBSERVABLE)
    assert empty.device_ipv4 == empty.evidence_authority == UNOBSERVABLE
    assert unread.svi_dhcp_enabled == UNOBSERVABLE


def _registration(**overrides) -> SimpleNamespace:
    fields = {
        "endpoint_ipv4": "",
        "endpoint_interface_present": True,
        "endpoint_address_channel": True,
        "endpoint_dhcp_enabled": False,
        "status": "VERIFIED",
        "direct_readback": "VERIFIED",
    }
    return SimpleNamespace(**{**fields, **overrides})


@pytest.mark.parametrize(
    ("registration", "expected"),
    [
        (_registration(), REGISTERED),
        (_registration(direct_readback="UNOBSERVABLE"), NOT_REGISTERED),
        (_registration(status=""), UNOBSERVABLE),
        (None, UNOBSERVABLE),
    ],
)
def test_registration_needs_its_status_and_its_direct_readback(registration, expected):
    """Check that registration needs its status and its direct readback."""
    assert PhoneAcquisition.from_registration(registration).registration == expected


def test_an_endpoint_read_completes_registration_without_overruling_it():
    """Check that an endpoint read completes registration without overruling it."""
    registered = PhoneAcquisition.from_registration(_registration())
    completed = registered.completed_by(_svi(ipv4="10.93.0.10", present=None))

    assert completed.ipv4 == "10.93.0.10"
    # The registration surface already answered NO; the later read only fills
    # what it left unread.
    assert completed.dhcp_enabled == NO
    assert completed.svi_present is True
    assert completed.registration == REGISTERED
    assert registered.completed_by(None) == registered


def test_each_vlan_is_judged_against_what_its_own_port_was_asked():
    """Check that each VLAN is judged against what its own port was asked."""
    port = SimpleNamespace(data_vlan_id=931, voice_vlan_id=None)

    assert AccessPortReadback.of(port, 931) == AccessPortReadback(
        VERIFIED, UNOBSERVABLE
    )
    assert AccessPortReadback.of(port, 930).data_vlan == CONTRADICTED
    assert AccessPortReadback.of(None, 931) == AccessPortReadback()


def test_an_outcome_combines_reads_without_promoting_an_unread_one():
    """Check that an outcome combines reads without promoting an unread one."""
    outcome = phone_outcome(
        phone_name="P1",
        extension="3101",
        interface=PORTS[0],
        expected_access_vlan=931,
        access_port=AccessPortReadback(VERIFIED, VERIFIED),
        acquisition=PhoneAcquisition(
            ipv4="10.93.0.10", dhcp_enabled=YES, registration=REGISTERED
        ),
        trigger=PhoneDhcpTrigger(),
        stp_before=None,
        stp_after=[SimpleNamespace(vlan_id=930, interfaces=[])],
    )

    assert outcome.succeeded is True
    assert (outcome.stp_row_before, outcome.stp_row_after) == (UNOBSERVABLE, "ABSENT")
    assert outcome.arm_call_accepted == UNOBSERVABLE
    assert outcome.portfast_readback == UNOBSERVABLE


# --- Lifecycle ownership ----------------------------------------------------

_REVERSE_CREATION_ORDER = [
    "MCP-VOICEAB-test01_P2",
    "MCP-VOICEAB-test01_P1",
    "MCP-VOICEAB-test01_SW",
    "MCP-VOICEAB-test01_R",
]


class _UnusableBindings(_Configuration):
    """Answer everything until the closing binding read returns no rows object."""

    def read_dhcp_bindings(self, device_name):
        return 5


def test_a_raised_measurement_keeps_ownership_and_still_cleans_up():
    """Check that a raised measurement keeps ownership and still cleans up."""
    result, physical, *_ = _run(configuration=_UnusableBindings())

    assert [item.split(":")[0] for item in result.errors] == ["positive_voice_raised"]
    assert physical.removed == list(result.removed) == _REVERSE_CREATION_ORDER
    assert len(result.owned_links) == 3
    assert result.workspace_restored is True
    assert result.lifecycle[-1].name == "ACQUISITION_WINDOW_RUN"
    assert result.phones == ()
    assert result.voice_binding_ipv4s is None


class _InterruptedCallControl(_CallControl):
    """Interrupt the operator's process while the voice batch is in flight."""

    def apply_actions(self, actions):
        raise KeyboardInterrupt


def test_an_interrupt_cleans_up_every_owned_device_and_then_propagates():
    """Check that an interrupt cleans up every owned device and then propagates."""
    physical = _Physical(_empty_workspace())

    with pytest.raises(KeyboardInterrupt):
        _run(physical=physical, call_control=_InterruptedCallControl())

    assert physical.removed == _REVERSE_CREATION_ORDER


# --- Vocabulary -------------------------------------------------------------


def test_absence_is_never_a_verdict():
    """Check that absence is never a verdict."""
    assert worst_status() == UNOBSERVABLE
    assert worst_status(VERIFIED, UNOBSERVABLE) == UNOBSERVABLE
    assert worst_status(UNOBSERVABLE, CONTRADICTED) == CONTRADICTED
    assert (flag_status(1), flag_value_status(1)) == (UNOBSERVABLE, YES)
    assert flag_status(None) == flag_value_status(None) == UNOBSERVABLE


def test_a_plan_cannot_drift_after_it_named_the_objects():
    """Check that a plan cannot drift after it named the objects."""
    with pytest.raises(FrozenInstanceError):
        _plan().token = "other"
