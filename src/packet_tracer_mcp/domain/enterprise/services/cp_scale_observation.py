"""CP-SCALE observation rules shared by acquisition and stage verification."""

from typing import Protocol

from ...models.typed_ping import TypedPingResult
from ..models.cp_scale_realtime import CP_SCALE_REALTIME_FIELDS, CPScaleRealtimeState


class _FixedSiteTarget(Protocol):
    @property
    def source_device_name(self) -> str: ...

    @property
    def destination_ipv4(self) -> str: ...


def core_forwarding_verified(result: TypedPingResult) -> bool:
    """Stop the fixed-address ping window on fresh positive evidence."""
    return bool(result.fresh_output_observed and result.reachable is True)


def site_forwarding_verified(check: _FixedSiteTarget, result: TypedPingResult) -> bool:
    """Require exact identity for a site verdict after the ping window closes."""
    return bool(
        core_forwarding_verified(result)
        and result.dispatched_destination == check.destination_ipv4
        and result.observed_device_name == check.source_device_name
        and result.device_identity_provenance == "confirmed_unique"
    )


def stp_retry_refusal(
    *,
    executed: bool,
    dispatch_accepted: bool,
    identity_confirmed: bool,
    ios_rejected: bool,
    continuation_failed: bool,
    truncated_by_pager: bool,
    output_complete: bool,
) -> str:
    """Return the first refusal or an empty reason for one qualified reread.

    After an incomplete pager capture, only confirmed cancellation permits the
    executor to report execution. Unknown terminal state takes precedence over
    command identity, device attribution and pager qualification.
    """
    if not executed:
        return "TERMINAL_NOT_CONFIRMED_SAFE"
    if not dispatch_accepted:
        return "DISPATCH_CORRUPTED"
    if not identity_confirmed:
        return "DEVICE_IDENTITY_NOT_CONFIRMED"
    if ios_rejected:
        return "IOS_REJECTED"
    if not continuation_failed or not truncated_by_pager or output_complete:
        return "NOT_A_QUALIFIED_PAGER_FAILURE"
    return ""


def realtime_boundary_error(state: CPScaleRealtimeState | None, edge: str) -> str:
    """Reject missing, simulated or ambiguous realtime observations."""
    if state is None or type(state) is not CPScaleRealtimeState:
        return (
            f"The simulation state {edge} the authoritative voice window was not "
            "observable, so the window cannot be attributed to REALTIME."
        )
    if (
        type(state.present) is not tuple
        or any(
            type(name) is not str or name not in CP_SCALE_REALTIME_FIELDS
            for name in state.present
        )
        or "observed" not in state.present
        or "simulation_mode" not in state.present
    ):
        return (
            f"The simulation state {edge} the authoritative voice window did not "
            "explicitly expose both observed and simulation_mode, so the window "
            "cannot be attributed to REALTIME."
        )
    if type(state.observed) is not bool or type(state.simulation_mode) is not bool:
        return (
            f"The simulation state {edge} the authoritative voice window did not "
            "contain explicit boolean observed and simulation_mode values, so the "
            "window cannot be attributed to REALTIME."
        )
    if state.observed is not True:
        return (
            f"The simulation state {edge} the authoritative voice window was not "
            "observable, so the window cannot be attributed to REALTIME."
        )
    if state.simulation_mode is True:
        return (
            f"Packet Tracer was in Simulation mode {edge} the authoritative voice "
            "window. Packets do not progress autonomously there, so the window "
            "is not a REALTIME acquisition."
        )
    return ""
