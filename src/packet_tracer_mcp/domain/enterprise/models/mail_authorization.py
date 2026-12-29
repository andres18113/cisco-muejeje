"""Immutable operation and account bindings for a single authorized message."""

import re
from dataclasses import asdict, dataclass
from uuid import UUID


def valid_operation(value: str) -> bool:
    """Accept only a canonical lower-case UUID4."""
    try:
        return type(value) is str and str(UUID(value, version=4)) == value
    except ValueError:
        return False


@dataclass(frozen=True)
class MailRequest:
    """Only the operation intent is caller data."""

    deployment_id: str
    configuration_run_id: str
    operation_id: str
    sender_device_id: str
    recipient_device_id: str
    mode: str


@dataclass(frozen=True)
class MailGrant:
    """Trusted operator binding, kept outside the request and the bridge.

    Pin the principal, owned session, setup record and manifest by digest.
    sender_name is the physical PC name used for the retained engine claim.
    """

    request: MailRequest
    owner: str
    session: str
    record: str
    manifest: str
    sender_name: str
    message_ref: str

    def valid(self) -> bool:
        """Check the exact supported shape before any reservation or disclosure."""
        r = self.request
        return (
            type(r) is MailRequest
            and all(
                type(x) is str
                and x.isprintable()
                and x.strip() == x
                and 0 < len(x) <= 256
                for x in (*asdict(r).values(), self.sender_name)
            )
            and r.sender_device_id.casefold() != r.recipient_device_id.casefold()
            and r.mode in ("dispatch_only", "dispatch_and_observe")
            and valid_operation(r.operation_id)
            and all(
                is_digest(x)
                for x in (self.owner, self.session, self.record, self.manifest)
            )
            and type(self.message_ref) is str
            and re.fullmatch("msg/[0-9a-f]{32}", self.message_ref) is not None
        )


def is_digest(value: str) -> bool:
    """Validate an opaque host identity or record digest."""
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value) is not None


@dataclass(frozen=True)
class AccountGrant(MailGrant):
    """Bind the two account identities from the approved paired setup."""

    sender_account: str
    recipient_account: str

    def valid(self) -> bool:
        """Require two distinct account digests in addition to the B5 bindings."""
        return (
            super().valid()
            and is_digest(self.sender_account)
            and is_digest(self.recipient_account)
            and self.sender_account != self.recipient_account
        )
