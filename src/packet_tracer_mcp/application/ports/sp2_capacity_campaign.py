"""What an SP-2 capacity campaign requires of its sealed predecessors.

These are fixed campaign facts, not policy or I/O. Admission in the application
and the archive readers in the infrastructure are both held to them.
"""

from __future__ import annotations

from ...domain.enterprise.models.server_pt_campaign import (
    CampaignAllowance,
    ExecutionPurpose,
    ServerPtCampaign,
)
from ...domain.enterprise.services.sp2_capacity_parent_evidence import (
    ParentRequirement,
)

SP2_CAMPAIGN = ServerPtCampaign(
    campaign_id="SERVER-PT-SP2-GENERALIZED-DHCP-RELAY-01",
    charter_sha256="edeb6e45ef047a308b4d9cc6688f86ceb4cd3af44ccfd77297366c94e4889477",
    purpose=ExecutionPurpose.EXPERIMENTAL,
    deployment_prefix="server-pt-sp2-",
    authorization_prefix="SERVER-PT-SP2-",
    complete_attempt_limit=None,
    acceptance_cost_pin=None,
    forced_retirement_authorized=True,
)
SP2_ALLOWANCE = CampaignAllowance(
    total_operations=20_000,
    total_seconds=21_600,
    protected_operations=1_000,
    protected_seconds=600,
)

SUCCESSOR_CAMPAIGN_ID = "SERVER-PT-SP2-CAPACITY-SUCCESSOR-01"
RECOVERY_CAMPAIGN_ID = "SERVER-PT-SP2-CAPACITY-RECOVERY-01"
CONTINUITY_CAMPAIGN_ID = "SERVER-PT-SP2-CAPACITY-RECOVERY-02"
ENABLE_CAMPAIGN_ID = "SERVER-PT-SP2-CAPACITY-RECOVERY-03"
CONSOLE_CAMPAIGN_ID = "SERVER-PT-SP2-CAPACITY-RECOVERY-04"
ENTRY_CAMPAIGN_ID = "SERVER-PT-SP2-CAPACITY-RECOVERY-05"
CAPACITY_CAMPAIGN_IDS = frozenset(
    {
        SUCCESSOR_CAMPAIGN_ID,
        RECOVERY_CAMPAIGN_ID,
        CONTINUITY_CAMPAIGN_ID,
        ENABLE_CAMPAIGN_ID,
        CONSOLE_CAMPAIGN_ID,
        ENTRY_CAMPAIGN_ID,
    }
)
PARENT_EPISODE = 12
BUILD = "9.0.1.0858"
#: The settled mixed attempt every capacity campaign builds on.
PARENT_REQUIREMENT = ParentRequirement(
    campaign=SP2_CAMPAIGN,
    allowance=SP2_ALLOWANCE,
    episode=PARENT_EPISODE,
    build=BUILD,
)
# Seal of the successful private mixed run retained in the operator's archive.
PARENT_MANIFEST_SHA256: str | None = (
    "f96d7ac0d0a98de79d0f732d4109414a135204d8cf8269f9f66a594c837a80cc"
)
# E13 stopped before DHCP. Its settled failure and operator exit precede recovery.
STOPPED_PARENT_MANIFEST_SHA256 = (
    "a92ad4be999248fd4d6cf26247663c45c35145c43bfeff527b0df1a49737567e"
)
# E14 stopped before DHCP on an unfinished continuity round, then restored,
# retired and closed normally. It precedes the second recovery.
E14_STOPPED_MANIFEST_SHA256 = (
    "6d387eca0d719ed0cc6d9bf4c34b35177162cf58c1397428b070787867e1c0a1"
)
# E15 stopped before DHCP on a relay readback its router never received, then
# restored, retired and closed normally. It precedes the third recovery.
E15_STOPPED_MANIFEST_SHA256 = (
    "baa5ccec592e178900fc34bf471ffe4403a0fa0899a1df78d8af679192d01473"
)
# E16 stopped on the same readback before its console opened, then restored,
# retired and closed normally. It precedes the fourth recovery.
E16_STOPPED_MANIFEST_SHA256 = (
    "b804302be8f509370385c2ce39d06b002ad80508fbefd90373a18b5862d132e8"
)
# E17 stopped on the same readback after a dropped `show`, then restored,
# retired and closed normally. It precedes the fifth recovery.
E17_STOPPED_MANIFEST_SHA256 = (
    "1d72b45992ff0524a8ee952bc37a9934b2a3998296fbff922898b524af73611a"
)


def stopped_parent_pin(campaign_id: str) -> str | None:
    """Return the sealed stopped attempt one capacity campaign follows, if any."""
    return {
        RECOVERY_CAMPAIGN_ID: STOPPED_PARENT_MANIFEST_SHA256,
        CONTINUITY_CAMPAIGN_ID: E14_STOPPED_MANIFEST_SHA256,
        ENABLE_CAMPAIGN_ID: E15_STOPPED_MANIFEST_SHA256,
        CONSOLE_CAMPAIGN_ID: E16_STOPPED_MANIFEST_SHA256,
        ENTRY_CAMPAIGN_ID: E17_STOPPED_MANIFEST_SHA256,
    }.get(campaign_id)
