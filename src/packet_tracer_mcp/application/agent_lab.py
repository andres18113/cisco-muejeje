"""Session-owned device and cable changes, with read-only reconciliation."""

import re
from dataclasses import dataclass

from packet_tracer_mcp.application.agent_device import _device, _inventory, _label
from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentError,
    AgentRequest,
    DispatchResult,
    PacketTracerAgent,
    RequestKey,
)

_READS = {"lab.observe", "topology.observe"}
_DEVICE = {"name", "model", "type", "x", "y"}
_PORTS = {"device_a", "port_a", "device_b", "port_b"}
_MUTATIONS = {"lab.create", "lab.delete", "lab.connect", "lab.disconnect"}
_DENIED = {
    "LAB_NOT_EMPTY",
    "LAB_UNAVAILABLE",
    "LAB_SESSION_INVALID",
    "LAB_FILE_UNSAFE",
    "LAB_NETWORK_MISMATCH",
    "LAB_WORKSPACE_MISMATCH",
    "LAB_CONTEXT_UNAVAILABLE",
    "LAB_CHANGED",
    "LAB_QUARANTINED",
}


def _valid(name: str, args: dict) -> bool:
    if type(args) is not dict or type(name) is not str or name not in _MUTATIONS:
        return False
    if name == "lab.create":
        return args.keys() == _DEVICE and _device(args)
    if name == "lab.delete":
        return args.keys() == {"name"} and _label(args["name"])
    return (
        args.keys() == _PORTS | {"cable"}
        and all(_label(args[k]) for k in _PORTS)
        and args["device_a"] != args["device_b"]
        and type(args["cable"]) is int
        and 8100 <= args["cable"] <= 8114
        and args["cable"] not in (8107, 8109, 8112)
    )


def _ends(row: dict) -> frozenset[tuple[str, str]]:
    return frozenset((row["device_" + side], row["port_" + side]) for side in "ab")


def _ensure(condition: bool, code: str = "INVALID_LAB") -> None:
    if not condition:
        raise AgentError(code)


@dataclass
class _Inventory:
    devices: dict[str, dict]
    links: list[dict]
    ports: dict[str, list[str]]

    @classmethod
    def compare(cls, owned: dict, topology: dict):
        _ensure(owned.keys() == {"state", "code", "devices", "links"})
        if owned["state"] == "REFUSED":
            _ensure(type(owned["code"]) is str and owned["code"] in _DENIED)
            raise AgentError(owned["code"])
        _ensure(
            owned["code"] == "OK"
            and type(owned["devices"]) is list
            and type(owned["links"]) is list
        )
        _ensure(owned["state"] == ("OWNED" if owned["devices"] else "EMPTY"))
        live, observed = _inventory(topology)
        live = {
            k: row
            for k, row in live.items()
            if row["model"] != "Power Distribution Device" or row["ports"]
        }
        devices = {}
        for spec in owned["devices"]:
            _ensure(_valid("lab.create", spec) and spec["name"] not in devices)
            devices[spec["name"]] = spec.copy()
        _ensure(live.keys() == devices.keys(), "INVENTORY_DRIFT")
        ports = {}
        for name, row in live.items():
            _ensure(all(row[k] == devices[name][k] for k in _DEVICE), "INVENTORY_DRIFT")
            ports[name] = [p.partition("=")[0] for p in row["ports"]]
            _ensure(
                len(set(ports[name])) == len(ports[name])
                and all(_label(p) for p in ports[name])
            )
        occupied = set()
        expected = {}
        for link in owned["links"]:
            _ensure(_valid("lab.connect", link))
            ends = _ends(link)
            _ensure(occupied.isdisjoint(ends))
            _ensure(
                all(port in ports.get(name, []) for name, port in ends),
                "INVENTORY_DRIFT",
            )
            occupied.update(ends)
            expected[ends] = link["cable"]
        for actual in observed:
            _ensure(actual.keys() == _PORTS or _valid("lab.connect", actual))
            ends = _ends(actual)
            _ensure(ends in expected, "INVENTORY_DRIFT")
            cable = expected.pop(ends)
            _ensure(actual.get("cable", cable) == cable, "INVENTORY_DRIFT")
        _ensure(not expected, "INVENTORY_DRIFT")
        return cls(devices, [link.copy() for link in owned["links"]], ports)

    def expect(self, name: str, args: dict) -> dict:
        """Apply exactly the proposed delta to the independent preflight model."""
        if name == "lab.create":
            _ensure(args["name"] not in self.devices, "DUPLICATE_NAME")
            self.devices[args["name"]] = args
            return {
                "created": True,
                "name": args["name"],
                "model": args["model"],
                "type": args["type"],
            }
        if name == "lab.delete":
            target = args["name"]
            _ensure(target in self.devices, "LAB_NOT_OWNED")
            _ensure(
                all(
                    target not in (link["device_a"], link["device_b"])
                    for link in self.links
                ),
                "LAB_ATTACHED",
            )
            del self.devices[target], self.ports[target]
            return {"deleted": True, "name": target}
        if name == "lab.connect":
            ends = _ends(args)
            _ensure(all(p in self.ports.get(n, []) for n, p in ends), "PORT_MISSING")
            _ensure(
                all(ends.isdisjoint(_ends(link)) for link in self.links),
                "PORT_NOT_FREE",
            )
            self.links.append(args)
            return {"created": True}
        _ensure(args in self.links, "LAB_LINK_MISMATCH")
        self.links.remove(args)
        return {"deleted": True}

    def matches(self, other) -> bool:
        if (
            self.devices != other.devices
            or any(other.ports[n] != p for n, p in self.ports.items())
            or len(self.links) != len(other.links)
        ):
            return False
        # compare() and expect() require exclusive ports. Use the first end
        # for lookup, then compare the complete oriented record exactly once.
        remaining = {(row["device_a"], row["port_a"]): row for row in other.links}
        return all(
            remaining.pop((row["device_a"], row["port_a"]), None) == row
            for row in self.links
        )

    def cleanup(self) -> list[dict]:
        return [
            *(
                {"name": "lab.disconnect", "args": link.copy()}
                for link in reversed(self.links)
            ),
            *(
                {"name": "lab.delete", "args": {"name": n}}
                for n in reversed(self.devices)
            ),
        ]


