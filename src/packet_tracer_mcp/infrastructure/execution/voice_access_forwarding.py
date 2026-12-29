"""Decide when signalled phone ports forward their voice VLAN.

One switch/VLAN group shares one registered spanning-tree query per round. The
sample, its failure dimension and the extension authority are pure; the group
wait only sequences reads through the executor, waiter and extension it is
given.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from ...domain.enterprise.models.configuration import VerificationExpectation
from ...domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    ConvergenceReport,
    FieldVerificationStatus,
    RuntimeVerification,
)
from ...domain.enterprise.models.discovery import DeviceInitializationResult
from .bounded_terminal_channel import RegisteredIosReader
from .forwarding_evidence import (
    spanning_tree_interface_rows,
    spanning_tree_sample_is_authoritative,
    spanning_tree_vlan_instance,
)
from .ios_terminal import (
    DeviceIdentityProvenance,
    IosCommandResult,
    OperationalQueryId,
)
from .simulation_time_convergence import (
    BoundedPvstLearningExtension,
    pvst_learning_progress_target_ms,
)

#: Poll one inspection under the runtime's own forwarding budget and controls.
ForwardingWait = Callable[[Callable[[], dict]], DeviceInitializationResult]


def _is_forwarding(state: str) -> bool:
    return state.startswith(("FWD", "FORW"))


def voice_access_learning_extension_is_authorized(
    observation: Mapping[str, object],
    *,
    device_name: str,
    expected_count: int,
    terminal_sample_round: int,
) -> bool:
    """Decide whether ONE protocol-sized PVST extension may be granted.

    The bounded window already closed without forwarding, so extending it is
    an authority decision and not a retry.  It is granted only when the run's
    own TERMINAL round -- never an earlier snapshot that merely survived a
    failed one -- is fresh, complete, uniquely attributed to this switch,
    carries the voice VLAN instance, resolves every expected port and leaves
    every still-pending port in exactly LRN.  A failed terminal round, LIS,
    BLK, a missing row or an identity this observer cannot attribute all fail
    closed, because none of them is the already-proven learning transition.
    """
    if expected_count <= 0 or not device_name:
        return False
    if observation.get("sample_round") != terminal_sample_round:
        return False
    if observation.get("authoritative") is not True:
        return False
    if observation.get("vlan_present") is not True:
        return False
    if observation.get("observed_device_name") != device_name:
        return False
    states = observation.get("states")
    if not isinstance(states, dict) or len(states) != expected_count:
        return False
    pending = False
    for state in states.values():
        text = str(state).upper()
        if text == "LRN":
            pending = True
            continue
        if not text.startswith(("FWD", "FORW")):
            return False
    return pending


@dataclass(frozen=True)
class VoiceForwardingSample:
    """One round's spanning-tree answer for a switch/VLAN group.

    The defaults describe a group whose first read never returned.
    """

    show: IosCommandResult | None = None
    states: dict[str, str] = field(default_factory=dict)
    authoritative: bool = False
    vlan_present: bool = False
    sample_round: int = 0
    forward_delay_seconds: object = None

    def forwarding(self, expected_count: int) -> bool:
        """Whether this round alone proves every expected port forwarding."""
        return bool(
            self.authoritative
            and len(self.states) == expected_count
            and all(_is_forwarding(state) for state in self.states.values())
        )

    def learning_target_ms(
        self, *, device_name: str, expected_count: int, terminal_round: int
    ) -> tuple[bool, float | None]:
        """Return the extension candidacy and the progress it would require."""
        candidate = voice_access_learning_extension_is_authorized(
            {
                "sample_round": self.sample_round,
                "authoritative": self.authoritative,
                "vlan_present": self.vlan_present,
                "observed_device_name": (
                    self.show.observed_device_name if self.show is not None else ""
                ),
                "states": self.states,
            },
            device_name=device_name,
            expected_count=expected_count,
            terminal_sample_round=terminal_round,
        )
        return candidate, (
            pvst_learning_progress_target_ms(self.forward_delay_seconds)
            if candidate
            else None
        )


def read_voice_forwarding_sample(
    show: IosCommandResult,
    *,
    device_name: str,
    voice_vlan: int,
    interfaces: Mapping[str, str],
    sample_round: int,
) -> VoiceForwardingSample:
    """Read each expectation's port state, or nothing without authority."""
    authoritative = spanning_tree_sample_is_authoritative(show, device_name)
    instance = (
        spanning_tree_vlan_instance(show.output, voice_vlan) if authoritative else None
    )
    states: dict[str, str] = {}
    if instance is not None:
        for identifier, interface in interfaces.items():
            rows = spanning_tree_interface_rows(instance, interface)
            if rows:
                states[identifier] = str(rows[0].state).upper()
    return VoiceForwardingSample(
        show=show,
        states=states,
        authoritative=authoritative,
        vlan_present=instance is not None,
        sample_round=sample_round,
        forward_delay_seconds=(
            instance.forward_delay_seconds if instance is not None else None
        ),
    )


