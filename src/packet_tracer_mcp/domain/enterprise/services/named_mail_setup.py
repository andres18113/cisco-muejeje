"""The sole candidate mail-name profile, fully determined before E6 hashing."""

import re
from hashlib import sha256
from ipaddress import IPv4Network

from ...models.plans import TopologyPlan
from ..models.configuration import (
    ConfigurationPlan,
    SetEndpointDhcp,
    SetEndpointStaticAddress,
)
from ..models.requirements import ServiceRequirement
from ..models.service_plan import (
    DnsRecordRequirement,
    EmailAccountRequirement,
    EmailClientRequirement,
    ServiceType,
)
from ..models.service_qualification import sp1_run_parameters

_MARKER = "sp3_named_setup"
_SCOPE = "sp3_named_scope"
_HOST = "endpoint/hq/default/server/001"
_PC = ("endpoint/hq/default/user_pc/001", "endpoint/hq/default/user_pc/002")
_SWITCH = "sw-acc-hq-default-01"
_DEVICES = {
    _SWITCH: ("HQ-DEFAULT-ACCESS-SW-01", "IE-2000"),
    _HOST: ("HQ-DEFAULT-SERVER-01", "Server-PT"),
    _PC[0]: ("HQ-DEFAULT-PC-01", "PC-PT"),
    _PC[1]: ("HQ-DEFAULT-PC-02", "PC-PT"),
}


def named_scope(services: list[ServiceRequirement]) -> str | None:
    """Leave unrelated metadata and ordinary SMTP hostname values alone."""
    marked = [s for s in services if _MARKER in s.metadata or _SCOPE in s.metadata]
    if not marked:
        return None
    if len(marked) != 1 or marked[0].service_type is not ServiceType.SMTP:
        raise ValueError("Unexpected named setup marker.")
    scope = marked[0].metadata.get(_SCOPE, "")
    if marked[0].metadata != {_MARKER: "a1-v1", _SCOPE: scope}:
        raise ValueError("Incomplete named setup marker.")
    return scope


def named_requirements(scope: str) -> list[ServiceRequirement]:
    """Bind one synthetic name and the exact two A1 accounts to a fresh lab."""
    if type(scope) is not str or not re.fullmatch(r"sp3c-name-a1-[0-9]{2,6}", scope):
        raise ValueError("Invalid named setup scope.")
    name = "mail-" + sha256(scope.encode()).hexdigest()[:12] + ".test"
    server = str(IPv4Network(sp1_run_parameters(scope).address_space)[2])
    users = ("user01", "user02")
    return [
        ServiceRequirement(
            name="sp3a-smtp",
            service_type=ServiceType.SMTP,
            host_device_id=_HOST,
            address=server,
            hostname=name,
            domain_name=name,
            client_device_ids=list(_PC),
            verification_mode="state_only",
            email_accounts=[
                EmailAccountRequirement(username=u, secret_ref=f"sp3a.a1.{u}")
                for u in users
            ],
            email_clients=[
                EmailClientRequirement(client_device_id=p, username=u)
                for p, u in zip(_PC, users, strict=True)
            ],
            metadata={_MARKER: "a1-v1", _SCOPE: scope},
        ),
        ServiceRequirement(
            name="sp3a-pop3",
            service_type=ServiceType.POP3,
            host_device_id=_HOST,
            address=server,
            verification_mode="state_only",
        ),
        ServiceRequirement(
            name="sp3c-dns",
            service_type=ServiceType.DNS,
            host_device_id=_HOST,
            address=server,
            client_device_ids=list(_PC),
            dns_records=[
                DnsRecordRequirement(
                    hostname=name, address=server, target_device_id=_HOST
                )
            ],
        ),
    ]


def named_mail_server(
    requirements: list[tuple[str, ServiceRequirement]],
    topology: TopologyPlan,
    configuration: ConfigurationPlan,
    metadata: dict[str, str],
) -> str | None:
    """Reject deviations from the candidate's exact services, E4 and E5."""
    if _MARKER in metadata or _SCOPE in metadata:
        raise ValueError("Named setup markers belong only to SMTP.")
    scope = named_scope([s for _, s in requirements])
    if scope is None:
        return None
    expected = named_requirements(scope)
    if len(requirements) != 3 or any(("hq", s) not in requirements for s in expected):
        raise ValueError("Unexpected named setup service.")
    if (
        len(topology.devices) != 4
        or any(
            d.site_id != "hq" or _DEVICES.get(d.id) != (d.name, d.model)
            for d in topology.devices
        )
        or {d.id for d in topology.devices} != _DEVICES.keys()
    ):
        raise ValueError("Unexpected named setup devices.")
    links = {
        (link.device_a_id, link.port_a, link.device_b_id, link.port_b)
        for link in topology.links
    }
    if len(topology.links) != 3 or links != {
        (_SWITCH, f"FastEthernet1/{n}", device, "FastEthernet0")
        for n, device in enumerate((*_PC, _HOST), 1)
    }:
        raise ValueError("Unexpected named setup links.")
    server = expected[0].address
    subnet = IPv4Network((server, 29), strict=False)
    bindings = {device: str(subnet[n]) for n, device in enumerate((_HOST, *_PC), 2)}
    endpoints = [
        a
        for a in configuration.actions
        if isinstance(a, (SetEndpointStaticAddress, SetEndpointDhcp))
    ]
    if (
        len(endpoints) != 3
        or {a.device_id for a in endpoints} != bindings.keys()
        or any(
            not isinstance(a, SetEndpointStaticAddress)
            or a.site_id != "hq"
            or a.segment_id != "hq-servers"
            or a.interface != "FastEthernet0"
            or a.device_name != _DEVICES[a.device_id][0]
            or a.ipv4 != bindings[a.device_id]
            or a.netmask != str(subnet.netmask)
            or a.gateway != str(subnet[1])
            or a.dns_server != server
            for a in endpoints
        )
    ):
        raise ValueError("Unexpected named setup addressing.")
    return expected[0].hostname
