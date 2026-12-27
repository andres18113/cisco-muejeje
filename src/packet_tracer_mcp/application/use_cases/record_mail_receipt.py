"""Private one-shot client handoffs. No public tool, client action or transport.

The trusted supervisor checks current setup, claim and custody, supplies
previously approved rights and correlates the real reads. Call current()
before each private read. A successful handoff is consumed even on loss.
"""

import hashlib
import json
import math
import re
import secrets
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import asdict, dataclass
from threading import Lock
from typing import Protocol

from packet_tracer_mcp.application.use_cases.mail_setup import (
    mail_setup_episode,
    private_mail_domain,
)
from packet_tracer_mcp.application.use_cases.mail_submission import (
    MailLedger,
    mail_operation_keys,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    is_digest,
)
from packet_tracer_mcp.domain.enterprise.models.mail_client_receipt import (
    BASELINES,
    SingleReceiptEvidence,
)

Reading = tuple[str, str]  # Fresh IPC challenge and fixed state, never message content.


@dataclass(frozen=True, repr=False)
class ReceiptApproval:
    """Current external permission. The SMTP grant alone conveys none of these rights."""

    grant: AccountGrant
    ledger: str
    campaign: str
    expires_at: int
    read: bool
    save: bool
    receive: bool


@dataclass(frozen=True, repr=False)
class RoutedReceiptApproval(ReceiptApproval):
    """Require a distinct external order for the two observed routed accounts."""

    pair: tuple[str, str]


class ReceiptLedger(MailLedger, Protocol):
    """Keep the retrieval and SMTP histories under the same independent witness."""

    @property
    def identity(self) -> str:
        """Return the ledger identity pinned by the operator."""
        ...

    @property
    def guarded(self) -> bool:
        """Require an independent head on every access."""
        ...

    def reserve_receipt(
        self, owner: str, operation: str, binding: str, claim: str
    ) -> bool:
        """Require an unused retrieval and settled delivery."""
        ...

    def holds_receipt(
        self, owner: str, operation: str, binding: str, claim: str
    ) -> bool:
        """Check the exact pending reservation."""
        ...

    def finish_receipt(
        self, owner: str, operation: str, binding: str, facts: SingleReceiptEvidence
    ) -> bool:
        """Record the completed handoff once."""
        ...


