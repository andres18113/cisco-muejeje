"""Closed-operation Packet Tracer boundary with explicit dispatch evidence."""

from dataclasses import dataclass
from typing import Literal, Protocol


class AgentError(RuntimeError):
    """Report a refusal by stable code, without paths or external messages."""

    def __init__(self, code: str):
        """Keep external detail out of the public exception."""
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class AgentIdentity:
    """Identify a specific loaded module and the operations it advertises."""

    build: str
    pt: str
    session: str
    capabilities: frozenset[str]
    module: str
    version: str


@dataclass(frozen=True)
class AgentRequest:
    """Name one operation and supply its arguments as data."""

    name: str
    args: dict[str, object]


@dataclass(frozen=True)
class RequestKey:
    """Bind a dispatch to its engine lifetime and admission sequence."""

    session: str
    seq: int
    op: str


@dataclass(frozen=True)
class DispatchResult:
    """Report handler execution independently from native state verification."""

    key: RequestKey
    outcome: Literal["COMPLETED", "REFUSED", "UNKNOWN"]
    started: bool | None
    code: str
    value: object
    identity: AgentIdentity


class PacketTracerAgent(Protocol):
    """Admit one command at a time and never replay unobserved effects."""

    def identity(self) -> AgentIdentity:
        """Return the fresh, handshaken identity or raise AgentError."""
        ...

    def dispatch(self, request: AgentRequest) -> DispatchResult:
        """Reject before publication or return an explicit execution observation."""
        ...

    def settle(self, key: RequestKey) -> DispatchResult:
        """Check a pending operation for a late receipt without sending work."""
        ...
