"""Interpret the final native DHCP lease samples independently of acquisition."""

from ..models.service_runtime import ObservationFact

REQUIRED_STABLE_LEASE_READS = 2


def native_lease_observation(
    *,
    stable_samples: int,
    pending_attribution: bool,
    group_failure: tuple[ObservationFact, str] | None = None,
    local_failure: tuple[ObservationFact, str, int] | None = None,
) -> tuple[ObservationFact, str]:
    """Resolve one client's observation after a bounded sampling window.

    A shared failure invalidates every client's claim. The caller retains the
    first local failure and its sample independently. With no stable join,
    pending attribution distinguishes an incomplete read or an address
    awaiting attribution from an observed unassigned client.
    """
    if group_failure is not None:
        return group_failure
    if local_failure is not None:
        return local_failure[:2]
    if stable_samples >= REQUIRED_STABLE_LEASE_READS:
        return ObservationFact.OBSERVED, ""
    if pending_attribution:
        return ObservationFact.INCONCLUSIVE, "native_lease_attribution_incomplete"
    return ObservationFact.CONTRADICTED, "native_client_unassigned_in_window"
