"""External, single-campaign GitHub witness. Only the private operator runs gh."""

import hashlib
import json
import re
import secrets
import subprocess

_PREFIX = "repos/andres18113/cisco-muejeje/git/"
_ERROR = "Independent mail witness unavailable"
_QUERY = """
query($ref:String!) {
 viewer { login }
 repository(owner:"andres18113",name:"cisco-muejeje") {
   isPrivate
   ref(qualifiedName:$ref) {
     name
     target { ... on Commit {
       oid
       history(first:16) {
         pageInfo { hasNextPage }
         nodes { oid message tree { oid } parents(first:1) { totalCount nodes { oid } } }
       }
     } }
   }
 }
}
"""


def _api(path, body, method="POST"):
    result = subprocess.run(
        [
            "/usr/bin/gh",
            "api",
            "--hostname",
            "github.com",
            "--method",
            method,
            path,
            "--input",
            "-",
        ],
        input=json.dumps(body).encode("ascii"),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=12,
        cwd="/tmp",
    )
    if result.returncode:
        raise OSError(_ERROR)
    return json.loads(result.stdout)


def _tree(identity: str) -> str:
    # Git's object encoding for a fixed, one-file tree containing only the ledger ID.
    blob = hashlib.sha1(b"blob 64\0" + identity.encode("ascii")).digest()
    data = b"100644 ledger\0" + blob
    return hashlib.sha1(b"tree %d\0" % len(data) + data).hexdigest()


class GitHubHead:
    """One private, append-only, orphan branch per independently pinned identity."""

    def __init__(self, branch: str) -> None:
        """Pin the dedicated branch for the whole operation."""
        if type(branch) is not str or not re.fullmatch(
            "ops/mail-witness-[a-f0-9]{32}", branch
        ):
            raise ValueError(_ERROR)
        self.branch = branch
        self.ref = "refs/heads/" + branch

    def _read(self, identity):
        if type(identity) is not str or not re.fullmatch("[0-9a-f]{64}", identity):
            raise ValueError(_ERROR)
        reply = _api("graphql", {"query": _QUERY, "variables": {"ref": self.ref}})
        data = reply["data"]
        repo = data["repository"]
        if (
            reply.get("errors")
            or data["viewer"]["login"] != "andres18113"
            or repo["isPrivate"] is not True
        ):
            raise OSError(_ERROR)
        ref = repo["ref"]
        if ref is None:
            return None, []
        tip = ref["target"]
        history = tip["history"]
        nodes = history["nodes"]
        if (
            ref["name"] != self.branch
            or not 1 <= len(nodes) <= 16
            or history["pageInfo"]["hasNextPage"] is not False
        ):
            raise OSError(_ERROR)
        expected = tip["oid"]
        heads = []
        for i, node in enumerate(nodes):
            parents = node["parents"]
            count = int(i + 1 < len(nodes))
            match = re.fullmatch(r"([a-f0-9]{64}) [a-f0-9]{32}\n?", node["message"])
            if (
                not match
                or node["oid"] != expected
                or not re.fullmatch("[a-f0-9]{40}", expected)
                or node["tree"]["oid"] != _tree(identity)
                or parents["totalCount"] != count
                or len(parents["nodes"]) != count
            ):
                raise OSError(_ERROR)
            expected = parents["nodes"][0]["oid"] if count else None
            heads.append(bytes.fromhex(match[1]))
        if len(set(heads)) != len(heads):
            raise OSError(_ERROR)
        return tip["oid"], heads

    def current(self, identity: str) -> bytes:
        """Read and validate remote state without any local ref or fallback."""
        try:
            return self._read(identity)[1][0]
        except Exception:
            raise OSError(_ERROR) from None

    def initialize(self, identity: str, head: bytes) -> bool:
        """Create the root once. Never replace an existing ref."""
        return self._append(identity, None, head)

    def advance(self, identity: str, previous: bytes, head: bytes) -> bool:
        """Append only to the observed predecessor. Never merge or force."""
        if type(previous) is not bytes or len(previous) != 32:
            return False
        return self._append(identity, previous, head)

    def _append(self, identity, previous, head):
        try:
            if type(head) is not bytes or len(head) != 32:
                return False
            oid, heads = self._read(identity)
            if (
                previous != (heads[0] if heads else None)
                or head in heads
                or len(heads) >= 16
            ):
                return False
            tree = _tree(identity)
            if oid is None:
                entry = dict(
                    path="ledger", mode="100644", type="blob", content=identity
                )
                if _api(_PREFIX + "trees", {"tree": [entry]})["sha"] != tree:
                    return False
            # Different contenders proposing the same digest must also be siblings.
            new = _api(
                _PREFIX + "commits",
                dict(
                    tree=tree,
                    parents=[oid] if oid else [],
                    message=head.hex() + " " + secrets.token_hex(16),
                ),
            )["sha"]
            if not re.fullmatch("[a-f0-9]{40}", new):
                return False
            if oid is None:
                result = _api(_PREFIX + "refs", {"ref": self.ref, "sha": new})
            else:
                result = _api(_PREFIX + self.ref, {"sha": new, "force": False}, "PATCH")
            return (
                result["ref"] == self.ref
                and result["object"]["sha"] == new
                and self._read(identity) == (new, [head, *heads])
            )
        except Exception:
            return False