class _ReceiptRecorder(ABC):
    """Own one private observation sequence. Never resume a lost UI handoff."""

    def __init__(
        self,
        ledger: ReceiptLedger,
        grant: AccountGrant,
        campaign: str,
        *,
        authorize: Callable[[], ReceiptApproval | None],
        current: Callable[[], bool],
        clock: Callable[[], float] = time.time,
    ) -> None:
        """Pin independent grant, ledger, campaign and live identity sources."""
        self._ledger, self._grant, self._campaign = ledger, grant, campaign
        self._keys = mail_operation_keys(grant)
        self._authorize, self._current, self._clock = authorize, current, clock
        self._approval: ReceiptApproval | None = None
        self._claim = ""
        self._states: list[str] = []
        self._challenges: list[str] = []
        self._lock = Lock()
        self._active = True

    @abstractmethod
    def _permits_profile(self, approval: ReceiptApproval) -> bool:
        """Require the exact private permission type and physical pair."""

    def _approved(self) -> bool:
        grant = self._grant
        request = grant.request
        approval = self._authorize()
        now = self._clock()
        if not (
            type(grant) is AccountGrant
            and grant.valid()
            and request.mode == "dispatch_and_observe"
            and approval is not None
            and self._permits_profile(approval)
            and (self._approval is None or self._approval == approval)
            and type(approval.grant) is AccountGrant
            and approval.grant == grant
            and is_digest(self._campaign)
            and approval.campaign == self._campaign
            and self._ledger.guarded is True
            and is_digest(approval.ledger)
            and approval.ledger == self._ledger.identity
            and approval.read is approval.save is approval.receive is True
            and type(approval.expires_at) is int
            and type(now) in (int, float)
            and math.isfinite(now)
            and 0 <= now < approval.expires_at
        ):
            return False
        self._approval = approval
        return True

    def _check(self) -> bool:
        if not self._approved():
            return False
        if not self._states and self._ledger.lookup(*self._keys[:2]) is not None:
            return False
        if (
            self._claim
            and self._ledger.holds_receipt(*self._keys, self._claim) is not True
        ):
            return False
        # Both the independent head and live setup checks can take time.
        return self._approved() and self._current() is True and self._approved()

    def current(self) -> bool:
        """Check ownership and unexpired permission immediately before a private read."""
        with self._lock:
            try:
                self._active = self._active and self._check()
            except Exception:
                self._active = False
            return self._active

    def _observe(self, index: int, *readings: Reading) -> bool:
        if not self._active or len(self._states) != index:
            self._active = False
            return False
        self._active = False
        if not self._check():
            return False
        for reading in readings:
            if type(reading) is not tuple or len(reading) != 2:
                return False
            key, state = reading
            if not (
                type(key) is str
                and re.fullmatch("[0-9a-f]{32}", key)
                and key != self._grant.message_ref[4:]
                and type(state) is str
            ):
                return False
            digest = hashlib.sha256(key.encode()).hexdigest()
            if digest in self._challenges:
                return False
            self._challenges.append(digest)
            self._states.append(state)
        return tuple(self._states[:6]) == BASELINES[: len(self._states)]

    def _handoff(self, index: int, *readings: Reading, saved: bool = True) -> bool:
        with self._lock:
            try:
                self._active = saved is True and self._observe(index, *readings)
            except Exception:
                self._active = False
            return self._active

    def baseline(self, pc: Reading) -> bool:
        """Record the empty PC before the independently dispatched SMTP request."""
        return self._handoff(0, pc)

    def reserve(self, pc: Reading) -> bool:
        """Reserve durably after the second PC baseline and witnessed delivery."""
        with self._lock:
            try:
                if not self._observe(1, pc) or self._approval is None:
                    return False
                raw = json.dumps(asdict(self._approval), sort_keys=True).encode()
                self._claim = hashlib.sha256(raw + secrets.token_bytes(32)).hexdigest()
                self._active = (
                    self._ledger.reserve_receipt(*self._keys, self._claim) is True
                    and self._check()
                )
            except Exception:
                self._active = False
            return self._active

    def allow_save(self, server: Reading, pc: Reading) -> bool:
        """Permit the supervisor's single Save after fresh account and PC readings."""
        return self._handoff(2, server, pc)

    def allow_receive(self, server: Reading, pc: Reading, *, saved: bool) -> bool:
        """Permit one Receive after confirmed Save and a fresh baseline."""
        return self._handoff(4, server, pc, saved=saved)

    def finish(
        self,
        *,
        fetched: tuple[Reading, Reading],
        closed: tuple[Reading, Reading],
        returned: bool,
        restored: bool,
        confirmed: bool,
        evidence_sha256: str,
    ) -> bool:
        """Record the UI verdict and two complete readings, including after release."""
        with self._lock:
            try:
                if not (
                    type(fetched) is type(closed) is tuple
                    and len(fetched) == len(closed) == 2
                    and self._observe(6, *fetched, *closed)
                ):
                    return False
                facts = SingleReceiptEvidence(
                    self._claim,
                    evidence_sha256,
                    tuple(self._challenges),
                    tuple(self._states),
                    returned,
                    restored,
                    confirmed,
                )
                facts.assessment()
                return self._ledger.finish_receipt(*self._keys, facts) is True
            except Exception:
                return False
            finally:
                self._active = False


def _accounts_match(grant: AccountGrant, scope: str, pair: tuple[str, str]) -> bool:
    domain = private_mail_domain(scope)
    expected = tuple(
        hashlib.sha256(f"{user}@{domain}".encode()).hexdigest() for user in pair
    )
    return (grant.sender_account, grant.recipient_account) == expected


class A1ReceiptRecorder(_ReceiptRecorder):
    """Preserve the local two-PC contract independently of routed approvals."""

    def _permits_profile(self, approval: ReceiptApproval) -> bool:
        request = self._grant.request
        return (
            type(approval) is ReceiptApproval
            and re.fullmatch(r"qualification/sp3c-a1-[0-9]{2,6}", request.deployment_id)
            is not None
            and request.sender_device_id == "endpoint/hq/default/user_pc/001"
            and request.recipient_device_id == "endpoint/hq/default/user_pc/002"
            and self._grant.sender_name == "HQ-DEFAULT-PC-01"
            and _accounts_match(
                self._grant,
                request.deployment_id.removeprefix("qualification/"),
                ("user01", "user02"),
            )
        )


class RoutedReceiptRecorder(_ReceiptRecorder):
    """Accept exactly the private pair of the measured static routed setup."""

    def _permits_profile(self, approval: ReceiptApproval) -> bool:
        if type(approval) is not RoutedReceiptApproval:
            return False
        grant = self._grant
        request = grant.request
        prefix, separator, scope = request.deployment_id.partition("/")
        if prefix != "qualification" or not separator:
            return False
        episode = mail_setup_episode(scope, approval.pair)
        if episode not in (2, 3):
            return False
        sender, recipient, name = (
            (
                "endpoint/hq/hq/a/lab/user_pc/004",
                "endpoint/hq/hq/a/lab/user_pc/001",
                "HQ-HQ-A-LAB-PC-04",
            )
            if episode == 2
            else (
                "endpoint/hq/default/user_pc/001",
                "endpoint/br1/default/user_pc/001",
                "HQ-DEFAULT-PC-01",
            )
        )
        return (
            request.sender_device_id == sender
            and request.recipient_device_id == recipient
            and grant.sender_name == name
            and _accounts_match(grant, scope, approval.pair)
        )
