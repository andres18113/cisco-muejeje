"""Validate fixed endpoint and Server-PT arguments before mailbox publication."""

import ipaddress
import re

SERVICE_FIELDS = {
    "endpoint.observe": {"name", "port"},
    "service.observe": {"name", "service"},
    "service.enable": {"name", "service"},
    "dns.observe": {"name", "hostname", "address"},
    "dns.add": {"name", "hostname", "address"},
    "dhcp.pool.observe": {"name", "port", "pool"},
}
SERVICE_READS = frozenset(name for name in SERVICE_FIELDS if name.endswith(".observe"))
_GUARDS = {
    "DEVICE_MISSING",
    "SERVER_REQUIRED",
    "SERVICE_UNAVAILABLE",
    "SERVICE_UNREADABLE",
}
SERVICE_REFUSALS = {
    "service.enable": _GUARDS,
    "dns.add": _GUARDS | {"DNS_CONFLICT"},
}
_DNS_LABEL = re.compile("[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?")


def _label(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and len(value.encode("utf-16-le")) <= 256
        and not re.search(r"[\x00-\x1f\x7f]", value)
    )


def validate_service(name: str, args: dict) -> bool:
    """Accept bounded named reads, listener enables and unicast DNS A records."""
    if type(args) is not dict or SERVICE_FIELDS.get(name) != args.keys():
        return False
    try:
        if not all(_label(value) for value in args.values()):
            return False
        if "service" in args:
            service = args["service"]
            return service in {"dns", "http", "https"} or (
                name == "service.observe" and service in {"smtp", "pop3"}
            )
        if "hostname" in args:
            hostname = args["hostname"]
            first = ipaddress.IPv4Address(args["address"]).packed[0]
            return (
                0 < first < 224
                and first != 127
                and bool(re.search("[A-Za-z]", hostname))
                and all(_DNS_LABEL.fullmatch(label) for label in hostname.split("."))
            )
        return True
    except ValueError:
        return False
