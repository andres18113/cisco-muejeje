"""Caso de uso E6 para compilar un ServicePlan backend-neutral."""

from __future__ import annotations

from collections.abc import Mapping

from ...domain.enterprise.models.configuration import ConfigurationPlan
from ...domain.enterprise.models.enterprise_plan import EnterprisePlan
from ...domain.enterprise.models.service_plan import (
    ServiceCapabilityRecord,
    ServiceCompileResult,
)
from ...domain.enterprise.services.service_compiler import ServiceCompiler
from ...domain.models.plans import TopologyPlan


def compile_enterprise_services(
    enterprise: EnterprisePlan,
    topology: TopologyPlan,
    configuration: ConfigurationPlan,
    *,
    capabilities: Mapping[str, ServiceCapabilityRecord] | None = None,
) -> ServiceCompileResult:
    """Compile one backend-neutral ServicePlan from E4 and E5."""
    return ServiceCompiler().compile(
        enterprise,
        topology,
        configuration,
        capabilities=capabilities,
    )