@dataclass(frozen=True)
class VoiceForwardingVerdict:
    """What the terminal sample establishes, and the first thing it lacks."""

    verified_interfaces: list[str]
    missing_interfaces: list[str]
    non_forwarding_interfaces: dict[str, str]
    failure_dimension: str


def assess_voice_forwarding(
    sample: VoiceForwardingSample,
    *,
    device_name: str,
    interfaces: Mapping[str, str],
    expected_count: int,
) -> VoiceForwardingVerdict:
    """Classify one terminal sample, most fundamental failure first."""
    show, states = sample.show, sample.states
    verified = sorted(
        interfaces[identifier]
        for identifier, state in states.items()
        if _is_forwarding(state)
    )
    missing = sorted(
        interface
        for identifier, interface in interfaces.items()
        if identifier not in states
    )
    non_forwarding = {
        interfaces[identifier]: state
        for identifier, state in sorted(states.items())
        if not _is_forwarding(state)
    }
    if not isinstance(show, IosCommandResult) or not show.executed:
        dimension = "EXECUTION"
    elif not show.fresh_output_observed:
        dimension = "FRESHNESS"
    elif not show.output_complete:
        dimension = "COMPLETENESS"
    elif (
        show.observed_device_name != device_name
        or show.device_identity_provenance
        != DeviceIdentityProvenance.CONFIRMED_UNIQUE.value
    ):
        dimension = "IDENTITY"
    elif not sample.vlan_present:
        dimension = "VLAN_INSTANCE"
    elif missing:
        dimension = "MISSING_INTERFACE"
    elif non_forwarding:
        dimension = "NON_FORWARDING"
    elif len(verified) == expected_count:
        dimension = "NONE"
    else:
        dimension = "TIMEOUT"
    return VoiceForwardingVerdict(verified, missing, non_forwarding, dimension)


def _voice_result(
    expectation: VerificationExpectation,
    sample: VoiceForwardingSample,
    failure_dimension: str,
    report: ConvergenceReport,
) -> RuntimeVerification:
    """Verify one port from the terminal sample alone."""
    state = str(sample.states.get(expectation.id) or "")
    forwarding = sample.authoritative and _is_forwarding(state)
    return RuntimeVerification(
        expectation_id=expectation.id,
        status=(
            ActionExecutionStatus.VERIFIED
            if forwarding
            else ActionExecutionStatus.UNOBSERVABLE
        ),
        evidence_method="fresh_show_spanning_tree_voice_access",
        fresh_evidence=sample.authoritative,
        fields={
            "voice_forwarding": (
                FieldVerificationStatus.VERIFIED
                if forwarding
                else FieldVerificationStatus.UNOBSERVABLE
            ),
        },
        message=(
            ""
            if forwarding
            else (
                "Voice access forwarding did not converge within the "
                f"bounded window; last state={state or 'unobservable'}; "
                f"terminal failure dimension={failure_dimension}."
            )
        ),
        convergence=report,
    )


def _unobserved(
    expectation: VerificationExpectation, message: str
) -> RuntimeVerification:
    return RuntimeVerification(
        expectation_id=expectation.id,
        status=ActionExecutionStatus.UNOBSERVABLE,
        fields={"voice_forwarding": FieldVerificationStatus.UNOBSERVABLE},
        message=message,
    )


