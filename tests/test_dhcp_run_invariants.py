"""Rules that hold for every registered DHCP run, checked with generated faults.

Each case runs the public tool end to end against the offline campus, with faults
in the configuration results, in the relays, in the client starts and in the lease
samples. The rules use what the campus did and what the run recorded, never the
decisions of the code. A new finding about containment or about the result of a run
becomes a fault or a rule here, not one more example.
"""

import random
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field

import pytest

from packet_tracer_mcp.application.use_cases import apply_enterprise_services as entry
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigureDhcpRelay,
    SetEndpointDhcp,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    ConfigurationFailureCode,
)
from packet_tracer_mcp.domain.enterprise.models.execution import (
    DispatchFact,
    PostconditionFact,
    ResultFact,
    TransitionFact,
)
from packet_tracer_mcp.infrastructure.execution import enterprise_service_runtime
from packet_tracer_mcp.infrastructure.execution.enterprise_configuration_runtime import (
    PacketTracerEnterpriseConfigurationRuntime,
)
from packet_tracer_mcp.infrastructure.execution.service_qualification_probes import (
    PacketTracerDhcpCensusProbes as Probes,
)
from tests import test_public_dhcp_cohort as public
from tests.test_public_dhcp_cohort import cohort  # noqa: F401

BLOCKS = 20
SEEDS_PER_BLOCK = 20
#: A bridge call can end without an answer, so its effect is not known.
UNKNOWN_ROW = {
    "applied": False,
    "dispatch": DispatchFact.ACCEPTANCE_UNKNOWN,
    "result": ResultFact.NOT_OBSERVED,
    "postcondition": PostconditionFact.UNOBSERVED,
    "transition": TransitionFact.UNOBSERVED,
    "attempted": None,
    "failure_code": ConfigurationFailureCode.OUTCOME_UNKNOWN,
}
#: The application answered, and the answer is that nothing was applied.
FAILED_ROW = {
    "applied": False,
    "failure_code": ConfigurationFailureCode.APPLICATION_FAILED,
}


@dataclass
class _Faults:
    """What goes wrong in one case. Every field empty is a run without faults."""

    relays: list = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    starts_throw: bool = False
    lost_sample: int = 0
    asks_forever: bool = False
    #: Readings of the clients before the first effect that lose a row.
    cut_readings: set[int] = field(default_factory=set)
    #: The reading before the first effect that ends without an answer.
    silent_reading: int = 0

    @property
    def unsettled(self):
        """Name the actions whose effect nobody can describe."""
        return {*self.unknown, *self.missing}


def _faults(seed, actions):
    """Choose the faults of one seed; most seeds combine two or more."""
    pick = random.Random(seed)
    relays = [item for item in actions if isinstance(item, ConfigureDhcpRelay)]
    others = [
        item.id
        for item in actions
        if not isinstance(item, (ConfigureDhcpRelay, SetEndpointDhcp))
    ]
    modes = [item.id for item in actions if isinstance(item, SetEndpointDhcp)]
    faults = _Faults()
    if pick.random() < 0.6:
        faults.relays = pick.sample(relays, pick.randint(1, len(relays)))
    if pick.random() < 0.3:
        pool = pick.choice([others, modes, [item.id for item in relays]])
        chosen = pick.choice(pool)
        getattr(faults, pick.choice(["unknown", "missing"])).append(chosen)
    elif pick.random() < 0.2:
        faults.failed.append(pick.choice(others + modes))
    faults.starts_throw = pick.random() < 0.25
    if pick.random() < 0.35:
        faults.lost_sample = pick.randint(1, 3)
    if pick.random() < 0.35:
        faults.asks_forever = pick.random() < 0.4
        faults.cut_readings = set(pick.sample(range(1, 7), pick.randint(0, 3)))
        if pick.random() < 0.5:
            faults.silent_reading = pick.randint(1, 6)
    return faults


