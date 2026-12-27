"""Compare complete synthetic mailboxes. No acquisition or authorization.

The caller pins the setup, grants and fresh challenges independently of the
readings. The match concerns these snapshots only. Dispatch, permission to
retrieve, authentication, retrieval effects and cleanup need separate proof.
"""

import hashlib
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass

from packet_tracer_mcp.domain.enterprise.models.mail_authorization import AccountGrant
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureEmailClient,
    mail_message_text,
)
from packet_tracer_mcp.domain.enterprise.services.mail_census import MAX_MESSAGES

_PHASES = ("baseline", "delivered", "before_receive", "received", "released")
_Box = tuple[str, str]
# Sender, recipient, subject and body. Keep the full synthetic rows local.
_Envelope = tuple[str, str, str, str]


@dataclass(frozen=True, repr=False)
class Mailbox:
    """A complete mailbox with a total observed independently of enumeration."""

    device_id: str
    mail_id: str
    total: int
    messages: tuple[_Envelope, ...]


@dataclass(frozen=True, repr=False)
class ReceiptSnapshot:
    """One joint observation, including the other PCs and server accounts."""

    binding: str
    boxes: tuple[Mailbox, ...]


@dataclass(frozen=True, repr=False)
class ReceiptScope:
    """A trusted single-server setup and the operations to compare."""

    server_id: str
    clients: tuple[ConfigureEmailClient, ...]
    grants: tuple[AccountGrant, ...]

    def binding(self, phase: str, challenge: str) -> str:
        """Bind a read to the selected setup and operations without passwords."""
        data = [
            "sp3c-mailbox-v1",
            self.server_id,
            [
                client.model_dump(mode="json")
                for client in sorted(self.clients, key=lambda c: c.host_device_id)
            ],
            [
                asdict(g)
                for g in sorted(self.grants, key=lambda g: g.request.operation_id)
            ],
            phase,
            challenge,
        ]
        return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class ReceiptMatch:
    """Return all matched operation IDs together, or a fixed reason and none."""

    reason: str
    operations: tuple[str, ...] = ()


def _name(value: str) -> bool:
    return (
        type(value) is str
        and bool(value)
        and value.isprintable()
        and value.strip() == value
    )


def _valid_clients(scope: ReceiptScope) -> bool:
    clients = scope.clients
    if type(clients) is not tuple or not clients or not _name(scope.server_id):
        return False
    for c in clients:
        if type(c) is not ConfigureEmailClient:
            return False
        fields = (
            c.host_device_id,
            c.host_device_name,
            c.mail_id,
            c.username,
            c.smtp_server,
        )
        if not all(_name(x) for x in fields):
            return False
        domain = clients[0].mail_id.partition("@")[2]
        if not (
            c.host_model == "PC-PT"
            and c.smtp_server == c.pop3_server == clients[0].smtp_server
            and c.service_id == clients[0].service_id
            and domain
            and c.mail_id.split("@") == [c.username, domain]
        ):
            return False
    devices = {c.host_device_id.casefold() for c in clients}
    return (
        scope.server_id.casefold() not in devices
        and len(devices)
        == len({c.host_device_name.casefold() for c in clients})
        == len(clients)
        and len({c.mail_id.casefold() for c in clients})
        == len({c.mail_id for c in clients})
    )


def _valid_grants(grants: tuple[AccountGrant, ...]) -> bool:
    if type(grants) is not tuple or not grants:
        return False
    setups = set()
    for grant in grants:
        if type(grant) is not AccountGrant or not grant.valid():
            return False
        request = grant.request
        if request.mode != "dispatch_and_observe":
            return False
        setups.add(
            (
                grant.session,
                grant.record,
                grant.manifest,
                request.deployment_id,
                request.configuration_run_id,
            )
        )
    return len(setups) == 1 and len({g.request.operation_id for g in grants}) == len(
        {g.message_ref for g in grants}
    ) == len(grants)


