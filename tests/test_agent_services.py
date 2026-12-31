"""Exercise the closed endpoint and Server-PT operation registry offline."""

import shutil
import subprocess
from pathlib import Path

import pytest

from packet_tracer_mcp.infrastructure.agent.services import (
    SERVICE_FIELDS,
    SERVICE_READS,
    SERVICE_REFUSALS,
    validate_service,
)

_CASES = {
    "endpoint.observe": {"name": "PC1", "port": "Ethernet0"},
    "service.observe": {"name": "S1", "service": "https"},
    "service.enable": {"name": "S1", "service": "dns"},
    "dhcp.pool.observe": {"name": "S1", "port": "FastEthernet0", "pool": "LAN"},
    "dns.observe": {"name": "S1", "hostname": "pc-a.lab", "address": "192.0.2.1"},
    "dns.add": {"name": "S1", "hostname": "pc-a.lab", "address": "192.0.2.1"},
}


def test_service_schemas_are_closed():
    """Prove both complete coverage and rejection of mixed or nested inputs."""
    assert _CASES.keys() == SERVICE_FIELDS.keys()
    assert SERVICE_READS == {name for name in _CASES if name.endswith(".observe")}
    assert set(SERVICE_REFUSALS) == _CASES.keys() - SERVICE_READS
    for op, args in _CASES.items():
        assert args.keys() == SERVICE_FIELDS[op]
        assert validate_service(op, args)
        for key in ("source", "password", "secret_ref", "secrets"):
            assert not validate_service(op, {**args, key: "unexpected"})
        for key in args:
            for bad in ("", " ", "\n", "x\u007f", "a" * 129, None, [], {}, True, 1):
                assert not validate_service(op, {**args, key: bad})
            assert not validate_service(op, {k: v for k, v in args.items() if k != key})
    for service in ("smtp", "pop3"):
        value = {"name": "mail", "service": service}
        assert validate_service("service.observe", value)
        assert not validate_service("service.enable", value)
    assert not validate_service("mail.send", {})
    assert not validate_service("service.enable", {"name": "S1", "service": "dhcp"})


def test_dns_input_never_supplies_free_form_data():
    """Allow only literal unicast A records for syntactically valid hostnames."""
    for op in ("dns.add", "dns.observe"):
        for bad in (
            ".",
            "x..y",
            "-edge",
            "x-",
            "x.y.",
            "x/y",
            "a" * 64,
            "x y",
            "10.0.0.1",
        ):
            assert not validate_service(op, {**_CASES[op], "hostname": bad})
        for bad in ("10.01.0.1", "127.0.0.1", "224.0.0.1", "0.0.0.0", "::", "x"):
            assert not validate_service(op, {**_CASES[op], "address": bad})


def test_script_engine_services():
    """Run the staged agent registry against typed synthetic IPC objects."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required to exercise the actual ES5 handlers")
    from scripts.build_agent import FILES, SOURCE

    subprocess.run(
        [
            node,
            Path(__file__).with_name("agent_services.js"),
            *(SOURCE / name for name in FILES),
        ],
        timeout=20,
        check=True,
    )
