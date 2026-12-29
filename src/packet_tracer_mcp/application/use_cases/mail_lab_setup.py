"""Gate the first E6 batch on the public mail job's addressing transition."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from ...domain.enterprise.models.configuration_runtime import (
    RuntimeActionMutation,
    RuntimeConfigurationTarget,
)
from ...domain.enterprise.models.service_plan import (
    ServiceAction,
    ServiceVerificationExpectation,
)
from ...domain.enterprise.models.service_runtime import RuntimeServiceVerification
from .apply_services import ServiceRuntime
from .mail_flow import require


class ServiceBoundary:
    """Run an optional DHCP transition exactly once between E5 and the first E6 dispatch."""

    def __init__(self, runtime: ServiceRuntime, transition: Callable[[], None]) -> None:
        """Share the existing service runtime, including its secret resolver."""
        self._inner = runtime
        self._transition = transition
        self._entered = False
        self._ready = False

    def inventory(self) -> list[RuntimeConfigurationTarget]:
        """Retain the bound inventory reader."""
        return self._inner.inventory()

    def verify(
        self, expectation: ServiceVerificationExpectation
    ) -> RuntimeServiceVerification:
        """Use the same runtime for direct account readback."""
        return self._inner.verify(expectation)

    def apply_actions(
        self, actions: Sequence[ServiceAction]
    ) -> list[RuntimeActionMutation]:
        """Never activate DHCP twice or proceed after a failed transition."""
        if not self._entered:
            self._entered = True
            self._transition()
            self._ready = True
        require(self._ready, "address_transition_failed")
        return self._inner.apply_actions(actions)
