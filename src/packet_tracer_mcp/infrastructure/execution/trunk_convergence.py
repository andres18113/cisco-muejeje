"""Observe every expected trunk round-robin until all of them forward.

`trunk_learning_target_ms` and `trunk_cohort_may_continue` decide, from
retained observations alone, whether the one learning extension is earned.
`TrunkConvergence` owns a single verification episode: its rounds, the PVST
boundary read behind the extension, and the evidence every result carries.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ...domain.enterprise.models.configuration import (
    VerificationExpectation,
    VerificationKind,
)
from ...domain.enterprise.models.configuration_runtime import (
    ConvergenceReport,
    FieldVerificationStatus,
    RuntimeVerification,
)
from ...domain.enterprise.models.discovery import DeviceInitializationResult
from ...shared.utils import same_interface_name
from .bounded_terminal_channel import RegisteredIosReader
from .forwarding_evidence import attributed_read
from .ios_terminal import (
    DeviceIdentityProvenance,
    OperationalQueryId,
    parse_show_interfaces_trunk,
)
from .simulation_time_convergence import (
    BoundedPvstLearningExtension,
    SimulationTimeConvergenceResult,
    pvst_learning_progress_target_ms,
)
from .trunk_observation import (
    expected_trunk_interface,
    expected_trunk_vlans,
    observed_trunk_fields,
    trunk_failure_dimension,
    trunk_observation,
    trunk_observation_message,
    trunk_observation_signature,
    trunk_observation_status,
    trunk_observation_verified,
    trunk_transition_payload,
)

Observation = dict[str, object]
#: Poll one inspection under the runtime's own trunk budget and controls.
TrunkWait = Callable[[Callable[[], dict]], DeviceInitializationResult]
#: Read one device's PVST boundary through the registered observer.
BoundaryObserver = Callable[[str], dict[str, object]]

_CONFIGURED_FIELDS = ("interface", "status", "allowed_vlans", "active_vlans")


def _boundary_port_state(
    instance: Mapping[str, Any], interface: str
) -> tuple[bool, str]:
    """Return whether the first matching port row is present, and its state."""
    port = next(
        (
            item
            for item in instance.get("ports", [])
            if isinstance(item, dict)
            and same_interface_name(str(item.get("interface") or ""), interface)
        ),
        None,
    )
    if port is None:
        return False, ""
    return port.get("row_present") is True, str(port.get("state")).upper()


def trunk_expectation_learning_target_ms(
    expectation: VerificationExpectation,
    observed: Mapping[str, object],
    boundary: object,
    *,
    allow_forwarding: bool = False,
) -> float | None:
    """Return the simulation progress one still-learning trunk would need.

    The trunk itself must be verified in every configured dimension and fail
    only in forwarding, and an authoritative boundary read of the same device
    must show the port in exactly LRN for each expected VLAN, all under one
    qualified forward delay. `allow_forwarding` also accepts FWD, for a trunk
    whose VLANs settle at different times inside a granted extension.
    """
    fields = observed.get("fields")
    if not isinstance(fields, dict):
        return None
    if any(
        fields.get(name) is not FieldVerificationStatus.VERIFIED
        for name in _CONFIGURED_FIELDS
    ):
        return None
    if fields.get("forwarding_vlans") is not FieldVerificationStatus.FAILED:
        return None
    if (
        not isinstance(boundary, dict)
        or boundary.get("authoritative") is not True
        or boundary.get("device_name") != expectation.device_name
    ):
        return None
    instances = {
        item.get("vlan_id"): item
        for item in boundary.get("instances", [])
        if isinstance(item, dict)
    }
    interface = expected_trunk_interface(expectation)
    allowed_states = {"LRN", "FWD"} if allow_forwarding else {"LRN"}
    targets: set[float] = set()
    for vlan_id in expected_trunk_vlans(expectation):
        instance = instances.get(vlan_id)
        if instance is None or instance.get("authoritative") is not True:
            return None
        target = pvst_learning_progress_target_ms(instance.get("forward_delay_seconds"))
        if target is None:
            return None
        targets.add(target)
        row_present, state = _boundary_port_state(instance, interface)
        if not row_present or state not in allowed_states:
            return None
    return targets.pop() if len(targets) == 1 else None


def trunk_learning_target_ms(
    expectations: Sequence[VerificationExpectation],
    latest: Mapping[str, Observation],
    boundaries: Mapping[str, Observation],
) -> float | None:
    """Return the one target every unverified trunk shares, if each earns it."""
    targets: set[float] = set()
    for expectation in expectations:
        observed = latest.get(expectation.id, {})
        if trunk_observation_verified(observed):
            continue
        target = trunk_expectation_learning_target_ms(
            expectation, observed, boundaries.get(expectation.device_name)
        )
        if target is None:
            return None
        targets.add(target)
    return targets.pop() if len(targets) == 1 else None


def trunk_cohort_may_continue(
    cohort: Sequence[VerificationExpectation],
    latest: Mapping[str, Observation],
    boundaries: Mapping[str, Observation],
) -> bool:
    """Whether each trunk of a granted cohort is verified or still learning."""
    return bool(cohort) and all(
        trunk_observation_verified(latest.get(expectation.id, {}))
        or trunk_expectation_learning_target_ms(
            expectation,
            latest.get(expectation.id, {}),
            boundaries.get(expectation.device_name),
            allow_forwarding=True,
        )
        is not None
        for expectation in cohort
    )


@dataclass
class _Round:
    """What one round read, held back until every device answered."""

    observations: dict[str, Observation] = field(default_factory=dict)
    signatures: dict[str, tuple[object, ...]] = field(default_factory=dict)
    correlated: dict[str, Observation] = field(default_factory=dict)


@dataclass(frozen=True)
class _BoundaryRefresh:
    """The one re-read that follows a wait that ended without forwarding."""

    expectation_ids: frozenset[str]
    performed: bool = False
    complete: bool = False
    error: str = ""


@dataclass(frozen=True)
class _Extension:
    """The one learning extension: who earned it, how much, and its result."""

    expectation_ids: frozenset[str] = frozenset()
    target_ms: float | None = None
    result: SimulationTimeConvergenceResult | None = None


class TrunkConvergence:
    """Run one trunk verification episode and retain every transition."""

    def __init__(
        self,
        expectations: Sequence[VerificationExpectation],
        ios: RegisteredIosReader,
        *,
        wait: TrunkWait,
        learning_extension: BoundedPvstLearningExtension,
        observe_boundary: BoundaryObserver | None,
        clock: Callable[[], float],
    ) -> None:
        """Bind the episode's expectations and every effect it may have."""
        self._expectations = tuple(expectations)
        self._ios = ios
        self._wait = wait
        self._learning_extension = learning_extension
        self._observe_boundary = observe_boundary
        self._clock = clock
        self._devices: dict[str, list[VerificationExpectation]] = defaultdict(list)
        for expectation in self._expectations:
            self._devices[expectation.device_name].append(expectation)
        self._sample_round = 0
        self._latest: dict[str, Observation] = {}
        self._signatures: dict[str, tuple[object, ...]] = {}
        self._transitions: dict[str, list[Observation]] = defaultdict(list)
        self._round_failures: list[Observation] = []
        self._boundaries: dict[str, Observation] = {}
        #: The expectations of the extension being spent, empty outside it.
        self._extending: tuple[VerificationExpectation, ...] = ()

    def verify(self) -> list[RuntimeVerification]:
        """Wait, extend at most once, and report each expectation in order."""
        if not self._expectations:
            return []
        started = self._clock()
        initial = self._wait(self._inspect)
        refresh = self._refresh_boundary(converged=initial.configuration_channel)
        extension = self._extend(refresh, converged=initial.configuration_channel)
        elapsed_ms = int((self._clock() - started) * 1000)
        return [
            self._result(
                expectation,
                initial_rounds=initial.attempts,
                refresh=refresh,
                extension=extension,
                elapsed_ms=elapsed_ms,
            )
            for expectation in self._expectations
        ]

    def _unverified(self) -> frozenset[str]:
        return frozenset(
            expectation.id
            for expectation in self._expectations
            if not trunk_observation_verified(self._latest.get(expectation.id, {}))
        )

    def _selected(
        self, expectation_ids: frozenset[str]
    ) -> tuple[VerificationExpectation, ...]:
        return tuple(item for item in self._expectations if item.id in expectation_ids)

    def _refresh_boundary(self, *, converged: bool) -> _BoundaryRefresh:
        """Read each pending device's boundary, then its trunks once more."""
        pending = self._unverified()
        if converged or self._observe_boundary is None:
            return _BoundaryRefresh(pending)
        for device_name in sorted(
            {expectation.device_name for expectation in self._selected(pending)}
        ):
            self._boundaries[device_name] = self._read_boundary(device_name)
        if not self._boundaries:
            return _BoundaryRefresh(pending)
        try:
            inspection = self._inspect(pending)
            error = str(inspection.get("failure_reason") or "")
            complete = bool(inspection["configuration_channel"] and not error)
        except Exception as exc:
            error, complete = f"{type(exc).__name__}: {exc}", False
        return _BoundaryRefresh(pending, performed=True, complete=complete, error=error)

    def _extend(self, refresh: _BoundaryRefresh, *, converged: bool) -> _Extension:
        """Spend the single learning window when every pending trunk earned it."""
        if converged or refresh.complete or refresh.error:
            return _Extension()
        candidates = refresh.expectation_ids & self._unverified()
        cohort = self._selected(candidates)
        target_ms = trunk_learning_target_ms(cohort, self._latest, self._boundaries)
        if target_ms is None:
            return _Extension()
        self._extending = cohort
        try:
            result = self._learning_extension.grant(
                lambda: self._inspect(candidates),
                required_simulation_progress_ms=target_ms,
            )
        finally:
            self._extending = ()
        return _Extension(candidates, target_ms, result)

    def _inspect(
        self, expectation_ids: frozenset[str] | None = None
    ) -> dict[str, object]:
        """Read one round and accept it only when every device answered."""
        self._sample_round += 1
        current = _Round()
        try:
            for device_name in sorted(self._devices):
                expectations = [
                    expectation
                    for expectation in self._devices[device_name]
                    if expectation_ids is None or expectation.id in expectation_ids
                ]
                if expectations:
                    self._read_device(device_name, expectations, current)
        except Exception as exc:
            failure_reason = f"{type(exc).__name__}: {exc}"
            self._round_failures.append(
                {"sample_round": self._sample_round, "failure_reason": failure_reason}
            )
            return {
                "found": bool(self._latest),
                "configuration_channel": False,
                "failure_reason": failure_reason,
            }
        self._accept(current)
        complete = bool(self._latest) and all(
            trunk_observation_verified(self._latest[item.id])
            for item in self._expectations
        )
        return {
            "found": bool(self._latest),
            "configuration_channel": complete,
            "failure_reason": "",
            "continuation_authorized": complete or self._learning_may_continue(),
        }

    def _learning_may_continue(self) -> bool:
        if self._extending:
            return trunk_cohort_may_continue(
                self._extending, self._latest, self._boundaries
            )
        return (
            trunk_learning_target_ms(self._expectations, self._latest, self._boundaries)
            is not None
        )

    def _read_device(
        self,
        device_name: str,
        expectations: Sequence[VerificationExpectation],
        current: _Round,
    ) -> None:
        """Read one device's trunk table and, when it is due, its boundary."""
        show = self._ios.execute(device_name, OperationalQueryId.SHOW_INTERFACES_TRUNK)
        authoritative = attributed_read(show, device_name)
        rows = parse_show_interfaces_trunk(show.output) if authoritative else []
        changed: list[str] = []
        for expectation in expectations:
            interface = expected_trunk_interface(expectation)
            row = next(
                (
                    item
                    for item in rows
                    if same_interface_name(item.interface, interface)
                ),
                None,
            )
            observed = trunk_observation(
                expectation, show, row, authoritative=authoritative
            )
            signature = trunk_observation_signature(observed)
            current.observations[expectation.id] = observed
            current.signatures[expectation.id] = signature
            if self._signatures.get(expectation.id) != signature:
                changed.append(expectation.id)
        # An extension is only ever justified by a boundary read from THIS
        # round: an unchanged trunk row must not keep an earlier LRN alive.
        # Only a device that still has a pending expectation feeds that
        # authority, so no other device pays for a read the decision never
        # consults.
        refresh_boundary = bool(self._extending) and any(
            not trunk_observation_verified(current.observations[item.id])
            for item in expectations
        )
        if not changed and not refresh_boundary:
            return
        correlated = self._read_boundary(device_name)
        if refresh_boundary:
            self._boundaries[device_name] = correlated
        for identifier in changed:
            current.correlated[identifier] = correlated

    def _accept(self, current: _Round) -> None:
        """Retain a complete round and a transition for each changed trunk."""
        self._latest.update(current.observations)
        for identifier, signature in current.signatures.items():
            if self._signatures.get(identifier) == signature:
                continue
            self._signatures[identifier] = signature
            transition: Observation = {
                "sample_round": self._sample_round,
                **trunk_transition_payload(current.observations[identifier]),
            }
            if self._observe_boundary is not None:
                transition["correlated_stp"] = current.correlated.get(identifier, {})
            self._transitions[identifier].append(transition)

    def _read_boundary(self, device_name: str) -> Observation:
        """Read one PVST boundary, normalized so absence cannot authorize.

        Every caller of the registered observer needs the same three outcomes
        collapsed into one object -- no observer, a raised read, or a result
        that is not an object at all -- because an extension decision reads
        these dicts and a missing ``authoritative`` must fail closed rather
        than raise inside a convergence round.
        """
        if self._observe_boundary is None:
            return {}
        try:
            observed = self._observe_boundary(device_name)
        except Exception as exc:
            return {
                "authoritative": False,
                "failure_reason": f"{type(exc).__name__}: {exc}",
            }
        if not isinstance(observed, dict):
            return {
                "authoritative": False,
                "failure_reason": (
                    "The PVST boundary observer returned a non-object result."
                ),
            }
        return observed

    def _result(
        self,
        expectation: VerificationExpectation,
        *,
        initial_rounds: int,
        refresh: _BoundaryRefresh,
        extension: _Extension,
        elapsed_ms: int,
    ) -> RuntimeVerification:
        """Report one trunk from its terminal observation and its history."""
        observed = self._latest.get(expectation.id, {})
        fields = observed_trunk_fields(observed)
        status = trunk_observation_status(fields)
        authoritative = bool(observed.get("authoritative"))
        return RuntimeVerification(
            expectation_id=expectation.id,
            status=status,
            evidence_method=(
                "fresh_show_interfaces_trunk_configuration"
                if expectation.kind is VerificationKind.TRUNK_CONFIGURATION
                else "fresh_show_interfaces_trunk"
            ),
            fresh_evidence=authoritative,
            fields=fields,
            message=trunk_observation_message(expectation, observed, fields, status),
            convergence=ConvergenceReport(
                attempts=self._sample_round,
                elapsed_ms=elapsed_ms,
                final_status=status,
                last_observable_state=json.dumps(
                    trunk_transition_payload(observed),
                    sort_keys=True,
                    separators=(",", ":"),
                ),
                details={
                    "kind": "trunk_round_robin",
                    "device_name": expectation.device_name,
                    "interface": expected_trunk_interface(expectation),
                    "expected_vlans": sorted(expected_trunk_vlans(expectation)),
                    "sample_rounds": self._sample_round,
                    "initial_sample_rounds": initial_rounds,
                    "learning_extension_candidate": extension.target_ms is not None,
                    "learning_extension_expectation_ids": sorted(
                        extension.expectation_ids
                    ),
                    "learning_boundary_expectation_ids": sorted(
                        refresh.expectation_ids
                    ),
                    **self._learning_extension.evidence(
                        extension.result, requested_progress_ms=extension.target_ms
                    ),
                    "learning_boundary_refresh_performed": refresh.performed,
                    "learning_boundary_refresh_complete": refresh.complete,
                    "learning_boundary_refresh_error": refresh.error,
                    "learning_boundary_stp": self._boundaries.get(
                        expectation.device_name
                    ),
                    "transitions": self._transitions.get(expectation.id, []),
                    "round_failures": self._round_failures,
                    "terminal_authority": (
                        "AUTHORITATIVE" if authoritative else "UNOBSERVABLE"
                    ),
                    "terminal_identity_confirmed": bool(
                        observed.get("observed_device_name") == expectation.device_name
                        and observed.get("device_identity_provenance")
                        == DeviceIdentityProvenance.CONFIRMED_UNIQUE.value
                    ),
                    "terminal_failure_dimension": trunk_failure_dimension(
                        observed, fields
                    ),
                },
            ),
        )
