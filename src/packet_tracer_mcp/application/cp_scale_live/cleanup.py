"""CP-SCALE cleanup by attempted ownership, followed by two fresh reads."""

from __future__ import annotations

from ...domain.enterprise.models.physical_deployment import (
    PhysicalDeploymentItemStatus,
    PhysicalDeploymentResult,
    PhysicalMutationResult,
    PhysicalObjectKind,
    PhysicalWorkspaceObservation,
)
from ...domain.models.plans import TopologyPlan
from ..use_cases.deploy_enterprise_topology import PhysicalTopologyRuntime
from ..use_cases.qualify_cp_scale_live import canonical_cleanup_restoration_error
from .run_contracts import CPScaleCleanupResult


def attempted_device_ids(deployment: PhysicalDeploymentResult) -> frozenset[str]:
    """Include attempted device effects even when deployment did not complete."""
    return frozenset(
        item.target_id
        for item in deployment.item_results
        if item.target_kind is PhysicalObjectKind.DEVICE
        and item.status is not PhysicalDeploymentItemStatus.NOT_ATTEMPTED
    )


class CPScaleCleanup:
    """Remove only attempted devices and independently check restoration."""

    def restore(
        self,
        physical: PhysicalTopologyRuntime,
        topology: TopologyPlan | None,
        owned: frozenset[str],
        baseline: PhysicalWorkspaceObservation,
    ) -> CPScaleCleanupResult:
        """Check the baseline even when composition failed before deployment."""
        if topology is None and owned:
            return CPScaleCleanupResult(
                False, error="Cannot identify attempted devices without a topology."
            )
        mutations: list[PhysicalMutationResult] = []
        first: PhysicalWorkspaceObservation | None = None
        second: PhysicalWorkspaceObservation | None = None
        try:
            for device in reversed(topology.devices if topology is not None else ()):
                if device.id in owned:
                    mutations.append(physical.remove_device(device))
            first = physical.observe_workspace()
            second = physical.observe_workspace()
            restoration_error = canonical_cleanup_restoration_error(
                baseline,
                first,
                second,
            )
        except Exception as exc:
            return CPScaleCleanupResult(
                False,
                mutations=tuple(mutations),
                first=first,
                second=second,
                error=f"{type(exc).__name__}: {exc}",
            )
        return CPScaleCleanupResult(
            not restoration_error,
            restoration_error,
            tuple(mutations),
            first,
            second,
        )
