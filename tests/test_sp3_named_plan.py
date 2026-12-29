"""Closed A1 setup selects names before hashing and leaves ordinary plans alone."""

import json
from hashlib import sha256

import pytest

from packet_tracer_mcp.adapters.cli.sp3_named_setup import named_a1_intent
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.application.use_cases.compose_enterprise_reference import (
    compose_enterprise_reference,
)
from packet_tracer_mcp.domain.enterprise.models.intent import EnterpriseIntent
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureEmailClient,
    SendMailMessage,
)
from packet_tracer_mcp.domain.enterprise.services.service_compiler import (
    ServiceCompiler,
    service_plan_semantic_hash,
)

BUILD = "9.0.1.0858"
SCOPE = "sp3c-name-a1-990001"
NAME = "mail-" + sha256(SCOPE.encode()).hexdigest()[:12] + ".test"


@pytest.fixture(scope="module")
def base():
    """Use the normal A1 case without provisional catalog entries."""
    return sp3a_fixture(1, BUILD, SCOPE)


def _payload(base):
    raw = json.loads(base.intent_json)
    services = raw["sites"][0]["services"]
    smtp, _ = services
    smtp.update(
        hostname=NAME,
        domain_name=NAME,
        metadata={"sp3_named_setup": "a1-v1", "sp3_named_scope": SCOPE},
    )
    services.append(
        dict(
            name="sp3c-dns",
            service_type="dns",
            host_device_id=smtp["host_device_id"],
            address=smtp["address"],
            client_device_ids=list(smtp["client_device_ids"]),
            dns_records=[
                dict(
                    hostname=NAME,
                    address=smtp["address"],
                    target_device_id=smtp["host_device_id"],
                )
            ],
        )
    )
    return raw


def _compose(base, raw):
    return compose_enterprise_reference(
        EnterpriseIntent.model_validate(raw),
        packet_tracer_version=BUILD,
        deployment_manifest=base.manifest,
        services=True,
        service_capabilities=base.service_capabilities,
    )


def test_named_setup_commits_both_client_addresses_and_readbacks(base):
    """Keep the physical endpoint at its E5 IP while storing the exact DNS name."""
    raw = _payload(base)
    assert named_a1_intent(SCOPE) == EnterpriseIntent.model_validate(raw)
    named = _compose(base, raw)
    assert not named.issues
    plan = named.services
    assert plan.semantic_hash == service_plan_semantic_hash(plan)
    assert plan.semantic_hash != base.service_plan.semantic_hash
    assert {item.address for item in plan.services} == {
        raw["sites"][0]["services"][0]["address"]
    }
    clients = [a for a in plan.actions if isinstance(a, ConfigureEmailClient)]
    assert len(clients) == 2
    assert all(a.smtp_server == a.pop3_server == NAME for a in clients)
    reads = [
        x for x in plan.verification_expectations if x.kind == "email_client_state"
    ]
    assert len(reads) == 2 and all(
        x.required and x.expected["smtp_server"] == x.expected["pop3_server"] == NAME
        for x in reads
    )
    assert not any(isinstance(a, SendMailMessage) for a in plan.actions)


def test_old_hostname_metadata_and_ip_plan_stay_unchanged(base):
    """Ordinary metadata and SMTP hostnames had no effect in the IP plan."""
    assert (
        base.service_plan.semantic_hash
        == "68cd0f868abd43b2a3b98290e2ed8d3c654f68ce4b83382d63f05b583f2eac1e"
    )
    raw = json.loads(base.intent_json)
    for item in raw["sites"][0]["services"]:
        item.update(hostname="legacy.test", metadata={"legacy": "ok"})
    result = _compose(base, raw)
    assert not result.issues and result.services == base.service_plan


