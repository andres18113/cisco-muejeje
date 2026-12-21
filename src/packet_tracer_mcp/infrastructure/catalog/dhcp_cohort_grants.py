"""Reviewed Server-PT cohort grants carried by the ordinary service session."""

from ...domain.enterprise.services.dhcp_cohort_grant import ServerPtDhcpCohortGrant


def server_pt_dhcp_cohort_grants() -> tuple[ServerPtDhcpCohortGrant, ...]:
    """Return the sealed and independently reviewed grants approved for use."""
    return ()
