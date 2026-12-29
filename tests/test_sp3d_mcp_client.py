"""Offline SP-3D regressions at the MCP client and stored deployment boundaries."""

import asyncio
import hashlib
import inspect
import json
import re
from collections import Counter
from functools import partial

import pytest
import test_public_dhcp_cohort as dhcp
import test_service_tools_surface as surface
import test_sp3a_public as mail
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session
from mcp.types import TextContent
from service_entry_fixture import FINGERPRINT, deployed_topology, intent_json
from test_stage3a4_offline_adversarial_matrix import (
    _double_port_inventory,
    _GenericPhysicalRuntime,
)

from packet_tracer_mcp.adapters.cli.sp2_public_qualification import sp2_public_contract
from packet_tracer_mcp.adapters.mcp import (
    deployment_tools,
    service_tools,
    tool_registry,
)
from packet_tracer_mcp.adapters.mcp.public_surface import PublicMcpSurface
from packet_tracer_mcp.application.use_cases.deploy_enterprise_topology import (
    EnterprisePhysicalTopologyDeployer,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import (
    DeploymentManifest,
    build_deployment_manifest,
)
from packet_tracer_mcp.domain.enterprise.models.service_entry import ServiceEntryRefusal
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ServiceVerificationKind,
)
from packet_tracer_mcp.infrastructure.execution.runtime_inventory import (
    normalize_runtime_inventory,
)
from packet_tracer_mcp.infrastructure.persistence.deployment_manifest_store import (
    DeploymentManifestStore,
)
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    ServiceRunRecordStore,
)


def _descriptors(tools):
    rows = [
        (
            tool.name,
            inspect.cleandoc(tool.description)
            if tool.description is not None
            else None,
            tool.inputSchema,
            tool.outputSchema,
        )
        for tool in tools
    ]
    return json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()


@pytest.mark.parametrize(
    "profile,count,expected",
    [
        (
            PublicMcpSurface.ENTERPRISE,
            64,
            "59b7fd074e6c5129fe4c42fef90b85f843d155b080aba0bc9c2b9bd80908eed9",
        ),
        (
            PublicMcpSurface.DEVELOPER_CAPABILITY_INVESTIGATION,
            65,
            "f880c3b990efb9f6bf046cebb4fccfd0a786752040b4db4a66dfbf65542a4bfa",
        ),
    ],
)
def test_sdk_descriptor_contract(profile, count, expected):
    """Preserve the ordered public descriptions and schemas measured on cdd007d."""
    server = FastMCP("sp3d-descriptors")
    tool_registry.register_tools(server, public_surface=profile)

    async def read():
        async with create_connected_server_and_client_session(server) as client:
            return await client.list_tools()

    page = asyncio.run(read())
    assert page.nextCursor is None
    assert len(page.tools) == len({tool.name for tool in page.tools}) == count
    canonical = _descriptors(page.tools)
    assert hashlib.sha256(canonical).hexdigest() == expected


async def _call(server, name, arguments):
    async with create_connected_server_and_client_session(server) as client:
        tools = (await client.list_tools()).tools
        names = [item.name for item in tools]
        assert {"pt_mail_status", "pt_request_mail"}.isdisjoint(names)
        [services] = [item for item in tools if item.name == surface.TOOL_NAME]
        assert set(services.inputSchema["properties"]) == {
            "intent_json",
            "deployment_id",
            "packet_tracer_version",
            "run_label",
        }
        answer = await client.call_tool(name, arguments)
    assert not answer.isError
    [text] = answer.content
    assert isinstance(text, TextContent)
    if answer.structuredContent != {"result": text.text}:
        pytest.fail("The MCP structured and text results diverged")
    return text.text


@pytest.mark.parametrize("channel", ["http", "file"])
def test_general_client_reads_configuration_only(
    monkeypatch, tmp_path, caplog, channel
):
    """The client receives a typed outcome without any mail authority or secrets."""
    server, bridge, engine = mail._registered(monkeypatch, tmp_path, channel=channel)
    intent = mail._configuration()
    arguments = {
        "intent_json": intent,
        "deployment_id": surface.DEPLOYMENT_ID,
        "packet_tracer_version": surface.BACKEND_VERSION,
    }
    answer = asyncio.run(_call(server, surface.TOOL_NAME, arguments))
    mail._check_privacy(tmp_path, caplog, intent, answer, engine)
    mail._assert_no_transmission(engine)
    result = json.loads(answer)
    stored = ServiceRunRecordStore(tmp_path).load(
        surface.DEPLOYMENT_ID, result["run_id"]
    )
    assert result["refusal_code"] == stored.refusal_code.value
    if channel == "file":
        assert stored.refusal_code is ServiceEntryRefusal.SECRET_TRANSPORT_UNAVAILABLE
        assert not (bridge.send_payloads or bridge.dispatch_payloads or engine.scripts)
        return
    assert stored.refusal_code is ServiceEntryRefusal.NONE
    assert result["transport"] == stored.transport == "http"
    statuses = {
        row["service_type"]: (row["direct_readback_status"], row["usability_status"])
        for row in result["services"]
    }
    for service in ("smtp", "pop3"):
        readback, usability = statuses[service]
        assert readback == "verified" and usability != "verified"