class VoiceAccessForwardingWait:
    """Wait once per switch/VLAN group until every signalled port forwards."""

    def __init__(
        self,
        ios: RegisteredIosReader,
        *,
        wait: ForwardingWait,
        learning_extension: BoundedPvstLearningExtension,
    ) -> None:
        """Bind the registered reader, the bounded wait and the one extension."""
        self._ios = ios
        self._wait = wait
        self._learning_extension = learning_extension

    def verify(
        self, expectations: Sequence[VerificationExpectation]
    ) -> list[RuntimeVerification]:
        """Verify every expectation in order, one wait per group."""
        grouped: dict[tuple[str, int], list[VerificationExpectation]] = defaultdict(
            list
        )
        observed: dict[str, RuntimeVerification] = {}
        for expectation in expectations:
            voice_vlan = expectation.expected.get("voice_vlan_id")
            if not isinstance(voice_vlan, int) or isinstance(voice_vlan, bool):
                observed[expectation.id] = _unobserved(
                    expectation, "Voice access forwarding requires a typed voice VLAN."
                )
                continue
            grouped[(expectation.device_name, voice_vlan)].append(expectation)
        for (device_name, voice_vlan), group in grouped.items():
            observed.update(self._verify_group(device_name, voice_vlan, group))
        return [
            observed.get(expectation.id)
            or _unobserved(expectation, "Voice access forwarding was not observed.")
            for expectation in expectations
        ]

    def _verify_group(
        self,
        device_name: str,
        voice_vlan: int,
        expectations: Sequence[VerificationExpectation],
    ) -> dict[str, RuntimeVerification]:
        interfaces = {
            expectation.id: str(expectation.expected.get("interface") or "")
            for expectation in expectations
        }
        expected_count = len(expectations)
        latest = VoiceForwardingSample()
        sample_round = 0

        def inspect() -> dict[str, object]:
            nonlocal latest, sample_round
            sample_round += 1
            show = self._ios.execute(device_name, OperationalQueryId.SHOW_SPANNING_TREE)
            latest = read_voice_forwarding_sample(
                show,
                device_name=device_name,
                voice_vlan=voice_vlan,
                interfaces=interfaces,
                sample_round=sample_round,
            )
            forwarding = latest.forwarding(expected_count)
            _, target_ms = latest.learning_target_ms(
                device_name=device_name,
                expected_count=expected_count,
                terminal_round=sample_round,
            )
            return {
                "found": show.executed,
                "configuration_channel": forwarding,
                "failure_reason": show.failure_reason,
                "continuation_authorized": forwarding or target_ms is not None,
            }

        initial = self._wait(inspect)
        candidate, target_ms = (
            (False, None)
            if initial.configuration_channel
            else latest.learning_target_ms(
                device_name=device_name,
                expected_count=expected_count,
                terminal_round=initial.attempts,
            )
        )
        extension = (
            self._learning_extension.grant(
                inspect, required_simulation_progress_ms=target_ms
            )
            if target_ms is not None
            else None
        )
        converged = (
            initial.configuration_channel
            if extension is None
            else extension.configuration_channel
        )
        attempts = initial.attempts + (extension.attempts if extension else 0)
        elapsed_ms = initial.elapsed_ms + (extension.elapsed_ms if extension else 0)
        verdict = assess_voice_forwarding(
            latest,
            device_name=device_name,
            interfaces=interfaces,
            expected_count=expected_count,
        )
        report = ConvergenceReport(
            attempts=attempts,
            elapsed_ms=elapsed_ms,
            final_status=(
                ActionExecutionStatus.VERIFIED
                if converged
                else ActionExecutionStatus.UNOBSERVABLE
            ),
            last_observable_state=", ".join(
                f"{key}:{value}" for key, value in sorted(latest.states.items())
            )
            or "unobservable",
            details={
                "kind": "voice_access_forwarding_group",
                "switch": device_name,
                "voice_vlan_id": voice_vlan,
                "expected_interfaces": sorted(interfaces.values()),
                "verified_fwd_interfaces": verdict.verified_interfaces,
                "missing_interfaces": verdict.missing_interfaces,
                "non_fwd_interfaces": verdict.non_forwarding_interfaces,
                "initial_sample_count": initial.attempts,
                "terminal_sample_round": latest.sample_round,
                "observed_forward_delay_seconds": latest.forward_delay_seconds,
                "learning_extension_candidate": candidate,
                **self._learning_extension.evidence(
                    extension, requested_progress_ms=target_ms
                ),
                "sample_count": attempts,
                "elapsed_ms": elapsed_ms,
                "terminal_authority": (
                    "AUTHORITATIVE" if latest.authoritative else "UNOBSERVABLE"
                ),
                "terminal_failure_dimension": verdict.failure_dimension,
            },
        )
        return {
            expectation.id: _voice_result(
                expectation, latest, verdict.failure_dimension, report
            )
            for expectation in expectations
        }
