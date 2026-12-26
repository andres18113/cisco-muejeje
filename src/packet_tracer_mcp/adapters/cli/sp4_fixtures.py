"""Compose SP-4 public acceptance inputs with the production enterprise planners."""

import json
from hashlib import sha256
from typing import Any

from ...application.server_service_qualification.contracts import Sp4Fixture
from ...application.use_cases.compose_enterprise_reference import (
    compose_enterprise_reference,
)
from ...application.use_cases.prepare_server_pt_commissioning import SERVER_PT_BUILD
from ...domain.enterprise.models.configuration import SetEndpointStaticAddress
from ...domain.enterprise.models.configuration_runtime import RuntimeConfigurationTarget
from ...domain.enterprise.models.deployment import (
    EnvironmentFingerprint,
    build_deployment_manifest,
)
from ...domain.enterprise.models.intent import EnterpriseIntent
from ...domain.enterprise.models.service_qualification import (
    sp1_run_parameters,
    sp1_topology_intent,
)
from ...domain.models.plans import TopologyPlan
from ...infrastructure.catalog.service_capabilities import (
    packet_tracer_service_capabilities,
)


def _topology_intent(episode: int, run_id: str) -> dict[str, Any]:
    intent = sp1_topology_intent(sp1_run_parameters(run_id).address_space)
    intent["name"] = f"SP4-E{episode}"
    for site in intent["sites"]:
        site["endpoints"][0]["count"] = 1
    if episode == 1:
        hq = intent["sites"][0]
        intent["sites"] = [hq]
        hq.pop("uplinks")
        # Select an evidenced inter-VLAN gateway during physical design.
        # E5 supplies the concrete addresses for the final requirements.
        hq["services"] = [
            {"name": "sp4-https-https", "service_type": "https", "verify_by_name": True}
        ]
        user, dns, web = hq.pop("endpoints")
        web["count"] = 3
        groups = [
            {"name": "data", "requirements": [user]},
            {
                "name": "servers",
                "requirements": [dns, web, dict(user, segment_role="servers")],
            },
        ]
        zone = {"name": "lab", "endpoint_groups": groups}
        hq["buildings"] = [{"name": "HQ", "floors": [{"name": "A", "zones": [zone]}]}]
    return intent


def _inventory(topology: TopologyPlan) -> tuple[RuntimeConfigurationTarget, ...]:
    ports: dict[str, set[str]] = {d.id: set() for d in topology.devices}
    for link in topology.links:
        ports[link.device_a_id].add(link.port_a)
        ports[link.device_b_id].add(link.port_b)
    return tuple(
        RuntimeConfigurationTarget(
            device_name=d.name, model=d.model, interfaces=sorted(ports[d.id])
        )
        for d in topology.devices
    )


def sp4_fixture(episode: int, build: str, run_id: str) -> Sp4Fixture:
    """Derive the intent from E5 addresses, then recompose with default catalogs.

    Inventory and manifest describe the expected deployment only. The launcher
    must still verify physical deployment before invoking the registered tool.
    """
    if type(episode) is not int or episode not in (1, 2):
        raise ValueError("Unknown SP-4 episode.")
    if build != SERVER_PT_BUILD or not run_id.strip():
        raise ValueError("SP-4 requires its measured build and a run ID.")
    intent = _topology_intent(episode, run_id)

    def compose(**kwargs: Any):
        result = compose_enterprise_reference(
            EnterpriseIntent.model_validate(intent),
            packet_tracer_version=build,
            **kwargs,
        )
        if result.issues or result.topology is None:
            raise ValueError("SP-4 composition failed. " + "; ".join(result.issues))
        return result

    topology = compose().topology
    inventory = _inventory(topology)
    manifest = build_deployment_manifest(
        topology,
        list(inventory),
        fingerprint=EnvironmentFingerprint(
            backend="packet_tracer", backend_version=build
        ),
        deployment_id=f"qualification/{run_id}",
    )
    config = compose(deployment_manifest=manifest).configuration
    if config is None:
        raise ValueError("Missing SP-4 configuration plan.")
    addresses = {
        a.device_name: a.ipv4
        for a in config.actions
        if isinstance(a, SetEndpointStaticAddress)
    }
    ids = {d.name: d.id for d in topology.devices}

    def names(role: str) -> tuple[str, ...]:
        return tuple(
            sorted(d.name for d in topology.devices if d.enterprise_role == role)
        )

    clients = names("user_pc")
    (dns_host,) = names("dns_server")
    modes = ("http", "https", "both") if episode == 1 else ("https",)
    web_hosts = dict(zip(modes, names("web_server"), strict=True))
    if len(clients) != episode + 1 or not set(clients) <= addresses.keys():
        raise ValueError("Missing fixed-address SP-4 clients.")
    selected = [ids[name] for name in clients]
    records = []
    services = []
    stamp = sha256(run_id.encode()).hexdigest()[:12]
    for mode, host in web_hosts.items():
        hostname = f"{mode}.sp4-{stamp}.lab.example"
        records.append({"hostname": hostname, "address": addresses[host]})
        for protocol in ("http", "https") if mode == "both" else (mode,):
            services.append(
                dict(
                    name=f"sp4-{mode}-{protocol}",
                    service_type=protocol,
                    host_device_id=ids[host],
                    address=addresses[host],
                    hostname=hostname,
                    http_content=f"SP4_{stamp}_{mode}",
                    verify_by_name=True,
                    client_device_ids=selected,
                )
            )
    intent["sites"][0]["services"] = [
        dict(
            name="sp4-dns",
            service_type="dns",
            host_device_id=ids[dns_host],
            address=addresses[dns_host],
            nslookup=True,
            dns_records=records,
            client_device_ids=selected,
        ),
        *services,
    ]
    final = compose(
        deployment_manifest=manifest,
        services=True,
        service_capabilities=packet_tracer_service_capabilities(
            build, named_services=True
        ),
    )
    if (
        final.topology != topology
        or final.configuration is None
        or final.services is None
    ):
        raise ValueError("SP-4 service composition changed or lost the deployment.")
    return Sp4Fixture(
        clients=clients,
        dns_host=dns_host,
        web_hosts=web_hosts,
        topology=topology,
        manifest=manifest,
        inventory=inventory,
        configuration_plan=final.configuration,
        service_plan=final.services,
        device_capabilities=final.capabilities,
        service_capabilities=final.service_capabilities,
        intent_json=json.dumps(intent, sort_keys=True),
    )
