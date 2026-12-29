"""Decide what a retained convergence stop reason can establish."""

from ..models.configuration_runtime import ConvergenceOutcome

#: Stop causes that mean the OBSERVER ran out of authority, not that the
#: network answered.  Each one leaves whatever sample was last retained
#: describing a round the observer could not complete, so none of them may
#: support a network verdict.  ``wall_clock_safety_cap`` is here deliberately:
#: it means the qualified simulation budget was NOT spent.
OBSERVER_INCOMPLETE_STOP_REASONS = frozenset(
    {
        "simulation_clock_read_failed",
        "simulation_clock_unobservable",
        "simulation_clock_not_realtime",
        "simulation_clock_invalid",
        "simulation_clock_untyped",
        "simulation_clock_regressed",
        "wall_clock_safety_cap",
        "inspection_failed",
    }
)

#: Stop causes where a fresh sample ended the authority, so the terminal state
#: is the answer.  ``not_authorized`` means no extension was ever granted and
#: the initial convergence's own terminal sample stands.
NETWORK_MEASURED_STOP_REASONS = frozenset(
    {
        "simulation_progress_exhausted",
        "continuation_unauthorized",
        "not_authorized",
    }
)


def classify_extension_stop_reason(stop_reason: object) -> ConvergenceOutcome:
    """Map one retained stop cause to what it may legitimately conclude.

    An unrecognised token fails closed as ``OBSERVER_INCOMPLETE``: a stop
    cause this classifier does not know is not a cause it may let speak for
    the network.  This must stay total -- it runs while a conclusion is
    being formed, so malformed evidence has to fail closed rather than
    raise past the caller.
    """
    if not isinstance(stop_reason, str):
        return ConvergenceOutcome.OBSERVER_INCOMPLETE
    if stop_reason == "converged":
        return ConvergenceOutcome.CONVERGED
    if stop_reason in NETWORK_MEASURED_STOP_REASONS:
        return ConvergenceOutcome.NETWORK_MEASURED
    return ConvergenceOutcome.OBSERVER_INCOMPLETE
