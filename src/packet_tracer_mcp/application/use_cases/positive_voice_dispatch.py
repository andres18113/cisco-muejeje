"""Dispatch typed batches and judge them by what the runtime published.

Acceptance is all a dispatch can establish.  Whether the backend now holds the
intended state is read elsewhere, on its own surface.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from .positive_voice_evidence import LifecycleJournal
from .positive_voice_plan import EXTENSIONS, VOICE_GATEWAY, VoiceSlicePlan
from .positive_voice_ports import VoiceCallControlRuntime


def mutation_applied(result: object) -> bool:
    """Return whether the typed runtime stated this mutation was applied.

    `applied` is the field `PhysicalMutationResult` and `RuntimeActionMutation`
    both publish, and it is read with NO fail-open default.  A result that does
    not carry it has stated nothing, and a result that carries some other,
    older flag has still not stated this one: only `applied` decides.
    """
    return bool(getattr(result, "applied", False))


def apply_batch(
    runner: Callable[[list], Sequence[object] | None], actions: list, errors: list[str]
) -> bool:
    """Judge a typed batch by the field the runtime actually publishes.

    A batch that comes back short of one mutation per action is the same
    missing statement: the actions with no result were never judged, and
    calling the batch applied would be judging them by their absence.
    """
    try:
        results = runner(actions)
    except Exception as exc:
        errors.append(f"apply_raised: {type(exc).__name__}: {exc}")
        return False
    mutations = list(results or ())
    refusals: list[str] = []
    if len(mutations) != len(actions):
        refusals.append(
            f"apply_incomplete: {len(mutations)} mutations for {len(actions)} actions"
        )
    for item in mutations:
        if mutation_applied(item):
            continue
        action_id = getattr(item, "action_id", "")
        message = getattr(item, "message", "")
        refusals.append(f"action_failed:{action_id}: {message}")
    errors.extend(refusals)
    return not refusals


def apply_voice_bootstrap(
    call_control: VoiceCallControlRuntime,
    plan: VoiceSlicePlan,
    journal: LifecycleJournal,
    errors: list[str],
) -> bool:
    """Dispatch option 150, CME, the bindings and the CNF files as one batch."""
    applied = apply_batch(
        call_control.apply_actions, plan.call_control_actions(), errors
    )
    journal.record("WHEN_OPTION150_APPLIED", applied, VOICE_GATEWAY)
    journal.record("WHEN_CME_ENABLED", applied, "telephony-service")
    journal.record("WHEN_PHONE_BINDING_EXISTS", applied, ", ".join(EXTENSIONS))
    journal.record("WHEN_CNF_FILES_GENERATED", applied, "create cnf-files")
    return applied
