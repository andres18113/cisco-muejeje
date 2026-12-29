"""Fixed supervisor inputs, active guards and retained journal for a single A1 run."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from packet_tracer_mcp.adapters.cli.mail_execution import MailExecution, _plan
from packet_tracer_mcp.adapters.mcp.mail_identity import mail_owner
from packet_tracer_mcp.adapters.mcp.mail_tools import MailSession
from packet_tracer_mcp.application.use_cases.record_mail_receipt import ReceiptApproval
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import AccountGrant
from packet_tracer_mcp.domain.enterprise.models.service_plan import mail_message_text
from packet_tracer_mcp.infrastructure.persistence.campaign_coordination import (
    CampaignClaim,
    FileCampaignCoordinator,
)
from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import MailGrantStore
from packet_tracer_mcp.infrastructure.persistence.mail_head_witness import (
    MailHeadWitness,
)
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailReceiptStore,
)
from packet_tracer_mcp.shared.utils import resolve_within, safe_name_component
from scripts.sp3.private_qt.mail.worker import Target

Phase = Literal["request", "before", "after"]


@dataclass(frozen=True, repr=False)
class ReceiptBinding:
    """The supervisor pins the deployment and the original independently issued grant."""

    issuer: str
    resource: str
    subject: str
    client_id: str
    authority_dir: Path
    storage: Path
    ledger_id: str
    witness: MailHeadWitness
    grant_pin: str
    operation_id: str
    campaign: str


@dataclass(frozen=True, repr=False)
class ReceiptLab:
    """A live, already configured A1 lab held through shutdown by its supervisor."""

    session: MailSession
    execution: MailExecution
    claim: CampaignClaim
    target: Target


class ReceiptAuthority(Protocol):
    """An independent issuer retaining exclusive control of the active authorization."""

    def approval(self) -> ReceiptApproval | None:
        """Read the unchanged, still valid retrieval approval or refuse."""
        ...

    def client_approval(self, report: str, head: bytes) -> ReceiptApproval | None:
        """Check the exact SMTP delivery and its independently witnessed head."""
        ...

    def token(self, phase: Phase, evidence_sha256: str) -> str:
        """Activate a fresh bearer. Only request accepts an empty evidence digest."""
        ...

    def revoke(self) -> None:
        """Remove active authorization, including after interrupted issuance."""
        ...


class ReceiptSessionError(RuntimeError):
    """A bounded failure stage. The original supervisor retains all custody."""


def require(ok: bool) -> None:
    """Fail closed without propagating any private input."""
    if ok is not True:
        raise ValueError("Unconfirmed receipt session")


def _approved(value: ReceiptApproval | None, expected: ReceiptApproval) -> bool:
    return (
        type(value) is ReceiptApproval
        and type(value.grant) is AccountGrant
        and type(value.expires_at) is int
        and value.read is value.save is value.receive is True
        and value == expected
        and 0 <= time.time() < value.expires_at
    )


def _private_directory(path: Path) -> os.stat_result:
    info = path.lstat()
    require(
        stat.S_ISDIR(info.st_mode)
        and path.resolve(strict=True) == path
        and (os.name != "posix" or not info.st_mode & 0o077)
    )
    return info


class Flight:
    """Guard a single deployment, operation and UI target through all handoffs."""

    def __init__(
        self, binding: ReceiptBinding, lab: ReceiptLab, authority: ReceiptAuthority
    ):
        """Pin current supervisor inputs and reject prior activity before any effect."""
        self.binding, self.lab, self.authority = binding, lab, authority
        self.stage = "admission"
        self.tokens: set[str] = set()
        self.root = lab.execution.reservations / "receipt"
        self.journal: dict[str, tuple[os.stat_result, bytes]] = {}
        self.readings: list[tuple[str, str]] = []
        self.started = False
        b, e, claim, target = binding, lab.execution, lab.claim, lab.target
        match = re.fullmatch(r"https://127\.0\.0\.1:([1-9][0-9]{3,4})/mcp", b.resource)
        if not match or not 1024 <= int(match[1]) <= 65535:
            raise ValueError("Invalid local resource")
        self.port = int(match[1])
        require(
            type(b) is ReceiptBinding
            and type(lab) is ReceiptLab
            and type(lab.session) is MailSession
            and type(e) is MailExecution
            and type(claim) is CampaignClaim
            and type(target) is Target
            and e.fixture.private_a1 is True
            and e.fixture.private_routed_pair is None
            and e.handoff is None
            and e.routed_readback is None
            and e.clock is time.monotonic
            and e.wait is time.sleep
            and type(e.cutoff) is float
            and math.isfinite(e.cutoff)
            and e.reservations == b.storage / "reservations"
            and not b.authority_dir.is_relative_to(b.storage)
            and not b.storage.is_relative_to(b.authority_dir)
        )
        self.directories = {
            path: _private_directory(path)
            for path in (b.authority_dir, b.storage, e.reservations)
        }
        self.bridge = e.transport._owner
        require(self.revoked())
        target.validate()
        self.grants = MailGrantStore(b.storage)
        grant, permission = self.grants.load(b.grant_pin), authority.approval()
        if type(grant) is not AccountGrant or type(permission) is not ReceiptApproval:
            raise ValueError("Missing grant or approval")
        self.grant, self.permission = grant, permission
        scope = grant.request.deployment_id.removeprefix("qualification/").upper()
        action, _ = _plan(e.fixture, grant)
        require(
            grant.owner == mail_owner(b.issuer, b.resource, b.subject, b.client_id)
            and grant.request.operation_id == b.operation_id
            and claim.attempt_id == hashlib.sha256(scope.encode()).hexdigest()[:32]
            and target.profile == "A1"
            and target.sender == action.sender_mail_id
            and target.subject == mail_message_text(action.nonce)
            and permission.grant == grant
            and permission.campaign == b.campaign
            and permission.ledger == b.ledger_id
            and _approved(permission, permission)
        )
        self.coordinator = FileCampaignCoordinator(claim.scope)
        self.ledger = MailReceiptStore.open_guarded(b.storage, b.ledger_id, b.witness)
        self.check_setup()
        require(self.ledger.ready_for_pair(None))
        self.head = self.witness()

    def revoked(self) -> bool:
        """Only a missing authorization in the same private directory confirms revocation."""
        root = self.binding.authority_dir
        require(os.path.samestat(self.directories[root], _private_directory(root)))
        try:
            (root / "mail-access.json").lstat()
        except FileNotFoundError:
            return True
        return False

    def witness(self) -> bytes:
        """Read the independently retained head without advancing it."""
        value = self.binding.witness.current(self.binding.ledger_id)
        if type(value) is not bytes or len(value) != 32:
            raise ValueError("Unknown witness")
        return value

    def advance(self) -> None:
        """Accept head changes only across an expected product ledger write."""
        head = self.witness()
        require(head != self.head)
        self.head = head

    def current(self) -> bool:
        """Check the supervisor's live identity and permission at each effect."""
        claim = self.lab.claim
        try:
            return (
                self.lab.execution.transport_name == "http"
                and self.lab.execution.transport._owner is self.bridge
                and not os.path.lexists(self.lab.target.cancel)
                and all(
                    os.path.samestat(info, _private_directory(path))
                    for path, info in self.directories.items()
                )
                and self.coordinator.recover(
                    attempt_id=claim.attempt_id, holder=claim.holder
                )
                == claim
                and self.coordinator.verify(claim) == ()
                and self.grants.load(self.binding.grant_pin) == self.grant
                and self.lab.session.observe_session() == self.grant.session
                and _approved(self.authority.approval(), self.permission)
                and time.monotonic() < self.lab.execution.cutoff
            )
        except Exception:
            return False

    def active(self) -> bool:
        """Fence staged actions against ownership, journal, clock and witness drift."""
        return self.intact() and self.witness() == self.head and self.current()

    def check_setup(self) -> None:
        """Revalidate the actual paired setup, current checkout and HTTP owner."""
        require(
            self.current()
            and self.lab.session.current(self.grant, self.lab.execution)
            and self.current()
        )

    def client_approval(self, report: str) -> None:
        """Confirm the delivery head before reserving retrieval."""
        self.stage = "client_approval"
        self.check_setup()
        require(self.witness() == self.head)
        require(
            _approved(
                self.authority.client_approval(report, self.head), self.permission
            )
        )
        require(self.current() and self.witness() == self.head)

    def start(self) -> None:
        """Claim this entire session once, including any inconclusive first attempt."""
        self.stage = "journal"
        self.root.mkdir(mode=0o700)
        self.root_info = _private_directory(self.root)
        self.started = True
        self.mark(
            "attempt", head=self.head.hex(), operation_id=self.binding.operation_id
        )

    def intact(self) -> bool:
        """Require the same earlier markers under the original private root."""
        if not (
            os.path.samestat(self.root_info, _private_directory(self.root))
            and {path.name for path in self.root.iterdir()} == self.journal.keys()
        ):
            return False
        for name, (prior, raw) in self.journal.items():
            path = self.root / name
            info = path.lstat()
            if not (
                stat.S_ISREG(info.st_mode)
                and info.st_nlink == 1
                and (os.name != "posix" or not info.st_mode & 0o077)
                and os.path.samestat(info, prior)
                and resolve_within(self.root, name) == path
            ):
                return False
            with path.open("rb") as stream:
                if (
                    not os.path.samestat(info, os.fstat(stream.fileno()))
                    or stream.read(len(raw) + 1) != raw
                ):
                    return False
        return True

    def mark(self, name: str, **fields: object) -> str:
        """Persist only closed, non-secret observations. Never overwrite a prior marker."""
        require(self.intact())
        filename = safe_name_component(name) + ".json"
        path = resolve_within(self.root, filename)
        require(path == self.root / filename)
        raw = json.dumps(
            fields, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
        fd = os.open(
            path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
            0o600,
        )
        with os.fdopen(fd, "wb") as output:
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())
            self.journal[filename] = (os.fstat(output.fileno()), raw)
        require(self.intact())
        return hashlib.sha256(raw).hexdigest()
