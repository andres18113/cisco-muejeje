"""Verify a 2911 expansion by fresh port inventories, independent of card identity."""

import re
import time

from ..domain.catalog.modules import HWIC_2T
from ..domain.enterprise.models.evidence import EvidenceFreshness, VerificationStatus
from ..domain.enterprise.models.physical_deployment import (
    PhysicalModuleObservation,
    port_classes,
)
from ..measurements.measured_port_inventories import backend_verified_port_inventory
from .agent_device import _inventory, _label
from .ports.packet_tracer_agent import (
    AgentError,
    AgentRequest,
    DispatchResult,
    PacketTracerAgent,
    RequestKey,
)

_READ = "module.observe"
_TOPOLOGY = "topology.observe"
_WRITE = "module.install"
_SLOT = "0/0"
_BOOT_LIMIT = 120
_INVALID = "INVALID_MODULE_INVENTORY"


def _ensure(condition: bool, code: str = _INVALID) -> None:
    if not condition:
        raise AgentError(code)


def _slot(row: object, nested: bool = False) -> str:
    if not isinstance(row, dict):
        raise AgentError(_INVALID)
    path = row.get("slot")
    index = r"(?:0|[1-9][0-9]{0,2})"
    pattern = rf"{index}(?:/{index})?" if nested else index
    if (
        not isinstance(path, str)
        or not re.fullmatch(pattern, path)
        or any(int(part) > 255 for part in path.split("/"))
        or type(row.get("type")) is not int
        or not (0 <= row["type"] <= 32 or row["type"] == 2000)
    ):
        raise AgentError(_INVALID)
    return path


def root_cards(value: dict) -> dict[str, tuple[str, int]]:
    """Reject incomplete or duplicate root card records before a slot change."""
    _ensure(type(value.get("power")) is bool, "POWER_UNOBSERVABLE")
    _ensure(type(value.get("modules")) is list)
    cards = {}
    for row in value["modules"]:
        path = _slot(row)
        _ensure(path not in cards and _label(row.get("model")))
        cards[path] = row["model"], row["type"]
    return cards


def _board(value: dict, ports: set[str]) -> tuple[dict, dict]:
    _ensure(value.get("power") is True, "POWER_UNOBSERVABLE")
    _ensure(type(value.get("booting")) is bool)
    _ensure(type(value.get("onboardPorts")) is int and value["onboardPorts"] == 3)
    modules = value.get("modules")
    if type(modules) is not list or len(modules) not in (1, 2):
        raise AgentError(_INVALID)
    if len(modules) == 2:
        # Only the caller's post-write inventory expects both serial ports.
        # Cisco may omit the nested row. Its presence never proves the effect.
        _ensure(ports.issuperset(HWIC_2T.ports_added), "SLOT_OCCUPIED")
        card = modules[1]
        _ensure(
            isinstance(card, dict)
            and card.keys() == {"slot", "type", "model"}
            and card["slot"] in (None, _SLOT)
            and type(card["type"]) is int
            and card["type"] == HWIC_2T.module_type
            and card["model"] in (None, HWIC_2T.name)
        )
    board = modules[0]
    _ensure(_slot(board) == "0" and board["type"] == 18, "MODULE_TYPE_UNSUPPORTED")
    _ensure("model" in board and (board["model"] is None or _label(board["model"])))
    _ensure(type(value.get("slots")) is list)
    slots = {}
    for row in value["slots"]:
        path = _slot(row, nested=True)
        _ensure(path not in slots)
        slots[path] = row["type"]
    _ensure(
        slots.get("0") == 18 and slots.get(_SLOT) == HWIC_2T.module_type, "SLOT_MISSING"
    )
    names = value.get("ports")
    if type(names) is not list or not all(_label(item) for item in names):
        raise AgentError(_INVALID)
    # Ports may be published incrementally during boot. Only an idle read
    # with the complete inventory can prove the stock or expanded state.
    observed = set(names)
    _ensure(len(names) == len(observed) and observed <= ports, "INVENTORY_DRIFT")
    if not value["booting"]:
        _ensure(observed == ports, "INVENTORY_DRIFT")
    return board.copy(), slots


