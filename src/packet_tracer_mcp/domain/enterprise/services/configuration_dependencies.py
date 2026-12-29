"""Deterministic topological ordering shared by configuration and control plans."""

from __future__ import annotations

import heapq
from collections.abc import Sequence
from enum import Enum
from typing import Protocol, TypeVar

from ..models.configuration import ConfigurationAction


class ConfigurationDependencyError(ValueError):
    """Identify the actions involved in a missing, repeated or cyclic dependency."""

    def __init__(self, message: str, action_ids: list[str]) -> None:
        """Retain sorted identifiers so callers can report the affected actions."""
        super().__init__(message)
        self.action_ids = action_ids


class DependencyAction(Protocol):
    """Read the ordering fields without requiring a writable integer phase."""

    @property
    def id(self) -> str:
        """Return the identifier used by dependent actions."""

    @property
    def phase(self) -> int:
        """Return the sort priority of the plan-specific phase."""

    @property
    def depends_on(self) -> Sequence[str]:
        """List the identifiers that must precede this action."""

    @property
    def action_type(self) -> Enum:
        """Identify the action for deterministic tie breaking."""


ActionT = TypeVar("ActionT", bound=DependencyAction)


def _stable_key(action: DependencyAction) -> tuple[int, str, str, str]:
    target_id = getattr(action, "device_id", getattr(action, "host_device_id", ""))
    return (int(action.phase), target_id, action.action_type.value, action.id)


def order_dependency_actions(actions: list[ActionT]) -> list[ActionT]:
    """Order the dependency graph with stable tie breaking among ready actions."""
    by_id = {action.id: action for action in actions}
    if len(by_id) != len(actions):
        duplicates = sorted(
            action_id
            for action_id in by_id
            if sum(action.id == action_id for action in actions) > 1
        )
        raise ConfigurationDependencyError("Duplicate action IDs.", duplicates)

    missing = sorted(
        {
            dependency
            for action in actions
            for dependency in action.depends_on
            if dependency not in by_id
        }
    )
    if missing:
        raise ConfigurationDependencyError("Missing action dependencies.", missing)

    indegree = {action.id: len(set(action.depends_on)) for action in actions}
    dependents: dict[str, list[str]] = {action.id: [] for action in actions}
    for action in actions:
        for dependency in set(action.depends_on):
            dependents[dependency].append(action.id)

    ready: list[tuple[tuple[int, str, str, str], str]] = []
    for action in actions:
        if indegree[action.id] == 0:
            heapq.heappush(ready, (_stable_key(action), action.id))

    ordered: list[ActionT] = []
    while ready:
        _, action_id = heapq.heappop(ready)
        action = by_id[action_id]
        ordered.append(action)
        for dependent_id in sorted(dependents[action_id]):
            indegree[dependent_id] -= 1
            if indegree[dependent_id] == 0:
                dependent = by_id[dependent_id]
                heapq.heappush(ready, (_stable_key(dependent), dependent_id))

    if len(ordered) != len(actions):
        cycle = sorted(
            action_id for action_id, degree in indegree.items() if degree > 0
        )
        raise ConfigurationDependencyError("Action dependency cycle detected.", cycle)
    return ordered


def order_configuration_actions(
    actions: list[ConfigurationAction],
) -> list[ConfigurationAction]:
    """Order configuration actions through the shared dependency graph."""
    return order_dependency_actions(actions)
