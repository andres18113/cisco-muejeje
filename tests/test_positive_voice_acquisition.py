"""The owners of the positive Voice slice's acquisition effects, one by one.

Each owner runs here against its own direct inputs, without the qualifier.  The
negative controls matter most: a refused or unread precondition must stop the
owner before its next effect, not merely change what it reports.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from packet_tracer_mcp.application.use_cases.positive_voice_causal_windows import (
    CausalWindowEvidence,
    PairedVoiceSignal,
    access_preparation_window,
    bootstrap_window,
    edge_window,
    trunk_window,
)
from packet_tracer_mcp.application.use_cases.positive_voice_dhcp import (
    GatedDhcpAcquisition,
    GatedDhcpEvidence,
    PhoneDhcpClients,
)
from packet_tracer_mcp.application.use_cases.positive_voice_dispatch import (
    apply_batch,
)
from packet_tracer_mcp.application.use_cases.positive_voice_evidence import (
    ACQUISITION_NOT_STARTED_ACCESS_PREPARATION_UNPROVEN,
    ACQUISITION_NOT_STARTED_CONTROL_DHCP_INVARIANT_UNPROVEN,
    ACQUISITION_NOT_STARTED_CONTROL_VOICE_SIGNAL_UNPROVEN,
    ACQUISITION_NOT_STARTED_EDGE_POLICY_DISPATCH_UNPROVEN,
    ACQUISITION_NOT_STARTED_FRESH_DHCP_TRIGGER_UNPROVEN,
    ACQUISITION_NOT_STARTED_INTERVENTION_VOICE_SIGNAL_UNPROVEN,
    ACQUISITION_NOT_STARTED_POSTCONTROL_TRUNK_STATE_UNPROVEN,
    ACQUISITION_NOT_STARTED_PRE_RETRIGGER_ADDRESS_BASELINE_UNPROVEN,
    ACQUISITION_NOT_STARTED_SHARED_FOUNDATION_UNREADY,
    ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET,
    ACQUISITION_NOT_STARTED_SVI_DHCP_TRANSITION_UNPROVEN,
    ACQUISITION_NOT_STARTED_VOICE_BOOTSTRAP_UNREADY,
    NO,
    UNOBSERVABLE,
    YES,
    LifecycleJournal,
)
from packet_tracer_mcp.application.use_cases.positive_voice_foundation import (
    FoundationObserver,
)
from packet_tracer_mcp.application.use_cases.positive_voice_plan import VoiceSlicePlan
from packet_tracer_mcp.application.use_cases.positive_voice_readbacks import (
    SliceReadbacks,
)
from packet_tracer_mcp.application.use_cases.positive_voice_stp import (
    StpReadObservation,
    WaitBound,
)

PORT_1, PORT_2 = "FastEthernet0/1", "FastEthernet0/2"
P1, P2 = "MCP-VOICEAB-test01_P1", "MCP-VOICEAB-test01_P2"


class _Lab:
    """One scripted backend that records every effect and read in order."""

    def __init__(self):
        self.now = 10.0
        self.events: list[str] = []
        self.refused: set[str] = set()
        self.forwarding = {PORT_1, PORT_2}
        self.trunk_forwards = True
        self.bootstrapped = True
        self.access_vlans = {PORT_1: 931, PORT_2: 931}
        self.dhcp = {P1: True, P2: True}
        self.arm_answer: object = True
        self.ignore_client_state = False
        self.control_drops_on_enable = False

    # Clock.
    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    # Effects.
    def apply_actions(self, actions):
        self.events.extend(item.id for item in actions)
        if any(item.id == "voiceab/cme/enable" for item in actions):
            self.bootstrapped = True
        return [
            SimpleNamespace(
                applied=item.id not in self.refused, action_id=item.id, message="no"
            )
            for item in actions
        ]

    def configure_endpoint_dhcp(self, device_name, interface):
        self.events.append(f"arm:{device_name}")
        self.dhcp[device_name] = True
        return self.arm_answer

    def set_endpoint_dhcp_client_state(self, device_name, interface, enabled):
        self.events.append(f"dhcp:{device_name}:{enabled}")
        before = self.dhcp[device_name]
        if not self.ignore_client_state:
            self.dhcp[device_name] = enabled
        if enabled and self.control_drops_on_enable:
            self.dhcp[P1] = False
        return SimpleNamespace(
            accepted=True, before_enabled=before, after_enabled=self.dhcp[device_name]
        )

    # Reads.
    def read_endpoint_address(self, device_name, interface):
        self.events.append(f"svi:{device_name}")
        return SimpleNamespace(
            present=True,
            address_channel=True,
            ipv4="",
            dhcp_enabled=self.dhcp[device_name],
        )

    def read_access_port(self, device_name, interface, expected_access_vlan):
        return SimpleNamespace(data_vlan_id=self.access_vlans[interface])

    def read_spanning_tree_observation(self, device_name):
        rows = [
            SimpleNamespace(
                interface=port, state="FWD" if port in self.forwarding else "LIS"
            )
            for port in (PORT_1, PORT_2)
        ]
        return StpReadObservation(
            instances=[SimpleNamespace(vlan_id=930, interfaces=rows)],
            executed=True,
            fresh=True,
            complete=True,
            identity_provenance="confirmed_unique",
        )

    def read_trunk(self, device_name, interface):
        forwards = self.trunk_forwards
        if callable(forwards):
            forwards = forwards()
        return SimpleNamespace(
            executed=True,
            fresh_output_observed=True,
            output_complete=True,
            device_identity_provenance="confirmed_unique",
            status="trunking",
            native_vlan=1,
            allowed_vlans=(930, 931),
            active_vlans=(930, 931),
            forwarding_vlans=(930, 931) if forwards else (931,),
        )

    def read_interface_addresses(self, device_name):
        return [
            SimpleNamespace(
                interface="Fa0/0.930",
                ip_address="10.93.0.1",
                status="up",
                protocol="up",
            )
        ]

    def read_dhcp_pool(self, device_name, pool_name, lease_start, lease_end):
        return SimpleNamespace(
            fresh_evidence=True,
            output_complete=True,
            identity_confirmed=True,
            pool_present=True,
            requested_range_covered=True,
            available_addresses=240,
        )

    def inspect_call_control(self, device_name):
        complete = self.bootstrapped
        return {
            "executed": True,
            "fresh_output_observed": complete,
            "output_complete": complete,
            "ephones": [],
        }

    @property
    def effects(self) -> list[str]:
        """Every recorded event that was not a read."""
        return [item for item in self.events if not item.startswith("svi:")]


def _plan() -> VoiceSlicePlan:
    return VoiceSlicePlan(
        token="test01",
        router_model="2811",
        switch_model="3560-24PS",
        phone_model="7960",
        phone_access_vlans=(931, 931),
        voice_vlan_withheld=True,
    )


def _bound(lab: _Lab, timeout: float = 4.0) -> WaitBound:
    return WaitBound(
        timeout_seconds=timeout,
        interval_seconds=2.0,
        clock=lab.clock,
        sleeper=lab.sleep,
    )


def _clients(lab: _Lab) -> PhoneDhcpClients:
    return PhoneDhcpClients(lab, (P1, P2), LifecycleJournal(), [])


def _gated(lab: _Lab) -> GatedDhcpAcquisition:
    return GatedDhcpAcquisition(
        configuration=lab,
        plan=_plan(),
        clients=_clients(lab),
        bound=_bound(lab),
        evidence=GatedDhcpEvidence(),
    )


def _window(lab: _Lab) -> tuple[PairedVoiceSignal, FoundationObserver]:
    plan = _plan()
    signal = PairedVoiceSignal(
        configuration=lab,
        plan=plan,
        clients=_clients(lab),
        bound=_bound(lab),
        evidence=CausalWindowEvidence(),
        control_port=PORT_1,
        intervention_port=PORT_2,
    )
    observer = FoundationObserver(
        configuration=lab,
        call_control=lab,
        switch_name=plan.switch_name,
        router_name=plan.router_name,
        bound=_bound(lab),
    )
    return signal, observer


# --- Dispatch ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ([SimpleNamespace(applied=True)], []),
        ([], ["apply_incomplete: 0 mutations for 1 actions"]),
        (None, ["apply_incomplete: 0 mutations for 1 actions"]),
        (
            [SimpleNamespace(success=True, action_id="a", message="old flag")],
            ["action_failed:a: old flag"],
        ),
    ],
)
def test_a_batch_is_applied_only_when_every_action_says_so(answer, expected):
    """Check that a batch is applied only when every action says so."""
    errors: list[str] = []

    assert apply_batch(lambda _: answer, ["action"], errors) is (not expected)
    assert errors == expected


def test_a_batch_that_raised_was_not_applied():
    """Check that a batch that raised was not applied."""

    def runner(_):
        raise RuntimeError("bridge lost")

    errors: list[str] = []

    assert apply_batch(runner, ["action"], errors) is False
    assert errors == ["apply_raised: RuntimeError: bridge lost"]


# --- DHCP clients -----------------------------------------------------------


@pytest.mark.parametrize("answer", [False, None, 1])
def test_only_true_accepts_an_arm_and_every_phone_is_still_asked(answer):
    """Check that only true accepts an arm and every phone is still asked."""
    lab = _Lab()
    lab.arm_answer = answer
    clients, acceptance = _clients(lab), {}

    assert clients.arm(acceptance) is False
    assert acceptance == {P1: NO, P2: NO}
    assert lab.events == [f"arm:{P1}", f"arm:{P2}"]
    assert clients.journal.frozen()[-1].observed is False


def test_a_cycle_touches_the_intervention_and_only_reads_the_control():
    """Check that a cycle touches the intervention and only reads the control."""
    lab = _Lab()

    transition = _clients(lab).cycle(P1, P2, {P1: YES, P2: YES})

    assert transition.valid is True
    assert lab.events == [f"dhcp:{P2}:False", f"dhcp:{P2}:True", f"svi:{P1}"]


def test_a_disable_that_did_not_take_is_never_followed_by_an_enable():
    """Check that a disable that did not take is never followed by an enable."""
    lab = _Lab()
    lab.ignore_client_state = True

    transition = _clients(lab).cycle(P1, P2, {P1: YES, P2: YES})

    assert transition.valid is False
    assert transition.disabled_readback == YES
    assert transition.enable_accepted == UNOBSERVABLE
    assert transition.control_post_enabled == UNOBSERVABLE
    assert lab.events == [f"dhcp:{P2}:False"]


# --- Gated acquisition ------------------------------------------------------


def test_a_fresh_arm_retains_all_three_trigger_facts():
    """Check that a fresh arm retains all three trigger facts."""
    lab = _Lab()
    lab.dhcp = {P1: False, P2: False}
    gated = _gated(lab)

    assert gated.arm_fresh() == ""
    trigger = gated.evidence.trigger_for(P2)
    assert (trigger.pre_arm, trigger.call_accepted, trigger.post_arm) == (NO, YES, YES)


def test_a_phone_already_soliciting_is_never_armed_again():
    """Check that a phone already soliciting is never armed again."""
    lab = _Lab()
    lab.dhcp = {P1: False, P2: True}
    gated = _gated(lab)

    assert gated.arm_fresh() == ACQUISITION_NOT_STARTED_FRESH_DHCP_TRIGGER_UNPROVEN
    assert lab.effects == []
    assert gated.evidence.trigger_for(P1).call_accepted == UNOBSERVABLE


@pytest.mark.parametrize(
    ("forwarding", "gated_roles"),
    [({PORT_2}, ["control"]), ({PORT_1}, ["control", "intervention"])],
)
def test_a_retrigger_needs_both_ports_forwarding(forwarding, gated_roles):
    """Check that a retrigger needs both ports forwarding."""
    lab = _Lab()
    lab.forwarding = forwarding
    gated = _gated(lab)

    gate, boundary = gated.retrigger()

    assert gate.forwarding_observed is False
    assert boundary == ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET
    assert list(gated.evidence.retrigger_gates) == gated_roles
    assert lab.events == []


def test_an_unproven_baseline_stops_the_retrigger_before_any_effect():
    """Check that an unproven baseline stops the retrigger before any effect."""
    lab = _Lab()
    lab.dhcp[P1] = False
    gated = _gated(lab)

    _, boundary = gated.retrigger()

    assert boundary == ACQUISITION_NOT_STARTED_PRE_RETRIGGER_ADDRESS_BASELINE_UNPROVEN
    assert lab.events == [f"svi:{P1}", f"svi:{P2}"]
    assert gated.evidence.transitions == []


@pytest.mark.parametrize(
    ("fault", "expected"),
    [
        (None, ""),
        ("ignore_client_state", ACQUISITION_NOT_STARTED_SVI_DHCP_TRANSITION_UNPROVEN),
        (
            "control_drops_on_enable",
            ACQUISITION_NOT_STARTED_CONTROL_DHCP_INVARIANT_UNPROVEN,
        ),
    ],
)
def test_a_retrigger_separates_a_failed_cycle_from_a_disturbed_control(fault, expected):
    """Check that a retrigger separates a failed cycle from a disturbed control."""
    lab = _Lab()
    if fault:
        setattr(lab, fault, True)

    assert _gated(lab).retrigger()[1] == expected


# --- Causal windows ---------------------------------------------------------


def test_the_edge_window_dispatches_policy_before_one_shared_signal():
    """Check that the edge window dispatches policy before one shared signal."""
    lab = _Lab()
    signal, observer = _window(lab)

    assert edge_window(signal, observer, lab) == ""
    assert lab.effects == [
        "voiceab/stp/edge/1",
        "voiceab/access/voice/1",
        "voiceab/access/voice/2",
    ]
    assert signal.evidence.edge_policy_dispatch == "APPLIED"
    assert set(signal.evidence.port_gates) == {"control", "intervention"}
    assert [item.milestone for item in signal.evidence.voice_svi[::2]] == [
        "IMMEDIATELY_AFTER_VOICE_VLAN",
        "FIRST_AUTHORITATIVE_STP_SAMPLE",
        "AUTHORITATIVE_FWD",
    ]


def test_an_unready_foundation_stops_the_edge_window_before_any_effect():
    """Check that an unready foundation stops the edge window before any effect."""
    lab = _Lab()
    lab.trunk_forwards = False
    signal, observer = _window(lab)

    assert edge_window(signal, observer, lab) == (
        ACQUISITION_NOT_STARTED_SHARED_FOUNDATION_UNREADY
    )
    assert lab.events == []


def test_a_refused_or_absent_edge_policy_never_reaches_the_signal():
    """Check that a refused or absent edge policy never reaches the signal."""
    lab = _Lab()
    lab.refused = {"voiceab/stp/edge/1"}
    signal, observer = _window(lab)
    expected = ACQUISITION_NOT_STARTED_EDGE_POLICY_DISPATCH_UNPROVEN

    assert edge_window(signal, observer, lab) == expected
    assert lab.effects == ["voiceab/stp/edge/1"]
    assert signal.evidence.edge_policy_dispatch == "NOT_APPLIED"

    lab.events.clear()
    assert edge_window(signal, observer, None) == expected
    assert lab.events == []


def test_the_access_window_needs_the_asymmetry_it_is_testing():
    """Check that the access window needs the asymmetry it is testing."""
    lab = _Lab()
    signal, observer = _window(lab)

    assert access_preparation_window(signal, observer) == (
        ACQUISITION_NOT_STARTED_ACCESS_PREPARATION_UNPROVEN
    )
    assert lab.events == []

    lab.access_vlans[PORT_1] = 1
    assert access_preparation_window(signal, observer) == ""
    assert lab.effects == ["voiceab/access/voice/1", "voiceab/access/voice/2"]


def test_the_bootstrap_window_bootstraps_between_the_two_signals():
    """Check that the bootstrap window bootstraps between the two signals."""
    lab = _Lab()
    lab.bootstrapped = False
    signal, observer = _window(lab)

    assert bootstrap_window(signal, observer, lab) == ""
    assert lab.effects[0] == "voiceab/access/voice/1"
    assert lab.effects[1] == "voiceab/option150"
    assert lab.effects[-2:] == ["voiceab/cme/cnf", "voiceab/access/voice/2"]


@pytest.mark.parametrize(
    ("refused", "expected", "last"),
    [
        (
            "voiceab/access/voice/1",
            ACQUISITION_NOT_STARTED_CONTROL_VOICE_SIGNAL_UNPROVEN,
            "voiceab/access/voice/1",
        ),
        (
            "voiceab/cme/enable",
            ACQUISITION_NOT_STARTED_VOICE_BOOTSTRAP_UNREADY,
            "voiceab/cme/cnf",
        ),
        (
            "voiceab/access/voice/2",
            ACQUISITION_NOT_STARTED_INTERVENTION_VOICE_SIGNAL_UNPROVEN,
            "voiceab/access/voice/2",
        ),
    ],
)
def test_a_refused_bootstrap_step_is_the_last_effect(refused, expected, last):
    """Check that a refused bootstrap step is the last effect."""
    lab = _Lab()
    lab.refused = {refused}
    signal, observer = _window(lab)

    assert bootstrap_window(signal, observer, lab) == expected
    assert lab.effects[-1] == last
    assert signal.evidence.port_gates == {}


def test_the_trunk_window_signals_on_each_side_of_the_transition():
    """Check that the trunk window signals on each side of the transition."""
    lab = _Lab()
    answers = iter([False, False, False, True])
    lab.trunk_forwards = lambda: next(answers)
    signal, observer = _window(lab)

    assert trunk_window(signal, observer) == ""
    assert lab.effects == ["voiceab/access/voice/1", "voiceab/access/voice/2"]
    wait = signal.evidence.shared_foundation_wait
    assert wait.trunk_forwarding_transition == "NOT_FORWARDING -> FORWARDING"


def test_a_trunk_that_forwarded_too_early_spoils_the_contrast():
    """Check that a trunk that forwarded too early spoils the contrast."""
    lab = _Lab()
    answers = iter([False, True])
    lab.trunk_forwards = lambda: next(answers)
    signal, observer = _window(lab)

    assert trunk_window(signal, observer) == (
        ACQUISITION_NOT_STARTED_POSTCONTROL_TRUNK_STATE_UNPROVEN
    )
    assert lab.events == ["voiceab/access/voice/1"]


def test_both_ports_are_timed_from_the_signal_and_one_laggard_closes_it():
    """Check that both ports are timed from the signal and one laggard closes it."""
    lab = _Lab()
    lab.forwarding = {PORT_2}
    signal, _ = _window(lab)

    assert signal.signal_both("detail") == (
        ACQUISITION_NOT_STARTED_STP_PRECONDITION_UNMET
    )
    gates = signal.evidence.port_gates
    assert gates["intervention"].time_to_forwarding_ms == 0
    assert gates["control"].time_to_forwarding_ms is None
    assert gates["control"].duration_ms == gates["intervention"].duration_ms == 4000


# --- Closing reads ----------------------------------------------------------


class _Readings:
    def __init__(self, bindings=None, observed=None):
        self.bindings, self.observed = bindings, observed

    def read_dhcp_bindings(self, device_name):
        return self.bindings

    def observe_registrations(self, expectations):
        return self.observed

    def read_spanning_tree(self, device_name):
        raise RuntimeError("pager stuck")


def _readbacks(**readings) -> SliceReadbacks:
    runtime = _Readings(**readings)
    return SliceReadbacks(runtime, runtime, _plan(), [])


def test_unread_bindings_are_not_an_empty_table():
    """Check that unread bindings are not an empty table."""
    leases = [
        SimpleNamespace(ip_address=value) for value in (" 10.93.0.10 ", "10.94.0.9", "")
    ]

    assert _readbacks().voice_bindings() is None
    assert _readbacks(bindings=[]).voice_bindings() == ()
    assert _readbacks(bindings=leases).voice_bindings() == ("10.93.0.10",)


def test_a_short_registration_answer_leaves_the_rest_unobserved():
    """Check that a short registration answer leaves the rest unobserved."""
    assert _readbacks(observed=["first"]).registrations() == {P1: "first"}
    assert _readbacks().registrations() == {}


def test_an_unreadable_tree_is_an_error_and_no_rows_claim():
    """Check that an unreadable tree is an error and no rows claim."""
    readbacks = _readbacks()

    assert readbacks.spanning_tree() is None
    assert readbacks.errors == ["stp_unreadable: pager stuck"]
