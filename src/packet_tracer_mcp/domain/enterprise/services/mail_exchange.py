"""Plan synthetic exchanges and compare complete, independently acquired mailboxes.

The caller pins identities, fresh observations and authorization separately.
A match describes only the selected boxes. It never authorizes a Send or Receive.
"""

import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from packet_tracer_mcp.domain.enterprise.services.mail_census import MAX_MESSAGES
from packet_tracer_mcp.domain.enterprise.services.mail_receipt import Mailbox
from packet_tracer_mcp.domain.models.errors import (
    ErrorCode,
    PlanError,
    ValidationResult,
)

_MAX_CLIENTS = 1000
Envelope = tuple[str, str, str, str]
_Identity = tuple[str, str]


def _invalid(reason: str) -> ValidationResult:
    return ValidationResult(errors=[PlanError(ErrorCode.VALIDATION_ERROR, reason)])


def _name(value: str) -> bool:
    return (
        type(value) is str
        and bool(value)
        and value.isprintable()
        and value == value.strip()
    )


def _address(value: str) -> bool:
    return (
        type(value) is str
        and value.isprintable()
        and bool(re.fullmatch(r"[^@\s]+@[^@\s]+", value))
    )


@dataclass(frozen=True, slots=True, repr=False)
class DirectedMessage:
    """One uniquely numbered message, with zero-based participant indices."""

    index: int
    sender: int
    recipient: int
    subject: str
    body: str

    def envelope(self, addresses: tuple[str, ...]) -> Envelope:
        """Bind the selected pair to the caller's ordered, pinned address book."""
        if not (
            type(addresses) is tuple
            and 0 <= self.sender < len(addresses)
            and 0 <= self.recipient < len(addresses)
        ):
            raise ValueError("Invalid exchange address book")
        sender = addresses[self.sender]
        recipient = addresses[self.recipient]
        if not (
            _address(sender)
            and _address(recipient)
            and sender.casefold() != recipient.casefold()
        ):
            raise ValueError("Invalid exchange addresses")
        return sender, recipient, self.subject, self.body


@dataclass(frozen=True, slots=True, repr=False)
class ExchangePlan:
    """Deterministic traffic for ordered PCs, with one site identifier per PC."""

    sites: tuple[str, ...]
    batch_id: str
    mode: str = "all_pairs"

    def validate(self) -> ValidationResult:
        """Reject an ambiguous roster, unsupported coverage or invalid attempt ID."""
        if not (
            type(self.sites) is tuple
            and 2 <= len(self.sites) <= _MAX_CLIENTS
            and all(_name(site) for site in self.sites)
            and len(set(self.sites)) == len({s.casefold() for s in self.sites})
        ):
            return _invalid("Invalid exchange sites")
        if type(self.batch_id) is not str or not re.fullmatch(
            "[0-9a-f]{32}", self.batch_id
        ):
            return _invalid("Invalid exchange batch")
        if type(self.mode) is not str or self.mode not in (
            "all_pairs",
            "representative",
        ):
            return _invalid("Invalid exchange mode")
        if self.mode == "representative" and len(set(self.sites)) > 3:
            return _invalid("Invalid number of sites for a representative ring")
        return ValidationResult()

    def _require_valid(self) -> None:
        result = self.validate()
        if not result.is_valid:
            raise ValueError(result.errors[0].message)

    @property
    def count(self) -> int:
        """Return the exact message count without constructing messages."""
        self._require_valid()
        size = len(self.sites)
        if self.mode == "all_pairs":
            return size * (size - 1)
        return size if size == 2 or len(set(self.sites)) == 1 else 2 * size

    def _pairs(self) -> Iterator[tuple[int, int]]:
        size = len(self.sites)
        if self.mode == "all_pairs":
            # Start with PC01 to PC02 and finish each recipient before the next.
            for recipient in (1, 0, *range(2, size)):
                for sender in range(size):
                    if sender != recipient:
                        yield sender, recipient
            return

        groups: dict[str, list[int]] = {}
        for i, site in enumerate(self.sites):
            groups.setdefault(site, []).append(i)
        ring = [i for group in groups.values() for i in group]
        # If PC02 is remote, split the first site's block across the ring seam.
        if self.sites[0] != self.sites[1]:
            boundary = len(groups[self.sites[0]])
            ring = [0, *ring[boundary:], *ring[1:boundary]]
        for i, sender in enumerate(ring):
            recipient = ring[(i + 1) % size]
            yield sender, recipient
            if len(groups) > 1 and size > 2:
                yield recipient, sender

    def messages(self) -> Iterator[DirectedMessage]:
        """Yield each edge in order, using at most linear space in the PC count."""
        self._require_valid()
        first = "Connectivity Test." if len(self.sites) == 2 else "Connectivity Test"
        for index, (sender, recipient) in enumerate(self._pairs()):
            number = f"{index + 1:06d}"
            subject = first if index == 0 else "SP3 Mail " + number
            body = f"SP3-{self.batch_id}-{number}"
            yield DirectedMessage(index, sender, recipient, subject, body)