def _execute(agent: PacketTracerAgent, name: str | None, args: dict) -> dict:
    evidence: list[dict] = []
    report = dict(
        outcome="NOT_SUBMITTED",
        dispatch="NOT_SUBMITTED",
        verification="UNOBSERVABLE",
        verified=False,
        code="INVALID_REQUEST",
        evidence=evidence,
        cleanup=[],
    )
    if name is not None and not _valid(name, args):
        return report
    target = args.copy()
    try:
        identity = agent.identity()
        required = _READS if name is None else _READS | {name}
        _ensure(required <= identity.capabilities, "UNSUPPORTED_OPERATION")

        def request(operation: str, body: dict) -> dict:
            result = agent.dispatch(AgentRequest(operation, body.copy()))
            write = operation not in _READS
            if write:
                # A returned but malformed receipt cannot prove a refusal.
                report.update(outcome="UNKNOWN", dispatch="UNKNOWN")
            _ensure(isinstance(result, DispatchResult), "UNBOUND_RECEIPT")
            key = result.key
            _ensure(
                isinstance(key, RequestKey)
                and result.identity == identity
                and key.session == identity.session
                and type(key.seq) is int
                and 2 <= key.seq <= 10000
                and (not evidence or key.seq == evidence[-1]["seq"] + 1)
                and type(key.op) is str
                and bool(re.fullmatch("[a-f0-9]{32}", key.op))
                and all(key.op != entry["op"] for entry in evidence),
                "UNBOUND_RECEIPT",
            )
            _ensure(
                type(result.code) is str
                and bool(re.fullmatch("[A-Z][A-Z0-9_]{0,63}", result.code))
                and (result.started is None or type(result.started) is bool)
                and result.outcome in ("COMPLETED", "UNKNOWN", "REFUSED"),
                "INVALID_RECEIPT",
            )
            evidence.append(
                dict(
                    name=operation,
                    session=key.session,
                    seq=key.seq,
                    op=key.op,
                    module=identity.module,
                    build=identity.build,
                    pt=identity.pt,
                    version=identity.version,
                    outcome=result.outcome,
                    started=result.started,
                    code=result.code,
                )
            )
            if result.outcome != "COMPLETED":
                _ensure(result.code != "OK" and result.value is None, "INVALID_RECEIPT")
                if (
                    write
                    and result.outcome == "REFUSED"
                    and type(result.started) is bool
                ):
                    report.update(dispatch="REFUSED", outcome="REFUSED")
                raise AgentError(result.code)
            _ensure(
                result.code == "OK"
                and result.started is True
                and type(result.value) is dict,
                "INVALID_RECEIPT",
            )
            return result.value

        def observe():
            return _Inventory.compare(
                request("lab.observe", {}), request("topology.observe", {})
            )

        before = observe()
        after = before
        if name is not None:
            _ensure(evidence[-1]["seq"] <= 9997, "INSUFFICIENT_SEQUENCE")
            expected = before.expect(name, target)
            ack = request(name, target)
            _ensure(
                ack == expected
                and all(type(ack[k]) is type(v) for k, v in expected.items()),
                "INVALID_WRITE_RECEIPT",
            )
            report.update(dispatch="COMPLETED", outcome="COMPLETED")
            after = observe()
            if name == "lab.create":
                # Both independent reads already agree on the initial placement.
                # Verify identity separately. Preserve the requested position.
                added = after.devices.get(target["name"])
                _ensure(added is not None, "INVENTORY_DRIFT")
                requested = [target[k] for k in ("x", "y")]
                observed = [added[k] for k in ("x", "y")]
                report["position"] = dict(
                    requested=requested, observed=observed, exact=requested == observed
                )
                before.devices[target["name"]] = dict(
                    target, x=added["x"], y=added["y"]
                )
            _ensure(before.matches(after), "INVENTORY_DRIFT")
        else:
            report.update(dispatch="READ_ONLY", outcome="COMPLETED")
        report.update(
            verified=True,
            verification="VERIFIED",
            code="OK",
            lab=dict(
                state="OWNED" if after.devices else "EMPTY",
                devices=list(after.devices.values()),
                links=after.links,
            ),
            cleanup=after.cleanup(),
        )
    except AgentError as exc:
        report["code"] = exc.code
        if exc.code == "INVENTORY_DRIFT":
            report["verification"] = "CONTRADICTED"
    return report


def lab_change(agent: PacketTracerAgent, name: str, args: dict) -> dict:
    """Submit at most one lab mutation, then verify the exact inventory delta.

    The port binds request bytes. This layer additionally checks the pinned
    agent, contiguous sequence and unique operation IDs across all receipts.
    """
    return _execute(agent, name if type(name) is str else "", args)


def lab_reconcile(agent: PacketTracerAgent) -> dict:
    """Compare ownership with current topology and suggest ordered cleanup.

    This never sends mutations, settles a lost receipt or clears a journal.
    Every suggested step needs a fresh lab_change with its own authorization.
    """
    return _execute(agent, None, {})
