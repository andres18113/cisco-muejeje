"""Bind enterprise operations to the Packet Tracer catalog and report storage.

Each operation chooses when it may read evidence and whether an explicitly
supplied catalog takes precedence over the default.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Concatenate, ParamSpec, TypeVar

from ..application.ports.cp_scale_artifacts import CPScaleArtifactWriter
from ..application.ports.enterprise_catalog import (
    CapabilitySnapshotReader,
    EnterpriseCatalogFactory,
)
from ..application.use_cases.apply_enterprise_services import (
    apply_enterprise_services as _apply_services,
)
from ..application.use_cases.compose_enterprise_reference import (
    compose_enterprise_reference as _compose,
)
from ..application.use_cases.execute_enterprise_reference import (
    execute_enterprise_reference as _execute,
)
from ..application.use_cases.plan_enterprise_hardware import (
    plan_enterprise_hardware as _plan_hardware,
)
from ..application.use_cases.prepare_http_acceptance import (
    prepare_http_acceptance as _prepare_http,
)
from ..application.use_cases.prepare_server_pt_commissioning import (
    prepare_server_pt_commissioning as _prepare_commissioning,
)
from ..application.use_cases.qualify_cp_scale_live import (
    qualify_cp_scale_progressive as _qualify_progressive,
)
from ..application.use_cases.qualify_cp_scale_live import (
    write_cp_scale_live_artifacts as _write_live,
)
from ..application.use_cases.qualify_cp_scale_offline import (
    write_cp_scale_offline_artifacts as _write_offline,
)
from ..application.use_cases.seal_server_pt_acceptance import (
    seal_server_pt_acceptance as _seal_acceptance,
)
from ..application.use_cases.setup_server_pt_commissioning import (
    run_server_pt_setup as _setup,
)
from ..infrastructure.catalog.enterprise_capabilities import (
    EnterpriseCapabilityAdapter,
    packet_tracer_enterprise_capability_adapter,
)
from ..infrastructure.persistence.cp_scale_artifacts import (
    write_cp_scale_artifacts as _store_artifacts,
)

_Inputs = ParamSpec("_Inputs")
_Result = TypeVar("_Result")


def capability_catalog_for(
    packet_tracer_version: str | None = None,
    *,
    capability_store: CapabilitySnapshotReader | None = None,
) -> EnterpriseCapabilityAdapter:
    """Use exact-build providers only when the caller supplied a version."""
    if packet_tracer_version is None:
        return EnterpriseCapabilityAdapter()
    return packet_tracer_enterprise_capability_adapter(
        packet_tracer_version,
        store=capability_store,
    )


def _with_catalog(
    operation: Callable[Concatenate[EnterpriseCatalogFactory, _Inputs], _Result],
) -> Callable[_Inputs, _Result]:
    return partial(operation, capability_catalog_for)


def _with_artifact_writer(
    operation: Callable[Concatenate[CPScaleArtifactWriter, _Inputs], _Result],
) -> Callable[_Inputs, _Result]:
    return partial(operation, _store_artifacts)


plan_enterprise_hardware = _with_catalog(_plan_hardware)
compose_enterprise_reference = _with_catalog(_compose)
execute_enterprise_reference = _with_catalog(_execute)
apply_enterprise_services = _with_catalog(_apply_services)
prepare_server_pt_commissioning = _with_catalog(_prepare_commissioning)
run_server_pt_setup = _with_catalog(_setup)
prepare_http_acceptance = _with_catalog(_prepare_http)
seal_server_pt_acceptance = _with_catalog(_seal_acceptance)
qualify_cp_scale_progressive = partial(
    _qualify_progressive,
    capability_catalog_for,
    execution_use_case=execute_enterprise_reference,
)
write_cp_scale_live_artifacts = _with_artifact_writer(_write_live)
write_cp_scale_offline_artifacts = _with_artifact_writer(_write_offline)
