"""Application contracts for executing an already compiled enterprise plan."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from ...domain.enterprise.models.configuration import (
    ConfigurationAction,
    VerificationExpectation,
)
from ...domain.enterprise.models.configuration_runtime import (
    RuntimeActionMutation,
    RuntimeConfigurationTarget,
    RuntimeVerification,
)
from ...domain.enterprise.models.control_plane import (
    ControlPlaneAction,
    ControlPlaneVerificationExpectation,
    LinkFailureScenario,
)
from ...domain.enterprise.models.control_plane_runtime import (
    RuntimeControlPlaneVerification,
    RuntimeFailureScenarioResult,
)
from ...domain.enterprise.models.voice_plan import (
    CallExpectation,
    VoiceAction,
    VoicePlan,
    VoiceVerificationExpectation,
)
from ...domain.enterprise.models.voice_runtime import (
    RuntimeCallObservation,
    RuntimePhoneRegistration,
)


class PreDispatchRefusal(RuntimeError):
    """A local gate denied this call before it reached the transport.

    The original exception and its reason still belong to that gate. An E5
    dispatcher attaches its ordered report before propagating the refusal.
    """

    mutations: tuple[RuntimeActionMutation, ...] = ()


class ConfigurationDispatchInterrupted(RuntimeError):
    """A stopped dispatch with the observed prefix and every unsent action."""

    def __init__(self, mutations: Sequence[RuntimeActionMutation]) -> None:
        """Keep the per-action report separate from the transport exception."""
        super().__init__("Configuration dispatch was interrupted.")
        self.mutations = tuple(mutations)


class ConfigurationRuntime(Protocol):
    """The port an E5 configuration runtime must implement."""

    def inventory(self) -> list[RuntimeConfigurationTarget]:
        """Return the devices the runtime can see."""

    def apply_actions(
        self,
        actions: Sequence[ConfigurationAction],
    ) -> list[RuntimeActionMutation]:
        """Report each action, including on interruption or local refusal."""

    def verify(
        self,
        expectations: Sequence[VerificationExpectation],
    ) -> list[RuntimeVerification]:
        """Observe one batch of expectations."""

    def wait_for_voice_access_forwarding(
        self,
        expectations: Sequence[VerificationExpectation],
    ) -> list[RuntimeVerification]:
        """Wait until the Voice access ports forward, or report why not."""


class ControlPlaneRuntime(Protocol):
    """Expose the observations and effects required by the control-plane plan."""

    def inventory(self) -> list[RuntimeConfigurationTarget]:
        """Read the active targets before dispatch."""

    def apply_actions(
        self,
        actions: Sequence[ControlPlaneAction],
    ) -> list[RuntimeActionMutation]:
        """Apply the ordered actions and report the effect of each one."""

    def verify(
        self,
        expectations: Sequence[ControlPlaneVerificationExpectation],
    ) -> list[RuntimeControlPlaneVerification]:
        """Read each requested control-plane condition."""

    def execute_failure_scenario(
        self,
        scenario: LinkFailureScenario,
        failure_expectation: ControlPlaneVerificationExpectation,
        recovery_expectation: ControlPlaneVerificationExpectation,
    ) -> RuntimeFailureScenarioResult:
        """Exercise one planned failure and verify its recovery."""


class VoiceRuntime(Protocol):
    """Expose voice actions and observations for this deployment."""

    def inventory(self) -> list[RuntimeConfigurationTarget]:
        """Read the active device inventory before dispatch."""

    def apply_actions(
        self, actions: Sequence[VoiceAction]
    ) -> list[RuntimeActionMutation]:
        """Apply an ordered batch and return each observed effect."""

    def observe_registration(
        self, expectation: VoiceVerificationExpectation
    ) -> RuntimePhoneRegistration:
        """Read one phone registration against its planned identity."""

    def verify_call(
        self,
        expectation: CallExpectation,
        call_attempt_id: str,
        started_ns: int,
    ) -> RuntimeCallObservation:
        """Observe the specified attempt against the call expectation."""

    def bind_call_plan(self, plan: VoicePlan) -> None:
        """Bind future attempts to the selected plan."""
