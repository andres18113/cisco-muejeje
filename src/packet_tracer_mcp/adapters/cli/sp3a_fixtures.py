"""Plan SP-3A configuration-only mail labs with production enterprise catalogs."""

import json
import re
from dataclasses import dataclass
from hashlib import sha256
from typing import Any

from packet_tracer_mcp.adapters.cli.sp4_fixtures import _inventory
from packet_tracer_mcp.application.server_service_qualification.contracts import (
    Q3ProductContract,
)
from packet_tracer_mcp.application.use_cases.compose_enterprise_reference import (
    compose_enterprise_reference,
)
from packet_tracer_mcp.application.use_cases.mail_setup import (
    mail_setup_episode,
    private_mail_domain,
)
from packet_tracer_mcp.application.use_cases.prepare_server_pt_commissioning import (
    SERVER_PT_BUILD,
)
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    SetEndpointStaticAddress,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import (
    EnvironmentFingerprint,
    build_deployment_manifest,
)
from packet_tracer_mcp.domain.enterprise.models.intent import EnterpriseIntent
from packet_tracer_mcp.domain.enterprise.models.service_qualification import (
    sp1_run_parameters,
    sp1_topology_intent,
)
from packet_tracer_mcp.infrastructure.catalog.service_capabilities import (
    packet_tracer_service_capabilities,
)


@dataclass(frozen=True, kw_only=True)
class Sp3aFixture(Q3ProductContract):
    """Expected lab only. The operator must verify the deployed manifest."""

    clients: tuple[str, ...]
    mail_host: str
    domain: str
    secret_refs: tuple[str, ...]
    private_a1: bool = False
    private_routed_pair: tuple[str, str] | None = None


def _topology_intent(episode: int, run_id: str) -> dict[str, Any]:
    intent = sp1_topology_intent(sp1_run_parameters(run_id).address_space)
    intent["name"] = f"SP3-A{episode}"
    hq = intent["sites"][0]
    for site in intent["sites"]:
        site["endpoints"][0]["count"] = 2 if episode == 1 else 3
    users, server, _ = hq["endpoints"]
    server["role"] = "server"
    hq["endpoints"] = [users, server]
    if episode != 3:
        intent["sites"] = [hq]
        hq.pop("uplinks")
    if episode == 1:
        intent["internet_required"] = False
        users["segment_role"] = "servers"
    if episode == 2:
        hq.pop("endpoints")
        groups = [
            {"name": "data", "requirements": [users]},
            {
                "name": "servers",
                "requirements": [server, dict(users, segment_role="servers")],
            },
        ]
        zone = {"name": "lab", "endpoint_groups": groups}
        hq["buildings"] = [{"name": "HQ", "floors": [{"name": "A", "zones": [zone]}]}]
    # The gateway selection needs the service types before addresses exist.
    hq["services"] = [
        {
            "name": f"sp3a-{kind}",
            "service_type": kind,
            "verification_mode": "state_only",
        }
        for kind in ("smtp", "pop3")
    ]
    return intent


def sp3a_fixture(
    episode: int,
    build: str,
    run_id: str,
    *,
    private_a1: bool = False,
    private_routed_pair: tuple[str, str] | None = None,
) -> Sp3aFixture:
    """Bind each static PC to its own opaque credential and the server's E5 IP."""
    if type(episode) is not int or episode not in (1, 2, 3):
        raise ValueError("Unknown SP-3A episode.")
    if build != SERVER_PT_BUILD or not run_id.strip():
        raise ValueError("SP-3A requires the target build and a run ID.")
    if type(private_a1) is not bool or (
        private_a1 and (episode != 1 or not re.fullmatch(r"sp3c-a1-[0-9]{2,6}", run_id))
    ):
        raise ValueError("Private mail setup requires a dedicated SP-3C A1 scope.")
    if private_routed_pair is not None and (
        private_a1 or mail_setup_episode(run_id, private_routed_pair) != episode
    ):
        raise ValueError("Private routed mail requires the matching A2 or A3 lab.")
    return _compose_mail_lab(
        episode,
        build,
        run_id,
        (2, 6, 9)[episode - 1],
        private_a1=private_a1,
        private_routed_pair=private_routed_pair,
    )


