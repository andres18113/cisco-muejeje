"""SP-4 lookup, exact host binding and the legacy serialization boundary."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest
from pydantic import ValidationError
from service_entry_fixture import (
    BACKEND_VERSION,
    SERVER_ADDRESS,
    deployment_manifest,
    intent_payload,
)

from packet_tracer_mcp.application.use_cases.compose_enterprise_reference import (
    compose_enterprise_reference,
)
from packet_tracer_mcp.domain.enterprise.models.intent import EnterpriseIntent
from packet_tracer_mcp.domain.enterprise.models.requirements import ServiceRequirement
from packet_tracer_mcp.domain.enterprise.services.service_compiler import (
    ServiceCompiler,
)

NAME = "www.lab.example"
SERVER = "endpoint/hq/default/server/001"
PC1 = "endpoint/hq/default/user_pc/001"


def _payload() -> dict[str, Any]:
    payload = intent_payload(include_https=True, https_required=True)
    dns, http, https = payload["sites"][0]["services"]
    dns["nslookup"] = True
    for web in (http, https):
        web.update(verify_by_name=True, hostname=NAME.upper())
    return payload


def _compile(payload):
    intent = EnterpriseIntent.model_validate(payload)
    manifest, _ = deployment_manifest(payload)
    composed = compose_enterprise_reference(
        intent, packet_tracer_version=BACKEND_VERSION, deployment_manifest=manifest
    )
    assert composed.configuration is not None, composed.issues
    return ServiceCompiler().compile(
        composed.enterprise, composed.topology, composed.configuration
    )


@pytest.mark.parametrize("option", ["nslookup", "verify_by_name"])
def test_legacy_intent_dumps_omit_inactive_options_and_reject_coercion(option):
    """Opt-ins cannot appear by truthiness or change a legacy payload."""
    absent = ServiceRequirement(name="dns")
    explicit = ServiceRequirement.model_validate({"name": "dns", option: False})
    assert absent.model_dump_json() == explicit.model_dump_json()
    assert option not in absent.model_dump()
    for bad in ("false", "true", 0, 1, None):
        with pytest.raises(ValidationError):
            ServiceRequirement.model_validate({"name": "dns", option: bad})
    active = ServiceRequirement.model_validate({"name": "dns", option: True})
    assert active.model_dump()[option] is True


def test_legacy_ping_and_compiled_plan_survive_disabled_options():
    """Pin the disabled representation and the legacy behavioral checks."""
    payload = intent_payload(include_https=True, https_required=True)
    baseline = _compile(payload).plan
    for service in payload["sites"][0]["services"]:
        service.update(nslookup=False, verify_by_name=False)
    plan = _compile(payload).plan
    assert plan.model_dump_json() == baseline.model_dump_json()
    kinds = {row.kind.value for row in plan.verification_expectations}
    assert {"dns_resolution", "dns_negative_control", "http_by_hostname"} <= kinds
    assert not kinds & {"nslookup", "https_by_hostname"}


@pytest.mark.parametrize("reverse", [False, True])
def test_lookup_and_name_fetch_depend_only_on_this_client_and_target(reverse):
    """Input order cannot change the host, answer, resolver or scheme."""
    payload = _payload()
    services = payload["sites"][0]["services"]
    services[0]["dns_records"][0]["target_device_id"] = SERVER
    services[0]["dns_records"].append(
        {"hostname": "aux.lab.example", "address": "192.0.2.20"}
    )
    if reverse:
        services.reverse()
    result = _compile(payload)
    assert result.is_valid, result.issues
    rows = result.plan.verification_expectations
    assert not any(r.kind.value.startswith("dns_") for r in rows)
    clients = {r.client_device_id for r in rows if r.client_device_id}
    assert len(clients) == 2
    for client in clients:

        def select(kind, client=client):
            return [
                r for r in rows if r.client_device_id == client and r.kind.value == kind
            ]

        (resolver,) = select("client_dns_server")
        lookups = select("nslookup")
        assert len(lookups) == 3
        positive = [row for row in lookups if row.expected.get("must_resolve", True)]
        (negative,) = [
            row for row in lookups if row.expected.get("must_resolve") is False
        ]
        assert set(negative.depends_on) == {resolver.id, *(r.id for r in positive)}
        assert all(r.expected["server_address"] == SERVER_ADDRESS for r in lookups)
        assert all(r.depends_on == [resolver.id] for r in positive)
        (answer,) = [row for row in positive if row.expected["hostname"] == NAME]
        assert answer.expected["address"] == SERVER_ADDRESS
        for scheme in ("http", "https"):
            (fetch,) = select(scheme + "_fetch")
            (named,) = select(scheme + "_by_hostname")
            assert set(named.depends_on) == {answer.id, fetch.id}
            assert named.service_id == fetch.service_id
            assert fetch.expected["verify_by_name"] is True
            assert named.expected == {
                "verify_by_name": True,
                "hostname": NAME,
                "marker": "SAMPLE_WEB_PAGE",
                "scheme": scheme,
            }


@pytest.mark.parametrize("scheme", ["http", "https"])
@pytest.mark.parametrize(
    "fault",
    [
        "empty",
        "missing",
        "address",
        "device",
        "conflict",
        "ambiguous",
        "client",
        "legacy",
        "blank",
    ],
)
def test_unbound_name_requests_refuse_the_plan_for_either_protocol(scheme, fault):
    """Invalid bindings must fail before application can issue effects."""
    payload = _payload()
    site = payload["sites"][0]
    dns, http, https = site["services"]
    web = http if scheme == "http" else https
    site["services"] = [dns, web]
    record = dns["dns_records"][0]
    if fault == "empty":
        dns["dns_records"] = []
    elif fault == "missing":
        record["hostname"] = "other.lab.example"
    elif fault == "address":
        record["address"] = "192.0.2.20"
    elif fault == "device":
        record["target_device_id"] = PC1
    elif fault == "conflict":
        site["services"].append(
            dict(
                deepcopy(dns),
                name="another",
                dns_records=[{"hostname": NAME.upper(), "address": "192.0.2.20"}],
            )
        )
    elif fault == "ambiguous":
        site["services"].append(dict(deepcopy(dns), name="another"))
    elif fault == "client":
        dns["client_device_ids"] = [PC1]
    elif fault == "legacy":
        dns["nslookup"] = False
    elif fault == "blank":
        web["hostname"] = ""
    result = _compile(payload)
    assert not result.is_valid and result.plan is None
    assert any(
        i.code.value
        in {
            "DNS_HOSTNAME_INVALID",
            "DNS_RECORD_CONFLICT",
            "DNS_AUTHORITY_CONFLICT",
            "DEPENDENCY_MISSING",
        }
        for i in result.issues
    )


@pytest.mark.parametrize(
    ("index", "option"), [(0, "verify_by_name"), (1, "nslookup"), (2, "nslookup")]
)
def test_options_on_the_wrong_service_refuse_instead_of_silently_disappearing(
    index, option
):
    """An explicit request cannot be silently ignored."""
    payload = _payload()
    payload["sites"][0]["services"][index][option] = True
    result = _compile(payload)
    assert not result.is_valid and result.plan is None
    assert any(i.code.value == "SERVICE_TYPE_INVALID" for i in result.issues)


def test_lookup_only_has_its_own_positive_and_negative_without_web_or_ping():
    """DNS measurement alone requires a positive and negative per client."""
    payload = _payload()
    site = payload["sites"][0]
    site["services"] = site["services"][:1]
    rows = _compile(payload).plan.verification_expectations
    assert sum(row.kind.value == "nslookup" for row in rows) == 4
    assert not any(row.kind.value.startswith("dns_") for row in rows)


@pytest.mark.parametrize("named", ["http", "https"])
@pytest.mark.parametrize("length", [4074, 4075])
def test_shared_page_reserves_room_for_the_execution_marker(named, length):
    """The owner can be the other protocol on the same host."""
    payload = _payload()
    _, http, https = payload["sites"][0]["services"]
    for service in (http, https):
        service["verify_by_name"] = service["service_type"] == named
        service["http_content"] = "" if service["verify_by_name"] else "x" * length
    result = _compile(payload)
    if length == 4074:
        assert result.is_valid, result.issues
    else:
        assert result.plan is None
        assert any(i.code.value == "HTTP_CONTENT_UNSAFE" for i in result.issues)


def test_legacy_page_still_accepts_4096_characters():
    """A page without name verification has no execution marker."""
    payload = intent_payload()
    payload["sites"][0]["services"][1]["http_content"] = "x" * 4096
    assert _compile(payload).is_valid


@pytest.mark.parametrize("correct", [False, True])
def test_changing_only_the_dns_method_preserves_legacy_http_name_checks(correct):
    """An explicitly requested lookup still gates existing matching HTTP checks."""
    payload = intent_payload()
    dns, _ = payload["sites"][0]["services"]
    dns["nslookup"] = True
    if not correct:
        dns["dns_records"][0]["address"] = "192.0.2.20"
    result = _compile(payload)
    if not correct:
        assert result.plan is None
        assert any(i.code.value == "DNS_RECORD_CONFLICT" for i in result.issues)
        return
    rows = result.plan.verification_expectations
    named = [r for r in rows if r.kind.value == "http_by_hostname"]
    assert len(named) == 2
    for request in named:
        (lookup,) = [
            r
            for r in rows
            if r.client_device_id == request.client_device_id
            and r.kind.value == "nslookup"
            and r.expected["hostname"] == NAME
        ]
        assert lookup.id in request.depends_on
