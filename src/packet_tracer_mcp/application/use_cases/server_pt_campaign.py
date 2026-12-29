"""Server-PT campaign identities and the execution purpose each one carries.

A campaign is selected by its identity and its charter digest together, never
by a flag. Its purpose decides what source authority a LIVE phase needs:

- `delivery` (C31): the clean HEAD must be published as its upstream and an
  exact-SHA CI run must be green for it. Nothing about this changed.
- `experimental` (FASTLOOP): a clean, committed local checkpoint is enough,
  and a CI claim is refused outright. An experimental phase therefore can
  never borrow an ancestor's CI, and an experimental grant never re-derives as
  a delivery one, because re-derivation always uses the caller's campaign.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, StrEnum
from typing import Protocol

from ...domain.enterprise.models.service_qualification import RepositoryIdentity
from ..ports.server_pt_commissioning import C31_CAMPAIGN_ID, C31_CHARTER_SHA256
from . import sp2_registered_acceptance as registered
from . import sp4_acceptance as live
from . import sp4_measurement as sp4
from .sp2_capacity_successor import (
    CONSOLE_CAMPAIGN_ID,
    CONTINUITY_CAMPAIGN_ID,
    ENABLE_CAMPAIGN_ID,
    ENTRY_CAMPAIGN_ID,
    RECOVERY_CAMPAIGN_ID,
    SUCCESSOR_CAMPAIGN_ID,
)


class ExecutionPurpose(StrEnum):
    """Why a campaign contacts Packet Tracer; it bounds what it may claim."""

    __str__ = Enum.__str__

    DELIVERY = "delivery"
    EXPERIMENTAL = "experimental"


class ExactCiEvidenceLike(Protocol):
    """Read-only exact-SHA CI result a delivery phase must be sealed with."""

    @property
    def run_id(self) -> int:
        """Identify the recorded CI run."""

    @property
    def head_sha(self) -> str:
        """Identify the exact source tested by CI."""

    @property
    def url(self) -> str:
        """Locate the recorded run."""


@dataclass(frozen=True)
class ServerPtCampaign:
    """One approved campaign: identity, charter, purpose and fixed limits.

    `complete_attempt_limit` is the charter's cap on setup attempts; `None`
    means the campaign ledger bounds consumption instead. A pinned acceptance
    cost is the exact proposal the charter approved; without one, the
    campaign's ledger must admit whatever the product derives.
    """

    campaign_id: str
    charter_sha256: str
    purpose: ExecutionPurpose
    deployment_prefix: str
    authorization_prefix: str
    complete_attempt_limit: int | None
    acceptance_cost_pin: tuple[int, int] | None
    #: Whether this charter lets retirement terminate an owned process after
    #: a failed graceful close. FASTLOOP's Addendum 02 authorized one; the
    #: DHCP charter says it "does not newly authorize force termination".
    forced_retirement_authorized: bool = True
    #: Whether the charter requires the executed commit to be its upstream even
    #: though the campaign is experimental and needs no hosted CI.
    publication_required: bool = False

    @property
    def experimental(self) -> bool:
        """Whether this campaign's phases run under experimental authority."""
        return self.purpose is ExecutionPurpose.EXPERIMENTAL