def _router(value: dict, name: str, expected: set[str]) -> tuple[dict, dict]:
    devices, links = _inventory(value)
    device = devices.pop(name, None)
    _ensure(
        len(devices) <= 1
        and all(
            row["type"] == 45
            and row["model"] == "Power Distribution Device"
            and not row["ports"]
            for row in devices.values()
        ),
        "INVENTORY_DRIFT",
    )
    if not device or device["model"] != "2911" or device["type"] != 0 or links:
        raise AgentError("MODULE_INSTALL_UNAVAILABLE")
    _ensure(
        len(device["ports"]) == len(expected) and set(device["ports"]) == expected,
        "INVENTORY_DRIFT",
    )
    return device, devices


def _expected_ports(pt: str) -> tuple[set[str], set[str]]:
    measured = backend_verified_port_inventory(
        "2911", backend_version=pt, installed_modules=["HWIC-2T@0/0"]
    )
    _ensure(measured.backend_verified, "MODULE_INSTALL_UNAVAILABLE")
    expanded = set(measured.ports)
    stock = expanded.difference(HWIC_2T.ports_added)
    return stock, expanded


def verify_hwic_effect(
    name: str, pt: str, before: dict, prior: dict, current: dict, after: dict
) -> list[str]:
    """Check the topology and power deltas for a bound, owned HWIC request.

    Requires a caller-verified receipt chain, native ownership guard and
    matching write acknowledgement. Only the port effect is observable.
    """
    stock, expanded = _expected_ports(pt)
    prior_board = _board(prior, stock)
    current_board = _board(current, expanded)
    _ensure(prior["booting"] is False and current["booting"] is False, "BOOT_PENDING")
    _ensure(prior_board == current_board, "INVENTORY_DRIFT")
    first, prior_power = _router(before, name, stock)
    last, current_power = _router(after, name, expanded)
    _ensure(
        prior_power == current_power
        and all(first[k] == last[k] for k in ("name", "model", "type", "x", "y")),
        "INVENTORY_DRIFT",
    )
    expected = list(HWIC_2T.ports_added)
    observed = sorted(set(last["ports"]).intersection(expected))
    effect = PhysicalModuleObservation(
        target_id=name,
        device_name=name,
        requested_slot=_SLOT,
        requested_module=HWIC_2T.name,
        freshness=EvidenceFreshness.FRESH,
        port_inventory_observed=True,
        device_newly_owned=True,
        expected_ports=expected,
        expected_port_classes=port_classes(expected),
        ports_before=first["ports"],
        ports_after=last["ports"],
        observed_expected_ports=observed,
        observed_port_classes=port_classes(observed),
        effect_observed=set(observed) == set(expected),
    )
    _ensure(
        effect.effect_verification_status is VerificationStatus.VERIFIED,
        "INVENTORY_DRIFT",
    )
    return effect.newly_added_relevant_ports


