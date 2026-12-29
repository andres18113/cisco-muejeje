"""Immutable mail grant records. Only current external policy can authorize one."""

import hashlib
import json
import os
import re
import stat
from dataclasses import asdict
from pathlib import Path

from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    MailRequest,
)
from packet_tracer_mcp.shared.utils import resolve_within, safe_name_component

_LIMIT = 8192


def _encode(grant: AccountGrant) -> bytes:
    if type(grant) is not AccountGrant or not grant.valid():
        raise ValueError("Invalid mail grant")
    data = json.dumps(asdict(grant), sort_keys=True, separators=(",", ":")).encode()
    if len(data) > _LIMIT:
        raise ValueError("Oversize mail grant")
    return data


class MailGrantStore:
    """Open a pre-provisioned private host directory outside caller control."""

    def __init__(self, root: Path) -> None:
        """Keep the original path to detect unexpected redirection."""
        self._root = root.absolute()

    def _path(self, pin: str) -> Path:
        if type(pin) is not str or not re.fullmatch("[a-f0-9]{64}", pin):
            raise ValueError("Invalid grant reference")
        name = safe_name_component(pin) + ".json"
        path = self._root / name
        if (
            self._root.resolve(strict=True) != self._root
            or path.is_symlink()
            or resolve_within(self._root, name) != path
        ):
            raise OSError("Invalid grant location")
        return path

    def issue(self, grant: AccountGrant) -> str:
        """Host provisioning only. Return a pin to hold in independent policy."""
        raw = _encode(grant)
        pin = hashlib.sha256(raw).hexdigest()
        fd = os.open(
            self._path(pin),
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
            0o600,
        )
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        return pin

    def load(self, pin: str) -> AccountGrant | None:
        """Accept only the exact original bytes. Refuse missing or partial state."""
        try:
            path = self._path(pin)
            info = path.lstat()
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1
                or info.st_size > _LIMIT
            ):
                return None
            with path.open("rb") as stream:
                data = stream.read(_LIMIT + 1)
            if len(data) > _LIMIT or hashlib.sha256(data).hexdigest() != pin:
                return None
            fields = json.loads(data)
            request = MailRequest(**fields.pop("request"))
            grant = AccountGrant(request=request, **fields)
            return grant if _encode(grant) == data else None
        except (
            OSError,
            ValueError,
            AttributeError,
            KeyError,
            TypeError,
            RecursionError,
        ):
            return None
