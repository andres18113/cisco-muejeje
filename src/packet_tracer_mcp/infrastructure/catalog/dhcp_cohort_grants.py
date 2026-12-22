"""Evidence-backed Server-PT cohort grants for the default service session."""

from ...domain.enterprise.services.dhcp_cohort_grant import ServerPtDhcpCohortGrant
from ...domain.enterprise.services.dhcp_cohort_policy import (
    DhcpCohortScope,
    DhcpPoolScope,
    DhcpRelayScope,
)

_E12_SERVER = "10.80.1.10"
_E12_MIXED = ServerPtDhcpCohortGrant(
    grant_id="sp2/e12/mixed-v2",
    build="9.0.1.0858",
    executed_sha="57129cbb201181756eeb72c728705f2d75233c0c",
    run_id="2026-12-12T17-43-58Z-50150908",
    sealed_evidence_sha256=(
        "f96d7ac0d0a98de79d0f732d4109414a135204d8cf8269f9f66a594c837a80cc"
    ),
    scope=DhcpCohortScope(
        server_model="Server-PT",
        server_interface="FastEthernet0",
        server_address=_E12_SERVER,
        server_netmask="255.255.255.0",
        pools=(
            DhcpPoolScope(
                name="BR1_DATA",
                network="10.80.16.0",
                netmask="255.255.255.240",
                gateway="10.80.16.1",
                dns_server=_E12_SERVER,
                lease_start="10.80.16.2",
                lease_end="10.80.16.4",
                max_users=3,
                excluded_ranges=(("10.80.16.1", "10.80.16.1"),),
                client_ports=(("PC-PT", "FastEthernet0", 3),),
                relay=DhcpRelayScope("2911", "GigabitEthernet0/2", _E12_SERVER),
            ),
            DhcpPoolScope(
                name="BR2_DATA",
                network="10.80.33.64",
                netmask="255.255.255.224",
                gateway="10.80.33.65",
                dns_server=_E12_SERVER,
                lease_start="10.80.33.75",
                lease_end="10.80.33.77",
                max_users=3,
                excluded_ranges=(("10.80.33.65", "10.80.33.65"),),
                client_ports=(("PC-PT", "FastEthernet0", 3),),
                relay=DhcpRelayScope("1941", "GigabitEthernet0/1", _E12_SERVER),
            ),
            DhcpPoolScope(
                name="serverPool",
                network="10.80.1.0",
                netmask="255.255.255.0",
                gateway="10.80.1.1",
                dns_server=_E12_SERVER,
                lease_start="10.80.1.100",
                lease_end="10.80.1.104",
                max_users=5,
                excluded_ranges=(
                    ("10.80.1.1", "10.80.1.1"),
                    (_E12_SERVER, _E12_SERVER),
                ),
                client_ports=(("PC-PT", "FastEthernet0", 5),),
                relay=None,
            ),
        ),
    ),
)

_E18_SERVER = "10.80.1.10"
_E18_CAPACITY = ServerPtDhcpCohortGrant(
    grant_id="sp2/e18/capacity-v2",
    build="9.0.1.0858",
    executed_sha="9e5f233492b01243b89658a3c4b44e04df48f1eb",
    run_id="2026-12-22T15-13-46Z-c64f2ca0",
    sealed_evidence_sha256=(
        "4b4eea88964c5290604d54a6c46b3792cd70e8429d3566fa473487eca34ad697"
    ),
    scope=DhcpCohortScope(
        server_model="Server-PT",
        server_interface="FastEthernet0",
        server_address=_E18_SERVER,
        server_netmask="255.255.255.192",
        pools=(
            DhcpPoolScope(
                name="BR1_DATA",
                network="10.80.16.0",
                netmask="255.255.255.224",
                gateway="10.80.16.1",
                dns_server=_E18_SERVER,
                lease_start="10.80.16.2",
                lease_end="10.80.16.14",
                max_users=13,
                excluded_ranges=(("10.80.16.1", "10.80.16.1"),),
                client_ports=(("PC-PT", "FastEthernet0", 13),),
                relay=DhcpRelayScope("2911", "GigabitEthernet0/2", _E18_SERVER),
            ),
            DhcpPoolScope(
                name="BR2_DATA",
                network="10.80.33.64",
                netmask="255.255.255.224",
                gateway="10.80.33.65",
                dns_server=_E18_SERVER,
                lease_start="10.80.33.75",
                lease_end="10.80.33.79",
                max_users=5,
                excluded_ranges=(("10.80.33.65", "10.80.33.65"),),
                client_ports=(("PC-PT", "FastEthernet0", 5),),
                relay=DhcpRelayScope("1941", "GigabitEthernet0/1", _E18_SERVER),
            ),
            DhcpPoolScope(
                name="serverPool",
                network="10.80.1.0",
                netmask="255.255.255.192",
                gateway="10.80.1.1",
                dns_server=_E18_SERVER,
                lease_start="10.80.1.16",
                lease_end="10.80.1.51",
                max_users=36,
                excluded_ranges=(
                    ("10.80.1.1", "10.80.1.1"),
                    (_E18_SERVER, _E18_SERVER),
                ),
                client_ports=(("PC-PT", "FastEthernet0", 36),),
                relay=None,
            ),
        ),
    ),
)


def server_pt_dhcp_cohort_grants() -> tuple[ServerPtDhcpCohortGrant, ...]:
    """Return the measured policy references approved for this candidate."""
    return (_E12_MIXED, _E18_CAPACITY)