C31_CAMPAIGN = ServerPtCampaign(
    campaign_id=C31_CAMPAIGN_ID,
    charter_sha256=C31_CHARTER_SHA256,
    purpose=ExecutionPurpose.DELIVERY,
    deployment_prefix="server-pt-c31-",
    authorization_prefix="SERVER-PT-C31-",
    complete_attempt_limit=2,
    acceptance_cost_pin=(7849, 2792),
)
FASTLOOP_CAMPAIGN = ServerPtCampaign(
    campaign_id="SERVER-PT-IOS-FASTLOOP-01",
    charter_sha256="3ed40bd1e3bfc433f340c995d3e5944b010e3099e8e1e1228953d2304646a793",
    purpose=ExecutionPurpose.EXPERIMENTAL,
    deployment_prefix="server-pt-fastloop-",
    authorization_prefix="SERVER-PT-FASTLOOP-",
    complete_attempt_limit=None,
    acceptance_cost_pin=None,
)
#: The S3/Q3 DHCP qualification campaign. Its charter is the adopted work
#: order `Next_Work_S3_Q3_FASTLOOP_PROPOSAL.md`. It runs versioned Q3-FL
#: qualification stages, never the HTTP commissioning phases, so its prefixes
#: name no deployment the commissioning setup would create.
DHCP_FASTLOOP_CAMPAIGN = ServerPtCampaign(
    campaign_id="SERVER-PT-DHCP-FASTLOOP-01",
    charter_sha256="6c24e5eaf0044e11191012fdd061d02db2098af3422664984844a876330ac5fe",
    purpose=ExecutionPurpose.EXPERIMENTAL,
    deployment_prefix="server-pt-dhcp-fastloop-",
    authorization_prefix="SERVER-PT-DHCP-FASTLOOP-",
    complete_attempt_limit=None,
    acceptance_cost_pin=None,
    forced_retirement_authorized=False,
)
DHCP_AUTONOMY_CAMPAIGN = ServerPtCampaign(
    campaign_id="SERVER-PT-DHCP-AUTONOMOUS-02",
    charter_sha256="3bb343ef80d75c0ebf37204c8fbfd57da23eea4e5de57a7227ee1ded2e2d1ea2",
    purpose=ExecutionPurpose.EXPERIMENTAL,
    deployment_prefix="server-pt-dhcp-autonomy-",
    authorization_prefix="SERVER-PT-DHCP-AUTONOMY-",
    complete_attempt_limit=None,
    acceptance_cost_pin=None,
    forced_retirement_authorized=True,
)
#: SP-1 routed DNS/HTTP. Its charter is the work order
#: `Prompt_SP1_Routed_DNS_HTTP.md` (SERVER-PT-SP1-ROUTED-DNS-HTTP-01), archived
#: byte-for-byte under `docs/reference/server-pt/assignments/`. It grants
#: owned-laboratory LIVE and bounded force retirement of the verified owned
#: process cohort after a failed graceful close, like the DHCP autonomy one.
SP1_ROUTED_CAMPAIGN = ServerPtCampaign(
    campaign_id="SERVER-PT-SP1-ROUTED-01",
    charter_sha256="df2291e7db938c4bd022b49286fb4934b226d7940b7355eaedc2ec78b793440e",
    purpose=ExecutionPurpose.EXPERIMENTAL,
    deployment_prefix="server-pt-sp1-routed-",
    authorization_prefix="SERVER-PT-SP1-ROUTED-",
    complete_attempt_limit=None,
    acceptance_cost_pin=None,
    forced_retirement_authorized=True,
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
# The separate work order authorizes one private capacity attempt after E12.
SP2_CAPACITY_SUCCESSOR_CAMPAIGN = ServerPtCampaign(
    campaign_id=SUCCESSOR_CAMPAIGN_ID,
    charter_sha256="8ff8760f1ca722908090164efd751e0a2af2e81c12410d4f23cf4b588b93868b",
    purpose=ExecutionPurpose.EXPERIMENTAL,
    deployment_prefix="server-pt-sp2-capacity-successor-",
    authorization_prefix="SERVER-PT-SP2-CAPACITY-SUCCESSOR-",
    complete_attempt_limit=None,
    acceptance_cost_pin=None,
    forced_retirement_authorized=False,
)
SP2_CAPACITY_RECOVERY_CAMPAIGN = ServerPtCampaign(
    campaign_id=RECOVERY_CAMPAIGN_ID,
    charter_sha256="61310ad81341b7ad601808f85d79468585ace500ede8e7c1657874d0e9a65b18",
    purpose=ExecutionPurpose.EXPERIMENTAL,
    deployment_prefix="server-pt-sp2-capacity-recovery-",
    authorization_prefix="SERVER-PT-SP2-CAPACITY-RECOVERY-",
    complete_attempt_limit=None,
    acceptance_cost_pin=None,
    forced_retirement_authorized=False,
)
SP2_CAPACITY_CONTINUITY_CAMPAIGN = ServerPtCampaign(
    campaign_id=CONTINUITY_CAMPAIGN_ID,
    charter_sha256="bfea5e9f1ecc906aa8a665b5f6bed2847a72a7ef61586ab93f11cdafddb60e71",
    purpose=ExecutionPurpose.EXPERIMENTAL,
    deployment_prefix="server-pt-sp2-capacity-recovery-02-",
    authorization_prefix="SERVER-PT-SP2-CAPACITY-RECOVERY-02-",
    complete_attempt_limit=None,
    acceptance_cost_pin=None,
    forced_retirement_authorized=False,
)
SP2_CAPACITY_ENABLE_CAMPAIGN = ServerPtCampaign(
    campaign_id=ENABLE_CAMPAIGN_ID,
    charter_sha256="147ddeaa2581d998fbc796c1ba8301ec05a1c1a9470b48fd4f1ad61dac185a5d",
    purpose=ExecutionPurpose.EXPERIMENTAL,
    deployment_prefix="server-pt-sp2-capacity-recovery-03-",
    authorization_prefix="SERVER-PT-SP2-CAPACITY-RECOVERY-03-",
    complete_attempt_limit=None,
    acceptance_cost_pin=None,
    forced_retirement_authorized=False,
)
SP2_CAPACITY_CONSOLE_CAMPAIGN = ServerPtCampaign(
    campaign_id=CONSOLE_CAMPAIGN_ID,
    charter_sha256="c0f3a6bd1c166f8b9073b7697032fdbe68a4fdb7ee4a0f3d90b0a6311b9b9213",
    purpose=ExecutionPurpose.EXPERIMENTAL,
    deployment_prefix="server-pt-sp2-capacity-recovery-04-",
    authorization_prefix="SERVER-PT-SP2-CAPACITY-RECOVERY-04-",
    complete_attempt_limit=None,
    acceptance_cost_pin=None,
    forced_retirement_authorized=False,
)
SP2_CAPACITY_ENTRY_CAMPAIGN = ServerPtCampaign(
    campaign_id=ENTRY_CAMPAIGN_ID,
    charter_sha256="2eb9671547715f8c64781cfab4998e51859c93a72a6aebc4ddba16de81b968ad",
    purpose=ExecutionPurpose.EXPERIMENTAL,
    deployment_prefix="server-pt-sp2-capacity-recovery-05-",
    authorization_prefix="SERVER-PT-SP2-CAPACITY-RECOVERY-05-",
    complete_attempt_limit=None,
    acceptance_cost_pin=None,
    forced_retirement_authorized=False,
    publication_required=True,
)


def _registered_campaign(
    campaign_id: str, charter_sha256: str, prefix: str
) -> ServerPtCampaign:
    return ServerPtCampaign(
        campaign_id=campaign_id,
        charter_sha256=charter_sha256,
        purpose=ExecutionPurpose.EXPERIMENTAL,
        deployment_prefix=prefix.lower(),
        authorization_prefix=prefix,
        complete_attempt_limit=None,
        acceptance_cost_pin=None,
        forced_retirement_authorized=False,
        publication_required=True,
    )


SP4_LIVE_CAMPAIGN = _registered_campaign(live.ID, live.CHARTER, f"{live.ID}-")
SP4_CAMPAIGN = _registered_campaign(sp4.ID, sp4.CHARTER, f"{sp4.ID}-")

SP2_REGISTERED_STOPPED_CAMPAIGNS = tuple(
    _registered_campaign(
        campaign_id,
        charter,
        # Only the first campaign was published without its number in the prefix.
        campaign_id.removesuffix("01")
        if campaign_id.endswith("-01")
        else f"{campaign_id}-",
    )
    for campaign_id, charter in registered.STOPPED_CHARTERS.items()
)
SP2_REGISTERED_CAMPAIGN = _registered_campaign(
    registered.CAMPAIGN_ID, registered.CHARTER_SHA256, f"{registered.CAMPAIGN_ID}-"
)
#: Campaigns whose laboratory is delegated to the implementer: they share the
#: owned save-prompt handling and bounded retirement of the DHCP autonomy one.
AUTONOMOUS_CAMPAIGN_IDS = frozenset(
    {
        DHCP_AUTONOMY_CAMPAIGN.campaign_id,
        SP4_CAMPAIGN.campaign_id,
        SP4_LIVE_CAMPAIGN.campaign_id,
        SP1_ROUTED_CAMPAIGN.campaign_id,
        SP2_CAMPAIGN.campaign_id,
        SP2_CAPACITY_SUCCESSOR_CAMPAIGN.campaign_id,
        SP2_CAPACITY_RECOVERY_CAMPAIGN.campaign_id,
        SP2_CAPACITY_CONTINUITY_CAMPAIGN.campaign_id,
        SP2_CAPACITY_ENABLE_CAMPAIGN.campaign_id,
        SP2_CAPACITY_CONSOLE_CAMPAIGN.campaign_id,
        SP2_CAPACITY_ENTRY_CAMPAIGN.campaign_id,
        SP2_REGISTERED_CAMPAIGN.campaign_id,
    }
)
CAMPAIGNS = {
    item.campaign_id: item
    for item in (
        C31_CAMPAIGN,
        FASTLOOP_CAMPAIGN,
        DHCP_FASTLOOP_CAMPAIGN,
        DHCP_AUTONOMY_CAMPAIGN,
        SP4_CAMPAIGN,
        SP4_LIVE_CAMPAIGN,
        SP1_ROUTED_CAMPAIGN,
        SP2_CAMPAIGN,
        SP2_CAPACITY_SUCCESSOR_CAMPAIGN,
        SP2_CAPACITY_RECOVERY_CAMPAIGN,
        SP2_CAPACITY_CONTINUITY_CAMPAIGN,
        SP2_CAPACITY_ENABLE_CAMPAIGN,
        SP2_CAPACITY_CONSOLE_CAMPAIGN,
        SP2_CAPACITY_ENTRY_CAMPAIGN,
        *SP2_REGISTERED_STOPPED_CAMPAIGNS,
        SP2_REGISTERED_CAMPAIGN,
    )
}


def source_authority_findings(
    campaign: ServerPtCampaign,
    source: RepositoryIdentity,
    ci: ExactCiEvidenceLike | None,
) -> tuple[str, ...]:
    """Name what keeps this source from authorizing a phase of `campaign`.

    Both purposes need a clean, committed checkout whose HEAD and tree were
    observed: frozen executable bytes. Delivery, and any charter that says so,
    needs publication. Only delivery needs an exact-SHA CI run; experimental refuses any CI object instead of ignoring
    it, so a green label can never ride along with an experimental grant.
    """
    found: list[str] = []
    if source.error or source.clean is not True or not source.head or not source.tree:
        found.append("source_not_clean_committed")
    delivery = campaign.purpose is ExecutionPurpose.DELIVERY
    if (delivery or campaign.publication_required) and (
        not source.upstream_head or source.upstream_head != source.head
    ):
        found.append("source_not_published")
    if delivery:
        if ci is None or ci.head_sha != source.head:
            found.append("exact_ci_missing")
    elif ci is not None:
        found.append("experimental_ci_claim_refused")
    return tuple(found)