def _expected(scope: ReceiptScope) -> dict[_Box, Counter[_Envelope]] | str:
    """Each planned message first appears on the server and then on one PC."""
    if (
        type(scope) is not ReceiptScope
        or not _valid_clients(scope)
        or not _valid_grants(scope.grants)
    ):
        return "invalid_scope"
    clients = {c.host_device_id: c for c in scope.clients}
    traffic: dict[_Box, Counter[_Envelope]] = {
        (device, c.mail_id): Counter()
        for c in scope.clients
        for device in (c.host_device_id, scope.server_id)
    }
    consumers: dict[str, str] = {}
    for grant in scope.grants:
        sender = clients.get(grant.request.sender_device_id)
        dest = clients.get(grant.request.recipient_device_id)
        if (
            sender is None
            or dest is None
            or sender.host_device_name != grant.sender_name
            or hashlib.sha256(sender.mail_id.encode()).hexdigest()
            != grant.sender_account
            or hashlib.sha256(dest.mail_id.encode()).hexdigest()
            != grant.recipient_account
        ):
            return "invalid_scope"
        if (
            consumers.setdefault(dest.mail_id, dest.host_device_id)
            != dest.host_device_id
        ):
            return "ambiguous_inbox"
        marker = mail_message_text(grant.message_ref.removeprefix("msg/"))
        row = (sender.mail_id, dest.mail_id, marker, marker)
        for device in (scope.server_id, dest.host_device_id):
            traffic[device, dest.mail_id][row] += 1
    return traffic


def _census(snapshot: ReceiptSnapshot) -> dict[_Box, Counter[_Envelope]]:
    """Reject unreadable, duplicate and truncated mailboxes, including decoys."""
    result: dict[_Box, Counter[_Envelope]] = {}
    if type(snapshot.boxes) is not tuple:
        return {}
    for box in snapshot.boxes:
        if not (
            type(box) is Mailbox
            and type(box.device_id) is type(box.mail_id) is str
            and (box.device_id, box.mail_id) not in result
            and type(box.total) is int
            and type(box.messages) is tuple
            and len(box.messages) == box.total <= MAX_MESSAGES
            and all(
                type(row) is tuple
                and len(row) == 4
                and all(type(x) is str for x in row)
                for row in box.messages
            )
        ):
            return {}
        result[box.device_id, box.mail_id] = Counter(box.messages)
    return result


def compare_receipt(
    scope: ReceiptScope,
    challenges: tuple[str, ...],
    snapshots: tuple[ReceiptSnapshot, ...],
) -> ReceiptMatch:
    """Compare complete baseline, two server and two PC observations in order.

    A mixed destination inbox could expose earlier mail to a destructive fetch.
    Refuse that history. Unrelated PC mail and server decoys must be preserved,
    including equal copies, through every phase.
    """
    traffic = _expected(scope)
    if isinstance(traffic, str):
        return ReceiptMatch(traffic)
    if not (
        type(challenges) is type(snapshots) is tuple
        and len(challenges) == len(snapshots) == len(_PHASES)
        and all(
            type(key) is str and re.fullmatch("[0-9a-f]{32}", key) for key in challenges
        )
        and len(set(challenges)) == len(challenges)
        and all(
            type(sample) is ReceiptSnapshot
            and type(sample.binding) is str
            and sample.binding == scope.binding(phase, key)
            for phase, key, sample in zip(_PHASES, challenges, snapshots, strict=True)
        )
    ):
        return ReceiptMatch("invalid_sequence")
    before = _census(snapshots[0])
    if before.keys() != traffic.keys():
        return ReceiptMatch("incomplete_census")
    markers = {row[2] for messages in traffic.values() for row in messages}
    for key, old in before.items():
        if any(subject in markers or body in markers for _, _, subject, body in old):
            return ReceiptMatch("stale_marker")
        if old and key[0] == scope.server_id and traffic[key]:
            return ReceiptMatch("mixed_inbox")
        if old.total() + traffic[key].total() > MAX_MESSAGES:
            return ReceiptMatch("capacity")
    for phase, sample in zip(_PHASES[1:], snapshots[1:], strict=True):
        current = _census(sample)
        if current.keys() != before.keys():
            return ReceiptMatch("incomplete_census")
        pending = phase in ("delivered", "before_receive")
        for key, old in before.items():
            changed = (key[0] == scope.server_id) == pending
            if current[key] != (old + traffic[key] if changed else old):
                return ReceiptMatch("mismatch_" + phase)
    return ReceiptMatch(
        "matched", tuple(sorted(g.request.operation_id for g in scope.grants))
    )
