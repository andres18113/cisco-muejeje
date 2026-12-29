"""MCP registration for the enterprise-services product entry point.

Translation only. The tool turns four strings into one application call and
one application result into JSON, and it decides nothing: no orchestration, no
transport policy of its own, no domain rule. Everything a caller could get
wrong - an unparseable intent, a deployment that does not exist, a build that
disagrees with the manifest, a process that is not the live one - is refused by
the use case, through the same code path the offline tests drive.

The production wiring itself is `adapters.service_session`, which this tool
shares with the cold-HTTP acceptance envelope. What this route adds is its own
channel policy: the picker is consulted ONCE, lazily after A1/A4, and both
runtimes are bound to that answer, so E5 and E6 cannot end up talking over
different transports within one invocation. The tool passes no optional
session control.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ...application.ports.service_run_record import (
    DeploymentManifestPort,
    ServiceRunRecordPort,
)
from ...application.use_cases.apply_enterprise_services import (
    ServiceInvocationBinding,
    TransportSelection,
)
from ...domain.enterprise.models.deployment import EnvironmentFingerprint
from ...domain.enterprise.models.service_entry import ServiceStageResult
from ...infrastructure.execution.import_isolation_preflight import (
    ImportIsolationPreflight,
)
from ...infrastructure.execution.transport_outcome import BridgeDispatchOutcome
from ...infrastructure.persistence.deployment_manifest_store import (
    DeploymentManifestStore,
)
from ...infrastructure.persistence.service_run_record_store import (
    ServiceRunRecordStore,
)
from ..enterprise import apply_enterprise_services
from ..service_session import compose_service_session, observe_source_tree

#: The checkout this package was loaded from. The preflight compares the live
#: interpreter and the loaded package against it, so it is read from the
#: package location rather than from a working directory a caller controls.
GOVERNED_ROOT = Path(__file__).resolve().parents[3].parent


def picked_transport_selection(pick_channel: Callable[[], str]) -> TransportSelection:
    """Consult the ordinary picker once and state what it chose."""
    channel = pick_channel()
    ready = channel in {"http", "file"}
    return TransportSelection(
        channel=channel,
        fixed_at=datetime.now(UTC),
        ready=ready,
        detail="" if ready else "Packet Tracer is not connected on any channel.",
    )


def register_service_tools(
    mcp: Any,
    *,
    send_and_wait: Callable[[str, float, str | None], str | None],
    dispatch_and_wait: Callable[[str, float, str | None], BridgeDispatchOutcome],
    send_payload: Callable[[str, str | None], bool],
    query_inventory: Callable[[Sequence[str], str | None], list[dict] | dict],
    pick_channel: Callable[[], str],
    observe_environment: Callable[[str], EnvironmentFingerprint],
    governed_root: Path = GOVERNED_ROOT,
    manifest_store_factory: Callable[[], DeploymentManifestPort] | None = None,
    record_store_factory: Callable[[], ServiceRunRecordPort] | None = None,
    session_factory_override: Callable[[], ServiceInvocationBinding] | None = None,
    on_result: Callable[[ServiceStageResult], None] | None = None,
) -> None:
    """Register `pt_apply_enterprise_services` on the enterprise surface.

    The registry passes its own closure-scoped transport helpers, so the tool
    shares the one bridge session the rest of the surface already uses instead
    of opening a second one.
    """

    @mcp.tool()
    def pt_apply_enterprise_services(
        intent_json: str,
        deployment_id: str,
        packet_tracer_version: str,
        run_label: str = "",
    ) -> str:
        """
        Apply governed Server-PT services to an existing deployment.

        The tool binds a DeploymentManifest produced by pt_live_deploy; it
        deploys no topology and deletes no operator resource. The bounded path
        is static Server-PT hosts and wired static PC-PT clients in one segment,
        or across router-on-a-stick gateways and static routes the compiled
        plan admits and fresh router readings confirm. DNS/HTTP use the
        documentary baseline; routed DNS/HTTP was measured by SP-1. Native
        Server-PT DHCP is admitted only for the exact policies measured on
        build 9.0.1.0858: one segment with one or two clients, and two routed
        cohorts of 11 and 54 clients with two relayed named pools. Any other
        DHCP policy remains UNKNOWN.

        For mail setup on that build, use authenticated HTTP and set both
        required SMTP and POP3 services on one server to state_only. Supply
        one opaque secret_ref per account and one account per PC. Omit
        email_pairs. Readback checks settings only. Authentication, sending,
        delivery and retrieval remain unqualified.

        These opt-in checks require file transport on build 9.0.1.0858.
        For fixed PCs, set nslookup=true on DNS to require an exact terminal
        answer without a ping fallback. Set verify_by_name=true on web services
        for a fresh page by IP and then by name. The same client must have a
        matching DNS record, resolver and verified path. HTTPS checks report
        client mode and page identity only. They do not validate certificates.

        Parameters:
        - intent_json: EnterpriseIntent JSON with the requested services; DNS
          requires an explicit address and DHCP requires canonical identities.
        - deployment_id: the already verified physical deployment identity.
        - packet_tracer_version: the exact build, equal to the manifest and the
          freshly observed environment fingerprint.
        - run_label: display metadata; it chooses no path and overwrites no run.

        Returns JSON with per-service and per-client checks, the actual E5
        effect scope, effect/residue uncertainty, owned-resource releases,
        capability provenance and the durable run-record path. Offline results
        never promote a Packet Tracer capability.
        """
        manifest_factory = manifest_store_factory or DeploymentManifestStore
        record_factory = record_store_factory or ServiceRunRecordStore
        session_factory = session_factory_override or compose_service_session(
            send_and_wait=send_and_wait,
            dispatch_and_wait=dispatch_and_wait,
            send_payload=send_payload,
            query_inventory=query_inventory,
            observe_environment=observe_environment,
            select_transport=lambda: picked_transport_selection(pick_channel),
            record_store_factory=record_factory,
            observe_source_tree=lambda: observe_source_tree(governed_root),
        )
        result = apply_enterprise_services(
            intent_json,
            deployment_id=deployment_id,
            packet_tracer_version=packet_tracer_version.strip(),
            manifest_store_factory=manifest_factory,
            import_preflight=ImportIsolationPreflight(governed_root),
            record_store_factory=record_factory,
            session_factory=session_factory,
            run_label=run_label,
        )
        if on_result is not None:
            on_result(result)
        return json.dumps(result.compact_summary(), indent=2, ensure_ascii=False)
