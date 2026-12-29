"""Single-use public mail jobs and the evidence needed for a successful result."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Profile:
    """Bound the actual messages and the native session, independently of the client."""

    sites: tuple[str, ...]
    seconds: int
    calls: int
    dhcp: bool = False
    mode: str = "all_pairs"

    def plan(self, job: str):
        """Derive the only message sequence admitted for this profile."""
        from packet_tracer_mcp.domain.enterprise.services.mail_exchange import (
            ExchangePlan,
        )

        return ExchangePlan(self.sites, job, mode=self.mode)


PROFILES = {
    "pair": Profile(("HQ",) * 2, 900, 2200),
    "dhcp3": Profile(("HQ",) * 3, 1200, 3800, dhcp=True),
    "vlan6": Profile(("HQ",) * 6, 2100, 6500),
    "sites9": Profile(
        ("HQ",) * 3 + ("BR1",) * 3 + ("BR2",) * 3, 2400, 7200, mode="representative"
    ),
    "lan20": Profile(("HQ",) * 20, 4200, 12000, mode="representative"),
}


def canonical(value: object) -> bytes:
    """Keep acknowledgements identical across both interpreters."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")


def digest(value: object) -> str:
    """Bind the canonical value, including types and order."""
    return hashlib.sha256(canonical(value)).hexdigest()


def admitted(job: str, profile: str) -> bool:
    """Only a bounded lab can be selected by the authorized launcher."""
    return bool(
        type(job) is str
        and re.fullmatch("[a-f0-9]{32}", job)
        and type(profile) is str
        and profile in PROFILES
    )


@dataclass(frozen=True)
class Approval:
    """Operator launch authority. No field comes from an MCP tool invocation."""

    job: str
    profile: str
    source: str
    tree: str
    inventory: str
    expires: int

    def __post_init__(self) -> None:
        """Reject malformed operator bindings before the host starts."""
        if not (
            admitted(self.job, self.profile)
            and all(
                type(x) is str and re.fullmatch("[0-9a-f]{40}", x)
                for x in (self.source, self.tree)
            )
            and type(self.inventory) is str
            and re.fullmatch("[0-9a-f]{64}", self.inventory)
            and type(self.expires) is int
            and self.expires > 0
        ):
            raise ValueError("Invalid mail job approval.")

    @property
    def limit(self) -> Profile:
        """Return fixed product bounds."""
        return PROFILES[self.profile]

    @property
    def identity(self) -> str:
        """Bind the source, host, lifetime, messages and restore allowance."""
        return digest({"approval": asdict(self), "profile": asdict(self.limit)})


class Refused(RuntimeError):
    """Closed reason for a stopped mail exchange."""


def require(condition: object, reason: str) -> None:
    """Fail closed using a message safe for the caller."""
    if not condition:
        raise Refused(reason)


class Reservations:
    """Only the first witnessed reservation permits an action. No retry after a lost answer."""

    def __init__(self, commit: Callable[[str, dict], None], guard: Callable[[], bool]):
        """Keep one reservation set per approval."""
        self._commit = commit
        self._guard = guard
        self._spent: set[str] = set()

    def __call__(self, name: str) -> bool:
        """Persist before handoff. A lost acknowledgement cannot reopen a slot."""
        require(
            type(name) is str
            and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,120}", name)
            and name not in self._spent,
            "duplicate_or_invalid_effect",
        )
        self._spent.add(name)
        require(self._guard() is True, "authorization_lost")
        self._commit("reserve", {"effect": name})
        require(self._guard() is True, "authorization_lost")
        return True
