"""Internal authorization for a reviewed Server-PT DHCP cohort."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..models.capabilities import CapabilityStatus
from ..models.configuration import AddressRange
from ..models.service_plan import (
    CapabilityProvenance,
    ClientOperationCapability,
    NativeDhcpPolicyScope,
    ServiceActionType,
    ServiceCapabilityRecords,
)
from ..models.service_qualification import is_exact_packet_tracer_build, is_full_sha
from .dhcp_cohort_policy import DhcpCohortScope

_NATIVE = "dhcp_native_default_binding"
_RELAY = "dhcp_relay_named_pool_binding"
_ACQUIRE = ServiceActionType.ACQUIRE_DHCP_LEASE.value


@dataclass(frozen=True)
class ServerPtDhcpCohortGrant:
    """One reviewed, sealed reference for a complete cohort on the file channel."""

    grant_id: str
    scope: DhcpCohortScope
    build: str
    executed_sha: str
    run_id: str
    sealed_evidence_sha256: str

    def project_capabilities(
        self, default: ServiceCapabilityRecords
    ) -> ServiceCapabilityRecords:
        """Copy the compiler records needed to test this grant's exact scope."""
        if (
            not re.fullmatch(r"[A-Za-z0-9_./-]{1,128}", self.grant_id)
            or not is_exact_packet_tracer_build(self.build)
            or not is_full_sha(self.executed_sha)
            or not self.run_id.strip()
            or not re.fullmatch(r"[0-9a-f]{64}", self.sealed_evidence_sha256)
        ):
            raise ValueError("DHCP cohort grant has incomplete evidence provenance.")
        local = [pool for pool in self.scope.pools if pool.relay is None]
        if (
            len(self.scope.pools) != 3
            or len(local) != 1
            or local[0].name != "serverPool"
        ):
            raise ValueError(
                "DHCP cohort grant requires one local and two relayed pools."
            )
        [pool] = local
        policy = NativeDhcpPolicyScope(
            network=pool.network,
            netmask=pool.netmask,
            server_address=self.scope.server_address,
            gateway=pool.gateway,
            dns_server=pool.dns_server,
            first_lease=pool.lease_start,
            latest_start=pool.lease_start,
            last_lease=pool.lease_end,
            max_users=pool.max_users,
            max_exclusion_ranges=len(pool.excluded_ranges),
            excluded_ranges=[
                AddressRange(start=start, end=end)
                for start, end in pool.excluded_ranges
            ],
        )
        records = dict(default)
        for model, operation, native_policy in (
            ("Server-PT", _NATIVE, policy),
            ("Server-PT", _RELAY, None),
            ("PC-PT", _ACQUIRE, None),
        ):
            key = f"{model}:{operation}"
            records[key] = ClientOperationCapability(
                key=key,
                model=model,
                operation=operation,
                support=CapabilityStatus.SUPPORTED,
                provenance=CapabilityProvenance.RECORDED_RUN,
                source=f"{self.grant_id}:sealed:{self.sealed_evidence_sha256}",
                packet_tracer_version=self.build,
                build=self.build,
                executed_sha=self.executed_sha,
                run_id=self.run_id,
                transport="file",
                native_policy_scope=native_policy,
            )
        return records