def install_hwic(agent: PacketTracerAgent, device: str, *, power_cycle: bool) -> dict:
    """Install HWIC-2T once at 0/0 on an isolated, session-owned 2911.

    The native write guard requires a newly owned router and repeats the slot
    and port preconditions just before entering. Cisco may expose only the
    onboard row afterwards. Never infer the card or its slot from port names.
    """
    evidence: list[dict] = []
    report = dict(
        outcome="NOT_SUBMITTED",
        code="INVALID_REQUEST",
        verification="UNOBSERVABLE",
        verified=False,
        scope="MODULE_PORT_EFFECT",
        identity="UNOBSERVABLE",
        placement="UNOBSERVABLE",
        evidence=evidence,
    )
    if power_cycle is not True or not _label(device):
        return report
    try:
        identity = agent.identity()
        _ensure(
            {_READ, _WRITE, _TOPOLOGY} <= identity.capabilities, "UNSUPPORTED_OPERATION"
        )
        stock, expanded = _expected_ports(identity.pt)

        def request(operation: str, **args: object) -> dict:
            reply = agent.dispatch(AgentRequest(operation, args))
            if operation == _WRITE:
                report.update(outcome="UNKNOWN")
            _ensure(isinstance(reply, DispatchResult), "UNBOUND_RECEIPT")
            key = reply.key
            _ensure(
                isinstance(key, RequestKey)
                and reply.identity == identity
                and key.session == identity.session
                and type(key.seq) is int
                and 2 <= key.seq <= 10000
                and (not evidence or key.seq == evidence[-1]["seq"] + 1)
                and isinstance(key.op, str)
                and re.fullmatch("[a-f0-9]{32}", key.op) is not None
                and all(key.op != row["op"] for row in evidence),
                "UNBOUND_RECEIPT",
            )
            evidence.append(
                dict(name=operation, session=key.session, seq=key.seq, op=key.op)
            )
            _ensure(
                reply.started is None or type(reply.started) is bool, "INVALID_RECEIPT"
            )
            if operation == _WRITE:
                report.update(
                    session=key.session,
                    seq=key.seq,
                    op=key.op,
                    build=identity.build,
                    started=reply.started,
                )
            if reply.outcome != "COMPLETED":
                _ensure(
                    reply.outcome in ("REFUSED", "UNKNOWN")
                    and reply.value is None
                    and reply.code != "OK"
                    and isinstance(reply.code, str)
                    and bool(re.fullmatch("[A-Z][A-Z0-9_]{0,63}", reply.code)),
                    "INVALID_RECEIPT",
                )
                if (
                    operation == _WRITE
                    and reply.outcome == "REFUSED"
                    and reply.started is False
                ):
                    report.update(outcome="REFUSED")
                raise AgentError(reply.code)
            if (
                reply.started is not True
                or reply.code != "OK"
                or type(reply.value) is not dict
            ):
                raise AgentError("INVALID_RECEIPT")
            return reply.value

        def observe(ports: set[str], *, reserve: int) -> dict:
            deadline = time.monotonic() + _BOOT_LIMIT
            first = None
            for _ in range(_BOOT_LIMIT):
                if time.monotonic() >= deadline:
                    break
                _ensure(evidence[-1]["seq"] < 10000 - reserve, "INSUFFICIENT_SEQUENCE")
                state = request(_READ, name=device)
                board = _board(state, ports)
                if first is None:
                    first = board
                _ensure(board == first, "INVENTORY_DRIFT")
                if time.monotonic() >= deadline:
                    break
                if not state["booting"]:
                    return state
                if time.monotonic() + 1 >= deadline:
                    break
                time.sleep(1)
            raise AgentError("BOOT_PENDING")

        before = request(_TOPOLOGY)
        _router(before, device, stock)
        prior = observe(stock, reserve=3)
        ack = request(
            _WRITE, name=device, slot=_SLOT, model=HWIC_2T.name, power_cycle=True
        )
        _ensure(
            ack.keys() == {"applied", "power_restored"}
            and ack["applied"] is True
            and ack["power_restored"] is True,
            "INVALID_WRITE_RECEIPT",
        )
        report.update(outcome="COMPLETED", code="OK", value=ack)
        current = observe(expanded, reserve=1)
        after = request(_TOPOLOGY)
        added = verify_hwic_effect(device, identity.pt, before, prior, current, after)
        report.update(
            verification="VERIFIED",
            verified=True,
            power_restored=True,
            added_ports=added,
            observation_op=evidence[-1]["op"],
        )
    except AgentError as exc:
        if report["outcome"] == "COMPLETED":
            report["observation_code"] = exc.code
            if exc.code == "INVENTORY_DRIFT":
                report["verification"] = "CONTRADICTED"
        else:
            report["code"] = exc.code
    return report