def _run(tmp_path, monkeypatch, cohort, faults):  # noqa: F811
    """Run the public tool with these faults; name the ones that were reached."""
    reached = set()
    settling, received = [], []

    def contradict(campus, *_arguments):
        for relay in faults.relays:
            subject = (relay.device_name, relay.interface)
            campus.preexisting_helpers[subject] = "192.0.2.99"

    apply = PacketTracerEnterpriseConfigurationRuntime.apply_actions

    def unsettled(self, actions):
        rows = []
        for row in apply(self, actions):
            if row.action_id in faults.unsettled:
                reached.add("unsettled")
            if row.action_id in faults.missing:
                continue
            if row.action_id in faults.unknown:
                row = row.model_copy(update=UNKNOWN_ROW)
            if row.action_id in faults.failed:
                row = row.model_copy(update=FAILED_ROW)
                reached.add("failed action")
            rows.append(row)
        return rows

    index = enterprise_service_runtime._lease_rows_by_address
    samples = []

    def lose_one(rows):
        found = index(rows)
        if faults.lost_sample and found:
            samples.append(sorted(found)[-1])
            if len(samples) == faults.lost_sample:
                del found[samples[-1]]
                reached.add("lost lease")
        return found

    settle, read_clients = entry.settle_dhcp_clients, Probes.read_dhcp_clients

    def watched(*arguments, **options):
        settling.append(True)
        try:
            return settle(*arguments, **options)
        finally:
            settling.clear()

    def read(self, clients):
        if not settling:
            return read_clients(self, clients)
        if len(received) + 1 == faults.silent_reading:
            reached.add("silent reading")
            raise TimeoutError
        reply = read_clients(self, clients)
        if len(received) + 1 in faults.cut_readings:
            reply.payload["clients"].pop()
        received.append(deepcopy(reply.payload["clients"]))
        return reply

    monkeypatch.setattr(entry, "settle_dhcp_clients", watched)
    monkeypatch.setattr(Probes, "read_dhcp_clients", read)
    monkeypatch.setattr(public, "_set_relay_baseline", contradict)
    monkeypatch.setattr(
        PacketTracerEnterpriseConfigurationRuntime, "apply_actions", unsettled
    )
    monkeypatch.setattr(enterprise_service_runtime, "_lease_rows_by_address", lose_one)
    result, record, _transcript, _campus, snapshot = public._run(
        tmp_path,
        monkeypatch,
        cohort,
        (cohort[2],),
        protected=True,
        acquisition_throws=faults.starts_throw,
        asks_forever=faults.asks_forever,
    )
    if faults.asks_forever and received:
        reached.add("asks forever")
    return result, record, snapshot, reached, received


