"""Decide only a complete, attributed PC-PT nslookup answer for one query."""

import re
from dataclasses import dataclass
from ipaddress import IPv4Address

from ..models.service_runtime import ObservationFact

HOSTNAME = re.compile(
    r"(?=^.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$"
)


@dataclass(frozen=True)
class Answer:
    """The native answer's meaning, separately from the resolver address."""

    fact: ObservationFact
    reason: str
    address: str = ""
    server_address: str = ""


def _ipv4(value: str) -> str:
    try:
        return str(IPv4Address(value))
    except ValueError:
        return ""


def invalid_lookup(expected: dict[str, str | int | bool]) -> str:
    """Refuse malformed plans before opening a command prompt."""
    hostname = expected.get("hostname")
    if not isinstance(hostname, str) or not HOSTNAME.fullmatch(hostname):
        return "invalid_hostname"
    if type(expected.get("must_resolve", True)) is not bool:
        return "invalid_must_resolve"
    for field in ("server_address", "address"):
        if (
            field == "address"
            and not expected.get("must_resolve", True)
            and expected.get(field, "") == ""
        ):
            continue
        if not _ipv4(str(expected.get(field, ""))):
            return "invalid_" + field
    return ""


def assess_answer(body: str, expected: dict[str, str | int | bool]) -> Answer:
    """Judge only the current echo's body using the SP4-P native grammar.

    A resolver header cannot answer a query. A timeout is not evidence of
    nonexistence. Unknown wording, repeated responses and cuts prove neither.
    """
    lines = [line.strip() for line in body.splitlines() if line.strip()]
    unknown = Answer(ObservationFact.INCONCLUSIVE, "unknown_lookup_response")
    if len(lines) < 3:
        return unknown
    server = re.fullmatch(r"Server:\s*\[([0-9.]+)\]", lines[0])
    header = re.fullmatch(r"Address:\s*([0-9.]+)", lines[1])
    if not server or not header:
        return unknown
    resolver = _ipv4(server[1])
    if not resolver or not _ipv4(header[1]):
        return unknown
    failed = ObservationFact.CONTRADICTED
    verified = ObservationFact.OBSERVED
    if resolver != expected["server_address"] or header[1] != resolver:
        return Answer(failed, "resolver_mismatch", server_address=resolver)
    # E1 showed that one command can recover after a native timeout.
    # Consume only complete timeout pairs and the identical resolver header.
    timeout = ["DNS request timed out.", "timeout was 15000 milli seconds."]
    original_header, lines = lines[:2], lines[2:]
    for count in (1, 2):
        prefix = timeout * count + original_header
        if lines[: len(prefix)] == prefix:
            lines = lines[len(prefix) :]
            break
    hostname = str(expected["hostname"]).casefold()
    positive = expected.get("must_resolve", True)
    if len(lines) == 1:
        absent = re.fullmatch(
            r"\*\*\* UnKnown can't find (\S+): Non-existent domain\.", lines[0]
        )
        if absent and absent[1].casefold() == hostname:
            return Answer(
                failed if positive else verified,
                "name_not_found",
                server_address=resolver,
            )
    if lines == timeout * 3 + [f"*** Request to {resolver} timed-out"]:
        return Answer(
            ObservationFact.INCONCLUSIVE, "dns_timeout", server_address=resolver
        )
    if len(lines) < 3 or lines[0] != "Non-authoritative answer:":
        return unknown
    name = re.fullmatch(r"Name:\s*(\S+)", lines[1])
    address = re.fullmatch(r"Address:\s*([0-9.]+)", lines[2])
    if not name or not address or not _ipv4(address[1]):
        return unknown
    for line in lines[3:]:
        if not _ipv4(line.removeprefix("Address:").strip()):
            return unknown
    if len(lines) > 3:
        return Answer(failed, "extra_address", address[1], resolver)
    if name[1].casefold() != hostname:
        return Answer(failed, "name_mismatch", address[1], resolver)
    if not positive or address[1] != expected["address"]:
        return Answer(failed, "unexpected_address", address[1], resolver)
    return Answer(verified, "exact_answer", address[1], resolver)