def mail_exchange_fixture(count: int, job: str) -> Sp3aFixture:
    """Compile only product mail profiles, separate from historical campaign grants."""
    if type(count) is not int or count not in (2, 3, 6, 9, 20):
        raise ValueError("Unknown exchange size.")
    if type(job) is not str or not re.fullmatch("[a-f0-9]{32}", job):
        raise ValueError("Invalid job identity.")
    episode = {6: 2, 9: 3}.get(count, 1)
    return _compose_mail_lab(
        episode, SERVER_PT_BUILD, "exchange-" + job, count, public=True
    )


def _compose_mail_lab(
    episode: int,
    build: str,
    run_id: str,
    count: int,
    *,
    public: bool = False,
    private_a1: bool = False,
    private_routed_pair: tuple[str, str] | None = None,
) -> Sp3aFixture:
    intent = _topology_intent(episode, run_id)
    if episode == 1:
        intent["sites"][0]["endpoints"][0]["count"] = count

    def compose(**kwargs: Any):
        result = compose_enterprise_reference(
            EnterpriseIntent.model_validate(intent),
            packet_tracer_version=build,
            **kwargs,
        )
        if result.issues or result.topology is None:
            raise ValueError("SP-3A composition failed. " + "; ".join(result.issues))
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
        raise ValueError("Missing SP-3A configuration plan.")
    addresses = {
        a.device_name: a.ipv4
        for a in config.actions
        if isinstance(a, SetEndpointStaticAddress)
    }
    ids = {d.name: d.id for d in topology.devices}
    clients = tuple(sorted(d.name for d in topology.devices if d.model == "PC-PT"))
    (host,) = (d.name for d in topology.devices if d.model == "Server-PT")
    if len(clients) != count or {host, *clients} != addresses.keys():
        raise ValueError("Missing fixed-address SP-3A participants.")

    suffix = sha256(run_id.encode()).hexdigest()[:12]
    domain = f"sp3a-a{episode}-{suffix}.lab.example"
    if public:
        clients = tuple(
            sorted(clients, key=lambda name: (not name.startswith("HQ-"), name))
        )
        # The native dialog requires a short two-label address domain.
        # Both servers are addressed by private IP in the disposable topology.
        domain = (
            "x"
            + suffix.translate(str.maketrans("0123456789abcdef", "abcdefghijklmnop"))
            + ".com"
        )
    if private_a1 or private_routed_pair is not None:
        # Run 27 accepted this spelling in A1. These isolated labs use a
        # private IP directly. The address domain must never leave the lab.
        domain = private_mail_domain(run_id)
    usernames = [f"user{i:02}" for i in range(1, len(clients) + 1)]
    refs = tuple(f"sp3a.a{episode}.{name}" for name in usernames)
    smtp, pop3 = intent["sites"][0]["services"]
    for service in (smtp, pop3):
        service.update(host_device_id=ids[host], address=addresses[host])
    smtp.update(
        client_device_ids=[ids[name] for name in clients],
        domain_name=domain,
        email_accounts=[
            dict(username=user, secret_ref=ref)
            for user, ref in zip(usernames, refs, strict=True)
        ],
        email_clients=[
            dict(client_device_id=ids[name], username=user)
            for name, user in zip(clients, usernames, strict=True)
        ],
    )
    final = compose(
        deployment_manifest=manifest,
        services=True,
        service_capabilities=packet_tracer_service_capabilities(
            build, mail_configuration_channel="http"
        ),
    )
    if (
        final.topology != topology
        or final.configuration != config
        or final.services is None
    ):
        raise ValueError("SP-3A service composition changed or lost the deployment.")
    return Sp3aFixture(
        private_a1=private_a1,
        private_routed_pair=private_routed_pair,
        clients=clients,
        mail_host=host,
        domain=domain,
        secret_refs=refs,
        topology=topology,
        manifest=manifest,
        inventory=inventory,
        configuration_plan=final.configuration,
        service_plan=final.services,
        device_capabilities=final.capabilities,
        service_capabilities=final.service_capabilities,
        intent_json=json.dumps(intent, sort_keys=True),
    )