@pytest.mark.parametrize(
    "fault",
    [
        "name",
        "domain",
        "record",
        "record_ip",
        "record_host",
        "extra_A",
        "other_pc",
        "missing_pc",
        "extra_pc",
        "other_user",
        "other_ref",
        "other_server",
        "other_site",
        "optional",
        "pair",
        "mode",
        "no_dns",
        "extra_service",
        "nslookup",
        "marker",
        "scope",
        "misplaced",
        "removed_marker",
        "reserved_duplicate",
        "extra_metadata",
    ],
)
def test_reject_altered_named_setup_before_an_executable_plan(base, fault):
    """Reject even well-formed substitutions that retain a valid generic IP plan."""
    raw = _payload(base)
    site = raw["sites"][0]
    services = site["services"]
    smtp, pop3, dns = services
    record = dns["dns_records"][0]
    clients = dns["client_device_ids"]
    if fault == "name":
        smtp["hostname"] = "other.test"
    elif fault == "domain":
        smtp["domain_name"] = "other.test"
    elif fault == "record":
        record["hostname"] = "other.test"
    elif fault == "record_ip":
        record["address"] = "10.121.0.5"
    elif fault == "record_host":
        record["target_device_id"] = ""
    elif fault == "extra_A":
        dns["dns_records"].append(dict(record, hostname="other.test"))
    elif fault == "other_pc":
        smtp["email_clients"].reverse()
    elif fault == "missing_pc":
        clients.pop()
    elif fault == "extra_pc":
        clients.append(clients[0])
    elif fault == "other_user":
        smtp["email_clients"][1]["username"] = "user01"
    elif fault == "other_ref":
        smtp["email_accounts"][1]["secret_ref"] = "other.ref"
    elif fault == "other_server":
        pop3["host_device_id"] = ""
    elif fault == "other_site":
        site["name"] = "different"
    elif fault == "optional":
        dns["verification_required"] = False
    elif fault == "pair":
        smtp["email_pairs"] = [
            dict(sender_device_id=clients[0], recipient_device_id=clients[1])
        ]
    elif fault == "mode":
        smtp["verification_mode"] = pop3["verification_mode"] = "configure_only"
    elif fault == "no_dns":
        services.remove(dns)
    elif fault == "extra_service":
        services.append(dict(dns, name="second"))
    elif fault == "nslookup":
        dns["nslookup"] = True
    elif fault == "marker":
        smtp["metadata"]["sp3_named_setup"] = "A1"
    elif fault == "scope":
        smtp["metadata"]["sp3_named_scope"] = "sp3c-name-a1-990002"
    elif fault == "misplaced":
        pop3["metadata"] = smtp.pop("metadata")
    elif fault == "removed_marker":
        smtp["metadata"].pop("sp3_named_setup")
    elif fault == "reserved_duplicate":
        dns["metadata"] = dict(smtp["metadata"])
    elif fault == "extra_metadata":
        smtp["metadata"]["arbitrary"] = "value"
    result = _compose(base, raw)
    assert result.issues and result.services is None


@pytest.mark.parametrize(
    "fault", ["model", "pc", "link", "dns", "interface", "address", "extra"]
)
def test_reject_drifted_topology_and_effective_configuration(base, fault):
    """Verify effective E5 addresses and resolvers even if the request agrees."""
    composed = _compose(base, _payload(base))
    t, c = composed.topology, composed.configuration
    pc = next(d for d in t.devices if d.name == "HQ-DEFAULT-PC-01")
    e5 = next(
        a for a in c.actions if a.device_name == pc.name and hasattr(a, "dns_server")
    )
    if fault == "model":
        pc.model = "other"
    elif fault == "pc":
        pc.name = "foreign"
    elif fault == "link":
        t.links[0].port_a = "FastEthernet1/4"
    elif fault == "dns":
        e5.dns_server = "10.121.0.5"
    elif fault == "interface":
        e5.interface = "FastEthernet1"
    elif fault == "address":
        e5.ipv4 = "10.121.0.5"
    elif fault == "extra":
        c.actions.append(e5.model_copy())
    result = ServiceCompiler().compile(
        composed.enterprise, t, c, capabilities=base.service_capabilities
    )
    assert result.plan is None and any(
        "named" in x.message.lower() for x in result.issues
    )
