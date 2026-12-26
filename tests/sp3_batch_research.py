"""Synthetic P0-C experiment. No transport, retry, reader or product status."""

from collections import Counter, defaultdict
from dataclasses import dataclass

from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureEmailClient,
    SendMailMessage,
    ServicePlan,
    ServiceVerificationKind,
    mail_message_text,
)
from packet_tracer_mcp.infrastructure.execution.enterprise_service_runtime import (
    MAILBOX_SCAN_LIMIT,
)


@dataclass(frozen=True)
class Envelope:
    """Ephemeral synthetic fields. The reference is not a field of a received row."""

    sender: str
    recipient: str
    subject: str
    body: str


@dataclass(frozen=True)
class Batch:
    """One fixed account on one PC, with one expected envelope per reference."""

    server: str
    pc: str
    account: str
    messages: dict[str, Envelope]


def batches(plan: ServicePlan) -> list[Batch]:
    """Project an already compiled, bound, single-server research fixture."""
    clients = [a for a in plan.actions if isinstance(a, ConfigureEmailClient)]
    accounts = {a.mail_id: a.host_device_id for a in clients}
    if len(accounts) != len(clients) or len(set(accounts.values())) != len(clients):
        return []
    sends = [a for a in plan.actions if isinstance(a, SendMailMessage)]
    if (
        not sends
        or len({s.host_device_id for s in sends}) != len(sends)
        or len({s.message_ref for s in sends}) != len(sends)
        or len({s.nonce for s in sends if s.nonce}) != len(sends)
    ):
        return []
    retrievals = {
        r.action_id: r
        for r in plan.verification_expectations
        if r.kind == ServiceVerificationKind.POP3_RETRIEVE
    }
    if len({r.host_device_id for r in retrievals.values()}) != 1:
        return []
    groups = defaultdict(dict)
    for send in sends:
        row = retrievals.get(send.id)
        if (
            not row
            or row.client_device_id != accounts.get(send.recipient_mail_id)
            or row.expected["nonce"] != send.nonce
            or row.expected["message_ref"] != send.message_ref
        ):
            return []
        text = mail_message_text(send.nonce)
        key = (row.host_device_id, row.client_device_id, send.recipient_mail_id)
        groups[key][send.message_ref] = Envelope(
            send.sender_mail_id, send.recipient_mail_id, text, text
        )
    return [Batch(*key, messages) for key, messages in groups.items()]


@dataclass(frozen=True)
class Binding:
    """Opaque fixture identities including process and handle incarnations."""

    session: str
    document: str
    deployment: str
    execution: str
    window: str
    pc: str
    account: str


@dataclass(frozen=True)
class Trace:
    """One synthetic history. Totals are independent of enumerated row counts."""

    before_owner: Binding
    after_owner: Binding
    server_id: str
    account: str
    settled_refs: tuple[str, ...]
    server: tuple[Envelope, ...]
    after: tuple[Envelope, ...]
    server_total: int | None
    after_total: int | None
    before: tuple[Envelope, ...] = ()
    before_total: int | None = 0
    server_tick: int = 1
    before_tick: int = 2
    fetch_tick: int = 3
    after_tick: int = 4
    fetch_count: int = 1
    baseline_clean: bool = True
    before_structure_complete: bool = True
    before_focus_stable: bool = True
    before_within_budget: bool = True
    before_not_cancelled: bool = True
    # Unprefixed flags below are sampled after reserving the only fetch.
    structure_complete: bool = True
    focus_stable: bool = True
    within_budget: bool = True
    not_cancelled: bool = True
    fetch_reply: bool = True
    decoy_unchanged: bool = True
    view_restored: bool = True
    released: bool = True


@dataclass(frozen=True)
class Outcome:
    """Hypothetical fetch budget used and matched references, never mail data."""

    fetches: int
    matches: tuple[str, ...] = ()


def _confirmed(*values: bool) -> bool:
    return all(v is True for v in values)


def evaluate(group: Batch, owner: Binding, t: Trace) -> Outcome:
    """Replay a single group, allowing at most one hypothetical fetch."""
    wanted = Counter(group.messages.values())
    if (
        (owner.pc, owner.account) != (group.pc, group.account)
        or any(not value for value in vars(owner).values())
        or t.before_owner != owner
        or (t.server_id, t.account) != (group.server, group.account)
        or Counter(t.settled_refs) != Counter(group.messages.keys())
        or not 0 < len(group.messages) <= MAILBOX_SCAN_LIMIT
        or len(wanted) != len(group.messages)
        or not (t.server_tick < t.before_tick < t.fetch_tick)
        or type(t.before_total) is not int
        or t.before_total != 0
        or t.before != ()
        or type(t.server_total) is not int
        or t.server_total != len(t.server)
        or Counter(t.server) != wanted
        or not _confirmed(
            t.baseline_clean,
            t.before_structure_complete,
            t.before_focus_stable,
            t.before_within_budget,
            t.before_not_cancelled,
        )
    ):
        return Outcome(0)
    if (
        type(t.fetch_count) is not int
        or t.fetch_count != 1
        or t.fetch_reply is not True
        or t.after_tick <= t.fetch_tick
        or t.after_owner != owner
        or type(t.after_total) is not int
        or t.after_total != len(t.after)
        or Counter(t.after) != wanted
        or not _confirmed(
            t.structure_complete,
            t.focus_stable,
            t.within_budget,
            t.not_cancelled,
            t.decoy_unchanged,
            t.view_restored,
            t.released,
        )
    ):
        return Outcome(1)
    return Outcome(1, tuple(sorted(group.messages)))
