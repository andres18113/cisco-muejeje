"""What one guarded native DHCP-mode response proves about its action.

Acceptance, the guard, the setter call and the observed mode are separate
facts. A missing, malformed or incomplete response never becomes a
postcondition.
"""

from __future__ import annotations

import json
from typing import Any

from ...domain.enterprise.models.configuration import SetEndpointDhcp
from ...domain.enterprise.models.configuration_runtime import RuntimeActionMutation
from ...domain.enterprise.models.execution import (
    DispatchFact,
    FootprintFact,
    PostconditionFact,
    ResultFact,
    TransitionFact,
)

#: Both spellings Packet Tracer uses for a client without an address.
_NO_ADDRESS = frozenset({"", "0.0.0.0"})


def unsupported_native_mode(
    action: SetEndpointDhcp, batch_id: str
) -> RuntimeActionMutation:
    """Report a binding no guard can read; nothing was submitted."""
    return RuntimeActionMutation(
        action_id=action.id,
        applied=False,
        batch_id=batch_id,
        dispatch=DispatchFact.NOT_SUBMITTED,
        result=ResultFact.NOT_APPLICABLE,
        attempted=None,
        cause="native_mode_binding_unsupported",
    )


def decide_native_mode(
    action: SetEndpointDhcp, batch_id: str, body: str | None
) -> RuntimeActionMutation:
    """Interpret one response body; ``None`` leaves acceptance unknown."""
    if body is None:
        return RuntimeActionMutation(
            action_id=action.id,
            applied=False,
            batch_id=batch_id,
            dispatch=DispatchFact.ACCEPTANCE_UNKNOWN,
            result=ResultFact.NOT_OBSERVED,
            postcondition=PostconditionFact.UNOBSERVED,
            transition=TransitionFact.UNOBSERVED,
            footprint=FootprintFact.NOT_APPLICABLE,
            attempted=None,
            cause="native_mode_result_unobserved",
        )
    try:
        payload = json.loads(body)
    except (TypeError, ValueError, RecursionError):
        payload = None
    if not isinstance(payload, dict) or (
        payload.get("device") != action.device_name
        or payload.get("interface") != action.interface
        or not isinstance(payload.get("attempted"), bool)
        or not isinstance(payload.get("call_error"), str)
        or not isinstance(payload.get("read_error"), str)
    ):
        return RuntimeActionMutation(
            action_id=action.id,
            applied=True,
            batch_id=batch_id,
            dispatch=DispatchFact.ACCEPTED,
            result=ResultFact.CORRELATED,
            postcondition=PostconditionFact.UNOBSERVED,
            transition=TransitionFact.UNOBSERVED,
            footprint=FootprintFact.NOT_APPLICABLE,
            attempted=None,
            cause="native_mode_response_malformed",
        )
    if payload["attempted"] is False:
        return RuntimeActionMutation(
            action_id=action.id,
            applied=True,
            batch_id=batch_id,
            dispatch=DispatchFact.ACCEPTED,
            result=ResultFact.CORRELATED,
            postcondition=PostconditionFact.UNOBSERVED,
            transition=TransitionFact.NOT_APPLICABLE,
            footprint=FootprintFact.COVERED,
            attempted=False,
            cause="native_mode_guard_refused",
        )
    pre = _client_reading(payload.get("pre"))
    post = _client_reading(payload.get("post"))
    if (
        pre is None
        or post is None
        or payload["read_error"]
        or payload["call_error"]
        or pre["mode"]
        or not _unaddressed(pre)
    ):
        return RuntimeActionMutation(
            action_id=action.id,
            applied=True,
            batch_id=batch_id,
            dispatch=DispatchFact.ACCEPTED,
            result=ResultFact.CORRELATED,
            postcondition=PostconditionFact.UNOBSERVED,
            transition=TransitionFact.UNOBSERVED,
            footprint=FootprintFact.COVERED,
            attempted=True,
            cause="native_mode_read_or_call_unobserved",
            call_error=payload["call_error"],
        )
    satisfied = post["mode"] and _unaddressed(post)
    return RuntimeActionMutation(
        action_id=action.id,
        applied=True,
        batch_id=batch_id,
        dispatch=DispatchFact.ACCEPTED,
        result=ResultFact.CORRELATED,
        postcondition=(
            PostconditionFact.SATISFIED if satisfied else PostconditionFact.UNSATISFIED
        ),
        transition=(
            TransitionFact.CHANGED if pre != post else TransitionFact.UNCHANGED
        ),
        footprint=FootprintFact.COVERED,
        attempted=True,
    )


def _client_reading(value: object) -> dict[str, Any] | None:
    """Return one client read only when every field has its measured type."""
    if (
        isinstance(value, dict)
        and isinstance(value.get("mode"), bool)
        and isinstance(value.get("ip"), str)
        and isinstance(value.get("mask"), str)
    ):
        return value
    return None


def _unaddressed(reading: dict[str, Any]) -> bool:
    return reading["ip"] in _NO_ADDRESS and reading["mask"] in _NO_ADDRESS
