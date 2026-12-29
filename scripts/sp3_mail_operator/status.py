"""Reopen the retired A1 operation through the default Windows SDK host."""

import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

from packet_tracer_mcp.adapters.mcp.mail_operator import OperatorMail
from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import MailGrantStore

from . import endpoint, link

_PORT = 44961
_RESOURCE = "https://127.0.0.1:44961/mcp"
_STATUS = "pt_mail_status"


def require(ok):
    """Never emit a raw response or local paths."""
    if not ok:
        raise ValueError("Stored status unavailable")


def connect(sha):
    """Match the process token and source to the independent operator."""
    whoami = Path(os.environ["SystemRoot"]) / "System32" / "whoami.exe"
    output = subprocess.check_output(
        [str(whoami), "/user", "/fo", "csv", "/nh"], timeout=5
    )
    sid = re.fullmatch(rb'"[^"]+","(S-1-[0-9-]+)"', output.strip())
    require(
        sid
        and sha
        == subprocess.check_output(
            ["git", "rev-parse", "HEAD"], text=True, timeout=5
        ).strip()
    )
    return link.connect(hashlib.sha256(b"SP3B6C-operator/" + sid[1]).hexdigest(), sha)


def main():
    """Read exactly the committed public receipt through a fresh status-only host."""
    binding = connect(sys.argv[1])
    root = (
        Path(os.environ["LOCALAPPDATA"]) / "SP2-qualification" / "SP3B6C-A1-01-private"
    )
    receipt = Path("docs/reference/server-pt/evidence/sp3b6c/sp3b6c-a1-01.json")
    expected = json.loads(receipt.read_bytes())["request"]
    require(expected["operation_id"] == binding["operation"])
    (file,) = root.glob("*.json")
    grant = MailGrantStore(root).load(file.stem)
    require(grant is not None)
    witness = link.RemoteHead()
    identity = binding["identity"]
    before = witness.current(identity)
    host = OperatorMail(
        issuer=binding["issuer"],
        resource=_RESOURCE,
        subject=binding["subject"],
        client_id=binding["client"],
        storage=root,
        authority=Path(binding["authority"]),
        ledger_id=identity,
        witness=witness,
    )

    async def read(sdk):
        require([t.name for t in (await sdk.list_tools()).tools] == [_STATUS])
        keys = {k: expected[k] for k in ("deployment_id", "operation_id")}
        result = await sdk.call_tool(_STATUS, keys)
        require(not result.isError and len(result.content) == 1)
        require(
            result.content[0].text
            == json.dumps(expected, sort_keys=True, separators=(",", ":"))
        )
        print("@stage:receipt_matched", flush=True)

    token = link.ask(
        "issue",
        identity=identity,
        resource=_RESOURCE,
        grant=asdict(grant),
        pin=file.stem,
    )["token"]
    try:
        with endpoint.endpoint(root, host.host, _PORT) as trust:
            asyncio.run(endpoint.invoke(_RESOURCE, trust, token, read))
    finally:
        link.ask("revoke", identity=identity)
        require(asyncio.run(host.verify_token(token)) is None)
    require(before == witness.current(identity))
    print("@stage:unchanged_revoked", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        sys.exit("Stored status unavailable")
