"""Types that describe one Server-PT campaign and what it may spend."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, StrEnum


class ExecutionPurpose(StrEnum):
    """Why a campaign contacts Packet Tracer; it bounds what it may claim."""

    __str__ = Enum.__str__

    DELIVERY = "delivery"
    EXPERIMENTAL = "experimental"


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


@dataclass(frozen=True)
class CampaignAllowance:
    """The charter's campaign-wide ceilings and their protected tail."""

    total_operations: int
    total_seconds: int
    protected_operations: int
    protected_seconds: int
