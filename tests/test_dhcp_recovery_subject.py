"""A recovery reading counts only for the server and tables that were requested."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from packet_tracer_mcp.adapters.cli.sp2_mixed_qualification import (
    sp2_mixed_product_contract,
)
from packet_tracer_mcp.application.use_cases.dhcp_recovery_census import (
    DhcpRecoveryCensusTarget,
)
from packet_tracer_mcp.application.use_cases.recover_dhcp_clients import (
    recover_dhcp_clients,
)
from packet_tracer_mcp.domain.enterprise.models.execution import (
    DispatchFact,
    ResultFact,
)
from packet_tracer_mcp.domain.enterprise.services.service_qualification_evidence import (
    ProbeReading,
)
from packet_tracer_mcp.domain.enterprise.services.sp2_eligible_acquisition import (
    classify_recovery_clients,
)

ARCHIVE = Path(__file__).parents[1] / "data/services/sp2-evidence-archive"


def _target(server: str) -> DhcpRecoveryCensusTarget:
    contract = sp2_mixed_product_contract("9.0.1.0858", "recovery-subject")
    names = {
        item.semantic_device_id: server
        if item.model == "Server-PT"
        else f"deployed-{index}"
        for index, item in enumerate(contract.manifest.bindings)
    }
    server_id = next(
        item.semantic_device_id
        for item in contract.manifest.bindings
        if item.model == "Server-PT"
    )
    return DhcpRecoveryCensusTarget.from_plan(contract.service_plan, server_id, names)


def _reading(step: str, payload: dict) -> ProbeReading:
    return ProbeReading(
        step, DispatchFact.ACCEPTED, ResultFact.CORRELATED, True, payload
    )


def _payloads(target: DhcpRecoveryCensusTarget) -> dict[str, dict]:
    """Build the four replies of a server whose clients are all link-local."""
    pools = {item.effective_pool_name: item for item in target.client_pools.values()}
    clients = [
        {
            "device": name,
            "interface": port,
            "found": True,
            "port_found": True,
            "mode": True,
            "mode_type": "boolean",
            "mac": f"0011.2233.{index:04x}",
            "ipv4": f"169.254.1.{index + 1}",
            "netmask": "255.255.0.0",
            "lease_time": "",
            "error": "",
        }
        for index, (name, port) in enumerate(target.clients)
    ]
    exclusions = sorted(
        {
            (item.start, item.end)
            for pool in pools.values()
            for item in pool.excluded_ranges
        }
    )
    head = {
        "device": target.server,
        "interface": target.interface,
        "found": True,
        "process_found": True,
        "error": "",
    }
    return {
        "clients": {"clients": clients},
        "bindings": {
            "clients": [
                {
                    "device": row["device"],
                    "found": True,
                    "port_found": True,
                    "ipv4": row["ipv4"],
                    "netmask": row["netmask"],
                    "gateway_reads": [{"api": True, "value": "0.0.0.0", "error": ""}],
                    "dns_api": True,
                    "dns_server": "0.0.0.0",
                    "dns_error": "",
                    "error": "",
                }
                for row in clients
            ]
        },
        "server": {
            **head,
            "enabled": True,
            "enabled_type": "boolean",
            "pool_count": len(pools),
            "truncated": False,
            "pools": [
                {
                    "name": name,
                    "network": pool.network,
                    "mask": pool.netmask,
                    "gateway": pool.gateway,
                    "dns": pool.dns_server,
                    "start": pool.lease_start,
                    "end": pool.lease_end,
                    "max": pool.max_users,
                }
                for name, pool in pools.items()
            ],
            "excluded_count": len(exclusions),
            "exclusions": [{"start": a, "end": b} for a, b in exclusions],
        },
        "leases": {
            **head,
            "pools": [_table(name, window) for name, window in target.pool_windows],
        },
    }


def _table(name: str, window: int) -> dict:
    return {
        "requested": name,
        "found": True,
        "name": name,
        "max": window - 2,
        "max_type": "number",
        "window": window,
        "error": "",
        "scan_error": "",
        "entries": [
            {"index": index, "return_kind": "null", "error": "", "row": None}
            for index in range(window)
        ],
    }


def _eligible(target, payloads):
    sample, server = target.assemble(
        1, {step: _reading(step, payload) for step, payload in payloads.items()}
    )
    return classify_recovery_clients(
        target.client_pools, sample, server, target.subject
    )


def _starts(target, payloads) -> int:
    """Count what the recovery loop would dispatch for one census."""
    dispatched = []
    clients = {
        name: SimpleNamespace(
            lease=SimpleNamespace(id=f"lease/{name}"),
            action=SimpleNamespace(
                interface=port,
                model_copy=lambda update, name=name: SimpleNamespace(
                    id=name, model_dump=lambda mode: {}, **update
                ),
            ),
        )
        for name, port in target.clients
    }

    def lose(actions):
        dispatched.extend(actions)
        raise TimeoutError

    recover_dhcp_clients(
        target,
        clients,
        read_census=lambda _target, index: target.assemble(
            index, {step: _reading(step, item) for step, item in payloads.items()}
        ),
        forwarding_ready=lambda _identifier: True,
        persist=lambda _event: True,
        apply_actions=lose,
        nonce=lambda: "nonce",
    )
    return len(dispatched)


@pytest.mark.parametrize("server", ["HQ-DEFAULT-DNS-01", "core services", "srv.9"])
def test_the_bound_server_name_is_the_only_one_that_matters(server):
    """A deployment may name its server freely (S12)."""
    target = _target(server)
    cohort = _eligible(target, _payloads(target))
    assert cohort.causes == ()
    assert len(cohort.eligible) == len(target.clients) == 11
    assert _starts(target, _payloads(target)) == 1


@pytest.mark.parametrize("field", ["device", "interface"])
def test_a_policy_from_another_subject_starts_no_client(field):
    """The policy must come from the bound server and port (S12)."""
    target = _target("srv-1")
    payloads = _payloads(target)
    payloads["server"][field] = "HQ-DEFAULT-DNS-01"
    assert _eligible(target, payloads).eligible == ()
    assert _starts(target, payloads) == 0


def _change(path, value):
    def apply(leases):
        node = leases
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value

    return apply


def _shorten(leases):
    for pool in leases["pools"]:
        pool["window"] = 2
        pool["entries"] = pool["entries"][:2]


def _lengthen(leases):
    pool = leases["pools"][0]
    pool["window"] += 1
    pool["entries"].append({**pool["entries"][-1], "index": pool["window"] - 1})


REFUSED_REPLIES = {
    "another server": _change(["device"], "foreign"),
    "server not named": lambda leases: leases.pop("device"),
    "another port": _change(["interface"], "FastEthernet9"),
    "port not named": lambda leases: leases.pop("interface"),
    "device not found": _change(["found"], False),
    "process not found": _change(["process_found"], False),
    "process unknown": lambda leases: leases.pop("process_found"),
    "reported error": _change(["error"], "boom"),
    "error unknown": lambda leases: leases.pop("error"),
    "all windows shortened": _shorten,
    "one window lengthened": _lengthen,
    "capacity changed": _change(["pools", 0, "max"], 999),
    "capacity absent": lambda leases: leases["pools"][0].pop("max"),
    "capacity not an integer": _change(["pools", 0, "max"], True),
    "pool missing": lambda leases: leases["pools"].pop(),
    "pool repeated": lambda leases: leases["pools"].append(
        copy.deepcopy(leases["pools"][0])
    ),
    "pool not requested": lambda leases: leases["pools"].append(_table("other", 4)),
    "pool entry malformed": lambda leases: leases["pools"].append(None),
}


@pytest.mark.parametrize("case", REFUSED_REPLIES)
def test_a_reply_for_other_tables_proves_no_absence(case):
    """Neither identity, window nor capacity may differ from the request (S11)."""
    target = _target("srv-1")
    payloads = _payloads(target)
    assert _starts(target, payloads) == 1
    REFUSED_REPLIES[case](payloads["leases"])
    cohort = _eligible(target, payloads)
    assert cohort.eligible == ()
    assert any(cause.startswith("pool_unscanned:") for cause in cohort.causes)
    assert _starts(target, payloads) == 0


SEALED = [
    ("e12", "record/*.json", 12, 11),
    ("e18", "data/services/qualification/sp2-capacity-product/*.json", 55, 54),
]


@pytest.mark.parametrize(("episode", "pattern", "count", "clients"), SEALED)
def test_every_sealed_native_census_is_still_accepted(episode, pattern, count, clients):
    """Replay the local E12 and E18 replies; the archive is not in Git."""
    found = list((ARCHIVE / episode).glob(pattern))
    if not found:
        pytest.skip("the sealed archive exists only on the governed computer")
    record = json.loads(found[0].read_text(encoding="utf-8"))
    frames = [
        frame
        for item in record["measurements"]
        for frame in item["facts"].get("recovery_censuses", [])
    ]
    assert len(frames) == count
    target = _sealed_target(clients)
    for position, frame in enumerate(frames):
        payloads = {step: read["payload"] for step, read in frame["reads"].items()}
        sample, server = target.assemble(
            position + 1,
            {step: _reading(step, payload) for step, payload in payloads.items()},
        )
        cohort = classify_recovery_clients(
            target.client_pools, sample, server, target.subject
        )
        assert cohort.causes == ()
        assert len(cohort.eligible) == clients - position
        assert list(cohort.observations.values()).count("assigned_observer") == position


@pytest.mark.parametrize(
    ("episode", "clients"), [("e24", 11), ("e25", 54), ("e26", 11), ("e27", 54)]
)
def test_the_sealed_final_state_is_still_accepted(episode, clients):
    """E24 to E27 kept no raw census, so their final facts are put in its shape.

    The found flags of the lease reply and the client port come from the request:
    those records did not keep them.
    """
    found = list(
        (ARCHIVE / episode).glob("data/services/qualification/*/sp2-public-*.json")
    )
    if not found:
        pytest.skip("the sealed archive exists only on the governed computer")
    record = json.loads(found[0].read_text(encoding="utf-8"))
    [facts] = [
        item["facts"] for item in record["measurements"] if "scans" in item["facts"]
    ]
    target = _sealed_target(clients)
    ports = dict(target.clients)
    payloads = {
        "clients": {
            "clients": [
                {
                    **row,
                    "device": name,
                    "interface": ports[name],
                    "found": row["observed"],
                    "port_found": row["observed"],
                    "mode_type": type(row["mode"]).__name__.replace("bool", "boolean"),
                    "error": row["cause"],
                }
                for name, row in facts["client_readings"].items()
            ]
        },
        "bindings": {"clients": facts["client_bindings"]},
        "server": facts["server"],
        "leases": {
            "device": target.subject.device,
            "interface": target.subject.interface,
            "found": True,
            "process_found": True,
            "error": "",
            "pools": [
                {
                    "requested": name,
                    "found": True,
                    "name": name,
                    "max": scan["capacity"],
                    "max_type": "number",
                    "window": scan["window"],
                    "entries": scan["entries"],
                    "error": "",
                    "termination": f"end_{scan['termination']}",
                    "row_indices": [row["index"] for row in scan["rows"]],
                    "reader_provenance": scan["reader_provenance"],
                    **scan["end_observation"],
                }
                for name, scan in facts["scans"].items()
            ],
        },
    }
    # That final reading did not ask for the exclusions, and nothing else is
    # missing. The planned ones are filled in only to judge the clients.
    assert "exclusions" not in facts["server"]
    assert _judge(target, payloads).causes == (
        "server_exclusions_changed_or_unobserved",
    )
    planned = _payloads(target)["server"]
    payloads["server"] = {
        **facts["server"],
        "excluded_count": planned["excluded_count"],
        "exclusions": planned["exclusions"],
    }
    cohort = _judge(target, payloads)
    assert cohort.causes == ()
    assert list(cohort.observations.values()) == ["assigned_observer"] * clients


def _judge(target: DhcpRecoveryCensusTarget, payloads: dict[str, dict]):
    sample, server = target.assemble(
        1, {step: _reading(step, payload) for step, payload in payloads.items()}
    )
    return classify_recovery_clients(
        target.client_pools, sample, server, target.subject
    )


def _sealed_target(clients: int) -> DhcpRecoveryCensusTarget:
    from packet_tracer_mcp.adapters.cli.sp2_mixed_qualification import (
        sp2_capacity_product_contract,
    )

    factory = (
        sp2_mixed_product_contract if clients == 11 else sp2_capacity_product_contract
    )
    contract = factory("9.0.1.0858", "sealed-replay")
    server_id = next(
        item.semantic_device_id
        for item in contract.manifest.bindings
        if item.model == "Server-PT"
    )
    names = {
        item.semantic_device_id: item.deployed_name
        for item in contract.manifest.bindings
    }
    return DhcpRecoveryCensusTarget.from_plan(contract.service_plan, server_id, names)