def _broken_rules(cohort, faults, outcome):  # noqa: F811
    """Return one sentence for each rule that this run broke."""
    contract, clients, _grant = cohort
    result, record, snapshot, reached, received = outcome
    modes = [
        item
        for item in contract.configuration_plan.actions
        if isinstance(item, SetEndpointDhcp)
    ]
    relay_of = {item.segment_id: item for item in faults.relays}
    behind = {
        item.device_id: relay_of[item.segment_id].id
        for item in modes
        if item.segment_id in relay_of
    }
    names = {item.device_id: item.device_name for item in modes}
    written = {
        row["device"]
        for row in snapshot["dhcp_timeline"]
        if row["effect"] == "clientMode"
    }
    started = {row["device"] for row in snapshot["dhcp_runs"]}
    broken = []

    def rule(holds, sentence):
        if not holds:
            broken.append(sentence)

    faulty = bool(faults.relays or reached or faults.starts_throw)
    rule(
        (result["status"] == "verified") is not faulty,
        f"the status is {result['status']} and faulty is {faulty}",
    )
    held = {names[identifier] for identifier in behind}
    rule(not written & held, "a client behind a failed relay had its mode written")
    rule(not started & held, "a client behind a failed relay was started")
    if "unsettled" in reached:
        rule(not started, "a client was started after an effect nobody can describe")
        rule(record.service_result is None, "a service changed after such an effect")
        rule(result["status"] == "unknown", "an unknown effect was not reported")

    if "failed action" in reached:
        rule(not started, "a client was started after a failed action")
        rule(record.service_result is None, "a service changed after a failed action")

    if reached & {"silent reading", "asks forever"}:
        rule(not started, "a client was started before every client had settled")
        rule(record.service_result is None, "a service changed before that too")
    kept = [
        reading["reads"]["clients"]["payload"]["clients"]
        for event in record.operational_readiness
        if event.get("phase") == "dhcp_settling"
        for reading in event.get("observed", [])
        if "clients" in reading.get("reads", {})
    ]
    rule(kept == received, "a reading before the first effect is not in the record")

    pairs = {
        (client, service.id)
        for service in contract.service_plan.services
        for client in service.client_device_ids
    }
    shown = {
        (client.client_device_id, service): list(entry.checks)
        for client in record.clients
        for service, entry in client.results.items()
    }
    rule(len(record.clients) == len(clients), "a selected client is not in the record")
    rule(pairs <= shown.keys(), "a client and service pair is not in the record")
    verified = ActionExecutionStatus.VERIFIED
    blocked = ActionExecutionStatus.DEPENDENCY_BLOCKED
    refused = record.refusal_code.value != "none"
    causes = {client: set() for client, _service in shown}
    for (client, service), checks in shown.items():
        rule(checks or refused, f"{client} {service} has no check")
        causes[client] |= {
            check.status is verified or check.cause for check in checks
        } - {""}
    for (client, service), checks in shown.items():
        # A check that the client's own lease blocks is explained by the lease.
        passed = all(check.status is verified for check in checks)
        rule(
            passed or refused or causes[client] - {True},
            f"{client} {service} is not verified and its client names no cause",
        )
        # A refusal before the services never named the clients of a relay.
        contained = record.refusal_code.value in ("none", "effect_halted")
        if not contained or client not in behind:
            continue
        cause = f"dhcp_relay_failed:{behind[client]}"
        rule(
            {(check.status, check.cause) for check in checks} == {(blocked, cause)},
            f"{client} {service} does not name its relay",
        )
    if not reached and not faults.starts_throw and len(behind) < len(modes):
        others = [
            check
            for (client, _service), checks in shown.items()
            for check in checks
            if client not in behind
        ]
        rule(
            others and all(check.status is verified for check in others),
            "a client outside the failed segments lost its result",
        )
    return broken


@pytest.mark.parametrize("block", range(BLOCKS))
def test_every_generated_run_keeps_the_rules(tmp_path, monkeypatch, cohort, block):  # noqa: F811
    """No combination of these faults hides itself or reaches another segment."""
    actions = cohort[0].configuration_plan.actions
    failures = {}
    for seed in range(block * SEEDS_PER_BLOCK, (block + 1) * SEEDS_PER_BLOCK):
        faults = _faults(seed, actions)
        with monkeypatch.context() as patch:
            folder = tmp_path / str(seed)
            folder.mkdir()
            outcome = _run(folder, patch, cohort, faults)
        if broken := _broken_rules(cohort, faults, outcome):
            failures[seed] = broken
    assert not failures


def test_the_generated_faults_cover_each_kind(cohort):  # noqa: F811
    """A rule that no case can reach proves nothing."""
    kinds = Counter()
    for seed in range(BLOCKS * SEEDS_PER_BLOCK):
        faults = _faults(seed, cohort[0].configuration_plan.actions)
        relays = len(faults.relays)
        alone = not (
            faults.unsettled
            or faults.failed
            or faults.starts_throw
            or faults.lost_sample
            or faults.asks_forever
            or faults.cut_readings
            or faults.silent_reading
        )
        kinds["no fault"] += alone and not relays
        kinds["one relay"] += alone and relays == 1
        kinds["every relay"] += alone and relays == 2
        kinds["relay and unknown effect"] += bool(relays and faults.unknown)
        kinds["relay and missing result"] += bool(relays and faults.missing)
        kinds["relay and failed starts"] += bool(relays and faults.starts_throw)
        kinds["relay and failed action"] += bool(relays and faults.failed)
        kinds["relay and never settled"] += bool(relays and faults.asks_forever)
        kinds["relay and silent reading"] += bool(relays and faults.silent_reading)
        kinds["cut readings"] += bool(faults.cut_readings)
        kinds["lost lease"] += bool(faults.lost_sample and not faults.unsettled)
    assert min(kinds.values()) >= 5, kinds
