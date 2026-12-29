"""The production session composition of the enterprise-services product.

This is the wiring that used to be nested inside the MCP tool: one admitted
channel, the E5 and E6 runtimes bound to it, one endpoint reader, one
target-directed inventory snapshot, one secret resolver and one run-record
store. Two routes now use it. The MCP tool composes it with its channel picker,
consulted lazily after A1/A4 exactly as before. The cold-HTTP acceptance
envelope composes it with a selection it bound before any runtime existed.

Sharing the composition does not widen either route. The optional controls are
not reachable from the public tool, which passes none of them, and each of them
can only bound or refuse what the product does: a clock and sleeper for the
runtimes, an allowance that ends nested waits, a scope around the one owned
release dispatch, and an admission check over the compiled effect closure.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from time import sleep
from typing import Any

from ..application.ports.service_run_record import ServiceRunRecordPort
from ..application.use_cases.apply_enterprise_services import (
    ServiceInvocationBinding,
    ServiceStageRuntimes,
    TransportSelection,
)
from ..application.use_cases.dhcp_recovery_census import compose_dhcp_cohort_reads
from ..domain.enterprise.models.configuration_runtime import RuntimeConfigurationTarget
from ..domain.enterprise.models.deployment import EnvironmentFingerprint
from ..domain.enterprise.models.service_entry import ServiceEffectClosure
from ..domain.enterprise.models.service_run_record import SourceTreeIdentity
from ..infrastructure.catalog.dhcp_cohort_grants import server_pt_dhcp_cohort_grants
from ..infrastructure.execution.dhcp_lease_reader import reader_context
from ..infrastructure.execution.endpoint_address_observer import (
    PacketTracerEndpointAddressObserver,
)
from ..infrastructure.execution.enterprise_configuration_runtime import (
    PacketTracerEnterpriseConfigurationRuntime,
)
from ..infrastructure.execution.enterprise_service_runtime import (
    PacketTracerEnterpriseServiceRuntime,
)
from ..infrastructure.execution.secret_resolver import EnvironmentSecretResolver
from ..infrastructure.execution.service_qualification_probes import (
    PacketTracerDhcpCensusProbes,
)
from ..infrastructure.execution.transport_outcome import BridgeDispatchOutcome


@dataclass(frozen=True)
class SessionControls:
    """Optional bounds a governing caller adds; every default is inert."""

    clock: Callable[[], float] | None = None
    sleeper: Callable[[float], None] | None = None
    wait_allowance: Callable[[], float] | None = None
    owned_release: Callable[[str], AbstractContextManager[None]] | None = None
    effect_admission: Callable[[ServiceEffectClosure], str] | None = None


def require_queue_receipt(accepted: bool) -> bool:
    """Stop E5 when a missing queue receipt cannot prove non-execution."""
    if accepted is not True:
        raise RuntimeError("No authoritative configuration queue receipt.")
    return True


def compose_service_session(
    *,
    send_and_wait: Callable[[str, float, str | None], str | None],
    dispatch_and_wait: Callable[[str, float, str | None], BridgeDispatchOutcome],
    send_payload: Callable[[str, str | None], bool],
    query_inventory: Callable[[Sequence[str], str | None], list[dict] | dict],
    observe_environment: Callable[[str], EnvironmentFingerprint],
    select_transport: Callable[[], TransportSelection],
    record_store_factory: Callable[[], ServiceRunRecordPort],
    observe_source_tree: Callable[[], SourceTreeIdentity],
    controls: SessionControls | None = None,
) -> Callable[[], ServiceInvocationBinding]:
    """Return the lazy session factory the product use case calls at A5.

    Nothing here runs until the use case asks for the session: selection,
    environment observation, runtime construction and store initialization
    all stay behind A1 parsing and A4 process isolation.
    """
    bounds = controls or SessionControls()

    def bind_session() -> ServiceInvocationBinding:
        """Select and bind every collaborator after A1/A4 admission."""
        transport = select_transport()
        channel = transport.channel

        def bound_send_and_wait(script: str, timeout: float) -> str | None:
            """Read on the one admitted channel, without fallback."""
            return send_and_wait(script, timeout, channel)

        def bound_dispatch_and_wait(
            script: str, timeout: float
        ) -> BridgeDispatchOutcome:
            """Preserve typed dispatch facts on the admitted channel."""
            return dispatch_and_wait(script, timeout, channel)

        def bound_send_payload(script: str) -> bool:
            """Legacy E5 dispatch on the admitted channel, without fallback."""
            # HTTP collapses a lost POST reply and a refusal to the same
            # boolean. The file bridge reports the atomic enqueue directly.
            accepted = send_payload(script, channel)
            return require_queue_receipt(accepted) if channel == "http" else accepted

        selected_names: tuple[str, ...] | None = None
        raw_inventory: list[dict] | dict | None = None

        def cached_inventory() -> list[dict] | dict:
            """Return the one target-directed inventory snapshot for this run."""
            nonlocal raw_inventory
            if selected_names is None:
                raise RuntimeError("Runtime inventory targets were not selected.")
            if raw_inventory is None:
                raw_inventory = query_inventory(selected_names, channel)
            return raw_inventory

        timing: dict[str, Any] = {}
        if bounds.clock is not None:
            timing["clock"] = bounds.clock
        if bounds.sleeper is not None:
            timing["sleeper"] = bounds.sleeper
        configuration_bounds = dict(timing)
        if bounds.wait_allowance is not None:
            configuration_bounds["wait_allowance"] = bounds.wait_allowance
        service_bounds = dict(timing)
        if bounds.wait_allowance is not None:
            service_bounds["wait_allowance"] = bounds.wait_allowance
        if bounds.owned_release is not None:
            service_bounds["owned_release"] = bounds.owned_release

        environment = (
            observe_environment(channel)
            if transport.ready
            else EnvironmentFingerprint()
        )
        source = observe_source_tree()
        context = reader_context(
            {
                "backend": environment.backend,
                "source_sha": source.sha,
                "source_tree": source.tree,
                "clean": source.dirty is False,
                "build": environment.backend_version,
                "channel": channel,
            }
        )
        grants = server_pt_dhcp_cohort_grants()
        census_reader = None
        if grants and context is not None:

            def census_dispatch(script: str, timeout: float) -> BridgeDispatchOutcome:
                if bounds.wait_allowance is not None:
                    timeout = min(timeout, bounds.wait_allowance())
                if timeout <= 0:
                    raise TimeoutError("DHCP census observation budget exhausted.")
                return bound_dispatch_and_wait(script, timeout)

            census_reader = compose_dhcp_cohort_reads(
                PacketTracerDhcpCensusProbes(
                    dispatch_and_wait=census_dispatch, lease_reader_context=context
                ),
                bounds.sleeper or sleep,
                bounds.wait_allowance,
            )
        endpoint_reader = PacketTracerEndpointAddressObserver(bound_send_and_wait)
        # One resolver per invocation: admission and the runtime resolve
        # through the same instance, and nothing outlives the call.
        secret_resolver = EnvironmentSecretResolver()
        configuration_runtime = PacketTracerEnterpriseConfigurationRuntime(
            cached_inventory,
            bound_send_payload,
            bound_send_and_wait,
            endpoint_address_observer=endpoint_reader,
            **configuration_bounds,
        )
        service_runtime = PacketTracerEnterpriseServiceRuntime(
            cached_inventory,
            bound_send_and_wait,
            dispatch_and_wait=bound_dispatch_and_wait,
            secret_resolver=secret_resolver,
            lease_reader_context=context,
            **service_bounds,
        )

        def inventory_reader(
            names: Sequence[str],
        ) -> list[RuntimeConfigurationTarget]:
            """Select exact manifest names once, then normalize the snapshot."""
            nonlocal selected_names
            normalized = tuple(dict.fromkeys(str(item) for item in names))
            if selected_names is not None and normalized != selected_names:
                raise RuntimeError("Runtime inventory scope changed within one run.")
            selected_names = normalized
            return configuration_runtime.inventory()

        return ServiceInvocationBinding(
            runtimes=ServiceStageRuntimes(
                configuration=configuration_runtime,
                services=service_runtime,
            ),
            record_store=record_store_factory(),
            environment_fingerprint=environment,
            transport_selection=transport,
            source_tree=source,
            endpoint_observer=endpoint_reader,
            inventory_reader=inventory_reader,
            secret_resolver=secret_resolver,
            effect_admission=bounds.effect_admission,
            dhcp_cohort_grants=grants,
            dhcp_cohort_reader=census_reader,
        )

    return bind_session


def observe_source_tree(governed_root: Path) -> SourceTreeIdentity:
    """Observe the executing checkout identity without trusting caller input."""
    try:
        identities = subprocess.run(
            ["git", "rev-parse", "HEAD", "HEAD^{tree}"],
            cwd=governed_root,
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.splitlines()
        if len(identities) != 2 or not all(item.strip() for item in identities):
            return SourceTreeIdentity()
        sha, tree = (item.strip() for item in identities)
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=normal"],
            cwd=governed_root,
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return SourceTreeIdentity()
    return SourceTreeIdentity(sha=sha, tree=tree, dirty=bool(status.strip()))
