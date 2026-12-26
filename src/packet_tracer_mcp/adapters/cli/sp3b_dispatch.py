"""Single-use SMTP qualification inside an already owned disposable lab.

The launcher fixes the authenticated transport, verifies the deployment and
provides its unique, private evidence directory. Nothing here publishes a
send capability or clears a reservation.
"""

import hashlib
import json
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    RuntimeActionMutation,
)
from packet_tracer_mcp.domain.enterprise.models.execution import (
    DispatchFact,
    OperationSemantics,
    ResultFact,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import SendMailMessage
from packet_tracer_mcp.domain.enterprise.services.mail_census import MailCensus
from packet_tracer_mcp.shared.utils import resolve_within, safe_name_component


@dataclass(frozen=True)
class DispatchReceipt:
    """Request evidence only. Never a verdict on authentication or delivery."""

    status: str
    reason: str
    attempted: bool | None = None
    returned: bool | None = None
    channel_accepted: bool = False
    correlated: bool = False


def _consume(root: Path, key: str, binding: str) -> None:
    # A partial or interrupted write also consumes the reservation. No
    # check-then-create race and no cleanup path that makes the key reusable.
    name = safe_name_component(key) + ".json"
    path = resolve_within(root, name)
    if path != root / name:
        raise ValueError("reservation path changed")
    with path.open("x", encoding="ascii") as stream:
        json.dump(dict(binding=binding), stream)
        stream.flush()
        os.fsync(stream.fileno())


def dispatch_once(
    directory: Path,
    action: SendMailMessage,
    submit: Callable[[SendMailMessage], Sequence[RuntimeActionMutation]],
    *,
    channel: str,
    build: str,
    deployment_id: str,
    baseline: MailCensus,
) -> DispatchReceipt:
    """Reserve one PC and message ID before the sole call into the send runtime."""
    action = action.model_copy(deep=True)
    if not (
        build == "9.0.1.0858"
        and channel == "http"
        and deployment_id.startswith("qualification/")
        and deployment_id.removeprefix("qualification/").strip()
        and action.host_model == "PC-PT"
        and action.host_device_name
        and action.operation is OperationSemantics.EXECUTE_ONCE
        and re.fullmatch("[a-f0-9]{32}", action.nonce)
        and action.id == "sp3b-" + action.nonce
        and action.message_ref == "msg/" + action.nonce
        and isinstance(baseline, MailCensus)
        and baseline.sequence == 0
        and baseline.empty
        and baseline.recipient_username == action.recipient_username
        and baseline.binding == baseline.operation_binding(action)
    ):
        return DispatchReceipt("BLOCKED", "invalid_scope_or_baseline")
    owner = hashlib.sha256(action.host_device_name.casefold().encode()).hexdigest()
    binding = hashlib.sha256(
        json.dumps([build, channel, deployment_id, baseline.binding]).encode()
    ).hexdigest()
    try:
        root = directory.resolve(strict=True)
        _consume(root, "sender-" + owner, binding)
        _consume(root, "message-" + action.nonce, binding)
    except FileExistsError:
        return DispatchReceipt("BLOCKED", "already_reserved")
    except (OSError, ValueError):
        return DispatchReceipt("BLOCKED", "reservation_unavailable")
    try:
        (row,) = submit(action)
    except Exception:
        return DispatchReceipt("UNKNOWN", "submission_interrupted")
    if not (
        isinstance(row, RuntimeActionMutation)
        and row.action_id == action.id
        and row.operation is OperationSemantics.EXECUTE_ONCE
    ):
        return DispatchReceipt("UNKNOWN", "identity_mismatch")
    accepted = row.dispatch is DispatchFact.ACCEPTED
    correlated = row.result is ResultFact.CORRELATED
    if not (accepted and correlated):
        return DispatchReceipt(
            "UNKNOWN",
            "response_unavailable",
            channel_accepted=accepted,
            correlated=correlated,
        )
    returned = row.observation_details.get("smtp_request_return")
    if (
        row.attempted is not True
        or row.call_error
        or row.cause != "no_qualified_observation"
        or type(returned) is not bool
    ):
        return DispatchReceipt(
            "UNKNOWN", "call_unconfirmed", row.attempted, None, True, True
        )
    return DispatchReceipt(
        "VERIFIED" if returned else "FAILED",
        "native_return",
        True,
        returned,
        True,
        True,
    )