@pytest.mark.parametrize("deployed", ["file", "http"])
@pytest.mark.parametrize("channel", ["file", "http"])
def test_sdk_compares_the_deployed_channel_before_e5(
    monkeypatch, tmp_path_factory, deployed, channel
):
    """Static DNS and HTTP admit either channel when it matches the stored deployment."""
    tmp_path = tmp_path_factory.mktemp("a8")
    server, bridge = surface._registered_product_simulation(
        monkeypatch, tmp_path, channel=channel
    )
    topology, inventory = deployed_topology()
    observed = FINGERPRINT.model_copy(
        update={"bridge_transport": channel, "runtime_mode": "logical-workspace"}
    )
    manifest = build_deployment_manifest(
        topology,
        inventory,
        deployment_id=surface.DEPLOYMENT_ID,
        fingerprint=observed.model_copy(update={"bridge_transport": deployed}),
    )
    manifests = DeploymentManifestStore(tmp_path / "m")
    manifests.save_verified(manifest)
    monkeypatch.setattr(service_tools, "DeploymentManifestStore", lambda: manifests)
    arguments = {
        "intent_json": intent_json(),
        "deployment_id": manifest.deployment_id,
        "packet_tracer_version": surface.BACKEND_VERSION,
        "run_label": "offline transport",
    }
    result = json.loads(asyncio.run(_call(server, surface.TOOL_NAME, arguments)))
    record = ServiceRunRecordStore(tmp_path).load(
        manifest.deployment_id, result["run_id"]
    )
    assert record.bound and record.manifest_hash == manifest.semantic_hash
    assert record.environment_fingerprint_hash == observed.semantic_hash
    assert result["transport"] == record.transport == channel
    assert result["refusal_code"] == record.refusal_code.value
    if channel == deployed:
        assert result["status"] == record.status.value == "verified"
        assert record.refusal_code is ServiceEntryRefusal.NONE
        assert bridge.inventory_requests and bridge.send_payloads
        return
    assert result["status"] == record.status.value == "refused"
    assert record.refusal_code is ServiceEntryRefusal.ENVIRONMENT_FINGERPRINT_MISMATCH
    assert record.admission.refusals[-1].step == "A8"
    assert not (
        bridge.inventory_requests or bridge.send_payloads or bridge.dispatch_payloads
    )
    assert record.configuration_result is None and record.service_result is None
    assert not record.e5_effect_scope.mutated and not record.e5_effect_uncertain


def _deploy_file(monkeypatch, tmp_path, contract, missing=None):
    """Exercise the registered v2 deployer with simulated observations and real storage."""
    server, bridge = surface._registered_product_simulation(
        monkeypatch, tmp_path, channel="file"
    )
    inventory = normalize_runtime_inventory(
        [target.model_dump(mode="json") for target in contract.inventory]
    )
    by_name = {item.device_name: item for item in inventory}

    class Physical(_GenericPhysicalRuntime):
        def observe_device(self, device):
            target = by_name[device.name]
            return (
                super()
                .observe_device(device)
                .model_copy(
                    update={
                        "interfaces": target.interfaces,
                        "runtime_identifier_stable": False,
                        "runtime_identifier": "",
                        "runtime_fingerprint": target.runtime_fingerprint,
                    }
                )
            )

    def health(script, timeout):
        [marker] = re.findall(r"__PT_MCP_HEALTH_FILE_\d+", script)
        return marker

    complete = _double_port_inventory(contract.topology)

    def inventory_for(model, **kwargs):
        reading = complete(model, **kwargs)
        return reading if model != missing else reading.model_copy(update={"ports": []})

    monkeypatch.setattr(
        deployment_tools,
        "EnterprisePhysicalTopologyDeployer",
        partial(EnterprisePhysicalTopologyDeployer, port_inventory=inventory_for),
    )
    store = DeploymentManifestStore(tmp_path / "m")
    physical = Physical().bind(contract.topology)
    monkeypatch.setattr(bridge, "send_and_wait", health)
    monkeypatch.setattr(
        deployment_tools, "PacketTracerPhysicalTopologyRuntime", lambda _: physical
    )
    monkeypatch.setattr(deployment_tools, "DeploymentManifestStore", lambda: store)
    arguments = {
        "plan_json": contract.topology.model_dump_json(),
        "packet_tracer_version": dhcp.BUILD,
    }
    answer = asyncio.run(_call(server, "pt_live_deploy", arguments))
    if missing:
        assert "port_evidence_unavailable" in answer and missing in answer
        assert not physical.calls
        assert not list(store.base_dir.rglob("*.json"))
        return None
    assert answer.startswith("[OK]"), answer
    [path] = store.base_dir.rglob("*.json")
    manifest = DeploymentManifest.model_validate_json(path.read_bytes())
    assert store.latest_by_deployment_id(manifest.deployment_id) == manifest
    assert manifest.deployment_id != contract.manifest.deployment_id
    assert manifest.environment_fingerprint.bridge_transport == "file"
    assert manifest.physical_topology_hash == contract.topology.physical_topology_hash
    assert len(manifest.bindings) == 18
    assert len(manifest.link_bindings) == 17
    return manifest