def _valid_scope(expected: tuple[_Identity, ...]) -> bool:
    if not (
        type(expected) is tuple
        and 0 < len(expected) <= _MAX_CLIENTS
        and all(
            type(key) is tuple and len(key) == 2 and _name(key[0]) and _address(key[1])
            for key in expected
        )
    ):
        return False
    # One server with several accounts, or one distinct PC per account.
    return len({address.casefold() for _, address in expected}) == len(expected) and (
        len({device for device, _ in expected}) == 1
        or len({device.casefold() for device, _ in expected}) == len(expected)
    )


def _envelope(row: Envelope) -> bool:
    return (
        type(row) is tuple
        and len(row) == 4
        and all(type(value) is str for value in row)
        and _address(row[0])
    )


def _census(
    expected: tuple[_Identity, ...], boxes: tuple[Mailbox, ...]
) -> dict[str, Counter[Envelope]]:
    if type(boxes) is not tuple or len(boxes) != len(expected):
        return {}
    missing = set(expected)
    result = {}
    for box in boxes:
        if not (
            type(box) is Mailbox
            and type(box.device_id) is type(box.mail_id) is str
            and (box.device_id, box.mail_id) in missing
            and type(box.total) is int
            and type(box.messages) is tuple
            and len(box.messages) == box.total <= MAX_MESSAGES
            and all(_envelope(row) and row[1] == box.mail_id for row in box.messages)
        ):
            return {}
        missing.remove((box.device_id, box.mail_id))
        result[box.mail_id] = Counter(box.messages)
    return result


def compare_mailboxes(
    expected: tuple[_Identity, ...],
    before: tuple[Mailbox, ...],
    after: tuple[Mailbox, ...],
    additions: Iterable[Envelope],
    *,
    removals: Iterable[Envelope] = (),
) -> ValidationResult:
    """Check the exact multiset change for one server or one group of clients.

    Pin each (device, address) externally. A single-account probe may include
    senders outside its scope. Removing a message requires one unambiguous
    baseline copy. A new body must be fresh even if a prior subject recurs.
    """
    if not _valid_scope(expected):
        return _invalid("Invalid mailbox identities")
    target = _census(expected, before)
    if not target:
        return _invalid("Incomplete baseline mailboxes")
    observed = _census(expected, after)
    if not observed:
        return _invalid("Incomplete final mailboxes")

    baseline = Counter(row[3] for box in before for row in box.messages)
    totals = {box.mail_id: box.total for box in before}
    bodies: set[str] = set()
    subjects: set[str] = set()
    for change, rows in ((-1, removals), (1, additions)):
        if not isinstance(rows, Iterable) or isinstance(rows, (str, bytes, dict)):
            return _invalid("Invalid mailbox changes")
        for row in rows:
            if not (
                _envelope(row)
                and row[1] in target
                and row[0].casefold() != row[1].casefold()
                and all(
                    value and value.isascii() and value.isprintable()
                    for value in row[2:]
                )
            ):
                return _invalid("Invalid planned message")
            _, address, subject, body = row
            if subject in subjects or body in bodies:
                return _invalid("Duplicate planned message")
            if change < 0:
                if baseline[body] != 1 or target[address][row] != 1:
                    return _invalid("Missing or ambiguous withdrawal")
            elif baseline[body]:
                return _invalid("Stale message body")
            elif totals[address] >= MAX_MESSAGES:
                return _invalid("Mailbox capacity exceeded")
            totals[address] += change
            target[address][row] += change
            bodies.add(body)
            subjects.add(subject)

    if target != observed:
        return _invalid("Mailbox contents do not match the planned changes")
    return ValidationResult()
