"""Bind classic inventory and submission callbacks to the same bridge channel."""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class ClassicOperation:
    """Disconnected calls get no callbacks. Previews may only read."""

    query: Callable[[], list[dict]] | None = None
    send: Callable[[str], bool] | None = None
    wait: Callable[[str, float], str | None] | None = None

    @property
    def connected(self) -> bool:
        """Report whether this invocation selected a channel."""
        return self.query is not None


@dataclass(frozen=True)
class ClassicBridge:
    """Use the registry's existing session, selecting once per invocation."""

    pick_channel: Callable[[], str]
    query_inventory: Callable[..., list[dict]]
    send_payload: Callable[..., bool]
    send_and_wait: Callable[..., str | None]

    def bind(self, *, dry_run: bool) -> ClassicOperation:
        """Keep the selection even if availability changes after the first read."""
        channel = self.pick_channel()
        if channel not in ("http", "file"):
            return ClassicOperation()

        def query() -> list[dict]:
            return self.query_inventory(channel=channel)

        if dry_run:
            return ClassicOperation(query=query)
        return ClassicOperation(
            query=query,
            send=lambda script: self.send_payload(script, channel=channel),
            wait=lambda script, timeout: self.send_and_wait(
                script, timeout=timeout, channel=channel
            ),
        )
