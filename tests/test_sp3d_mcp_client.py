"""Offline SP-3D regressions at the MCP client and stored deployment boundaries."""

import asyncio
import json
import re
from functools import partial

import pytest
import test_public_dhcp_cohort as dhcp
import test_service_tools_surface as surface
import test_sp3a_public as mail
from mcp.shared.memory import create_connected_server_and_client_session
from mcp.types import TextContent
from test_stage3a4_offline_adversarial_matrix import (
    _double_port_inventory,
    _GenericPhysicalRuntime,
)

from packet_tracer_mcp.adapters.cli.sp2_public_qualification import sp2_public_contract
from packet_tracer_mcp.adapters.mcp import tool_registry
from packet_tracer_mcp.application.use_cases.deploy_enterprise_topology import (
    EnterprisePhysicalTopologyDeployer,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import DeploymentManifest
from packet_tracer_mcp.domain.enterprise.models.service_entry import ServiceEntryRefusal
from packet_tracer_mcp.infrastructure.execution.runtime_inventory import (
    normalize_runtime_inventory,
)
from packet_tracer_mcp.infrastructure.persistence.deployment_manifest_store import (
    DeploymentManifestStore,
)
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    ServiceRunRecordStore,
)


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
        tool_registry,
        "EnterprisePhysicalTopologyDeployer",
        partial(EnterprisePhysicalTopologyDeployer, port_inventory=inventory_for),
    )
    store = DeploymentManifestStore(tmp_path / "m")
    physical = Physical().bind(contract.topology)
    monkeypatch.setattr(bridge, "send_and_wait", health)
    monkeypatch.setattr(
        tool_registry, "PacketTracerPhysicalTopologyRuntime", lambda _: physical
    )
    monkeypatch.setattr(tool_registry, "DeploymentManifestStore", lambda: store)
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
    assert len(campus.helpers) == 2
    assert len(record.clients) == len(clients) == 11
    assert {row.deployed_name for row in record.clients} == set(clients)
    assert record.capability_snapshot.catalog_hash == contract.catalog_hash
