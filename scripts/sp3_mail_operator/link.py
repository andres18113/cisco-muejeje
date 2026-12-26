"""Private parent pipe for a Windows mail host under an authenticated OS operator."""

import json
import sys
from threading import Lock

_LOCK = Lock()


def ask(action: str, **data: object) -> dict:
    """Never put a bearer in command arguments, an environment or a transcript."""
    with _LOCK:
        print("@mail:" + json.dumps(dict(action=action, **data)), flush=True)
        try:
            result = json.loads(sys.stdin.readline(8192))
            if result["ok"] is True:
                return result
        except (KeyError, TypeError, ValueError):
            pass
        raise OSError("Operator approval unavailable")


class RemoteHead:
    """The parent holds all remote credentials. The host can only append or read."""

    def initialize(self, identity: str, head: bytes) -> bool:
        """Create only for the explicit provisioning command."""
        return ask("initialize", identity=identity, head=head.hex())["ok"]

    def current(self, identity: str) -> bytes:
        """No local cache is admissible."""
        return bytes.fromhex(ask("current", identity=identity)["head"])

    def advance(self, identity: str, previous: bytes, head: bytes) -> bool:
        """Block the ledger on a stale parent or ambiguous response."""
        return ask(
            "advance", identity=identity, previous=previous.hex(), head=head.hex()
        )["ok"]


def connect(principal: str, sha: str) -> dict:
    """Bind the one-shot operator to this approved Windows child."""
    return ask("hello", principal=principal, sha=sha)