@pytest.mark.parametrize("model", ["Server-PT", "2911"])
def test_incomplete_inventory_blocks_physical_deployment(monkeypatch, tmp_path, model):
    """A missing model inventory blocks every effect and manifest publication."""
    contract = sp2_public_contract(dhcp.BUILD, "sp3d-offline", capacity=False)
    assert contract is not None
    _deploy_file(monkeypatch, tmp_path, contract, missing=model)


@pytest.mark.parametrize("channel", ["file", "http"])
def test_mixed_profile_uses_the_observed_deployment(
    monkeypatch, tmp_path_factory, channel
):
    """A public file deployment admits its eleven clients only on the bound channel."""
    tmp_path = tmp_path_factory.mktemp("sdk")
    contract = sp2_public_contract(dhcp.BUILD, "sp3d-offline", capacity=False)
    assert contract is not None
    manifest = _deploy_file(monkeypatch, tmp_path, contract)
    _, clients, reference = dhcp._cohort(capacity=False)

    def invoke(server, arguments):
        return asyncio.run(_call(server, surface.TOOL_NAME, arguments))

    result, record, transcript, campus, _ = dhcp._run(
        tmp_path,
        monkeypatch,
        (contract, clients, reference),
        grants=None,
        channel=channel,
        manifest=manifest,
        invoke=invoke,
    )
    assert result["deployment_id"] == record.deployment_id == manifest.deployment_id
    assert result["refusal_code"] == record.refusal_code.value
    if channel == "http":
        # The file-only grant is unavailable at A7, before fingerprint comparison.
        assert result["status"] == "refused"
        assert record.refusal_code is ServiceEntryRefusal.COMPOSITION_FAILED
        assert record.admission.refusals[-1].step == "A7"
        assert record.configuration_result is None
        assert not (transcript or campus.helpers)
        return
    assert result["status"] == record.status.value == "verified"
    assert result["transport"] == record.transport == "file"
    assert campus.helpers == {
        ("BR1-EDGE-RTR-01", "GigabitEthernet0/2"): "10.80.1.10",
        ("BR2-EDGE-RTR-01", "GigabitEthernet0/1"): "10.80.1.10",
    }
    assert len(record.clients) == len(clients) == 11
    assert {row.deployed_name for row in record.clients} == set(clients)
    assert record.capability_snapshot.catalog_hash == contract.catalog_hash
    assert result["clients"] == [
        client.model_dump(mode="json") for client in record.clients
    ]
    assert Counter(clients.values()) == {"serverPool": 5, "BR1_DATA": 3, "BR2_DATA": 3}
    expected = {
        item.id: (item.service_id, item.client_device_name)
        for item in contract.service_plan.verification_expectations
        if item.kind is ServiceVerificationKind.DHCP_LEASE
    }
    assert len(expected) == len(clients)
    claim = "attributed_to_effective_server_pool"
    for client in record.clients:
        [(service, check)] = [
            (service, check)
            for service, outcome in client.results.items()
            for check in outcome.checks
            if check.kind is ServiceVerificationKind.DHCP_LEASE
        ]
        assert expected[check.expectation_id] == (service, client.deployed_name)
        assert check.claim_level == claim
        assert (
            check.required and check.fresh_evidence and check.status.value == "verified"
        )
    rows = [
        item
        for item in record.service_result.verification_results
        if item.expectation_id in expected or item.claim_level == claim
    ]
    assert sorted(row.expectation_id for row in rows) == sorted(expected)
    for row in rows:
        service, name = expected[row.expectation_id]
        assert row.service_id == service and row.status.value == "verified"
        assert row.fresh_evidence and row.claim_level == claim
        assert row.observed["effective_pool_name"] == clients[name]


@pytest.mark.parametrize(
    "field", ["indent", "body", "relative", "order", "input", "output", "missing"]
)
def test_descriptor_normalization_is_limited_to_docstring_layout(field):
    """Ignore common source indentation while retaining significant content."""
    from types import SimpleNamespace

    first = SimpleNamespace(
        name="first",
        description="\n    Name\n      Example\n    ",
        inputSchema={},
        outputSchema=None,
    )
    second = SimpleNamespace(
        name="second", description=None, inputSchema={}, outputSchema=None
    )
    tools = [first, second]
    before = _descriptors(tools)
    first.description = "\nName\n  Example\n"
    if field == "body":
        first.description = "Name\n  Other"
    if field == "relative":
        first.description = "Name\n Example"
    if field == "order":
        tools.reverse()
    if field == "input":
        first.inputSchema = {"type": "object"}
    if field == "output":
        first.outputSchema = {}
    if field == "missing":
        second.description = ""
    assert (_descriptors(tools) == before) is (field == "indent")
