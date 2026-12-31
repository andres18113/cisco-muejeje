"""Check a controlled installation against independent, operator-pinned inputs.

The operator must protect both pins and bind the original artifact and editor
export to the selected installation. This checks local files at admission.
It cannot attest executing code, exclude a malicious same-user process or
prove that a caller supplied an authentic editor export. Never substitute a
module's claims for the external pins or for the source exported by Cisco.
"""

import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from ...application.ports.packet_tracer_agent import AgentError, AgentIdentity
from ...shared.utils import resolve_within, safe_name_component
from .protocol import BUILD, ID

_ARTIFACT_LIMIT = 16 << 20
_SOURCE_LIMIT = 1 << 20


def _stamp(metadata: os.stat_result) -> tuple[int, ...]:
    # Windows lstat and fstat can disagree on the meaning of ctime.
    # Match birth time across APIs and retain ctime for same-API rechecks.
    timestamp = metadata.st_ctime_ns
    if os.name == "nt":
        timestamp = getattr(metadata, "st_birthtime_ns", timestamp)
    return (
        metadata.st_dev,
        metadata.st_ino,
        metadata.st_size,
        metadata.st_mtime_ns,
        timestamp,
        metadata.st_mode,
        metadata.st_nlink,
        metadata.st_ctime_ns,
    )


def _redirected(metadata: os.stat_result) -> bool:
    return stat.S_ISLNK(metadata.st_mode) or bool(
        getattr(metadata, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _inspect(path: Path, limit: int) -> tuple[int, ...]:
    if (
        not isinstance(path, Path)
        or not path.is_absolute()
        or path.drive.startswith("\\")
        or ".." in path.parts
        or any(":" in component for component in path.parts[1:])
        or safe_name_component(path.name) != path.name
    ):
        raise AgentError("INSTALL_INVALID_PATH")
    for parent in reversed(path.parents):
        entry = parent.lstat()
        if _redirected(entry) or not stat.S_ISDIR(entry.st_mode):
            raise AgentError("INSTALL_REDIRECTED_PATH")
    entry = path.lstat()
    if (
        _redirected(entry)
        or not stat.S_ISREG(entry.st_mode)
        or entry.st_nlink != 1
        or not entry.st_ino
        or resolve_within(path.parent, path.name) != path
    ):
        raise AgentError("INSTALL_INVALID_FILE")
    if not 0 < entry.st_size <= limit:
        raise AgentError("INSTALL_INVALID_SIZE")
    return _stamp(entry)


def _read(path: Path, expected: tuple[int, ...], limit: int) -> bytes:
    flags = os.O_RDONLY
    for option in ("O_BINARY", "O_NOFOLLOW", "O_NONBLOCK"):
        flags |= getattr(os, option, 0)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as stream:
        opened = _stamp(os.fstat(descriptor))
        if opened[:-1] != expected[:-1]:
            raise AgentError("INSTALL_FILE_CHANGED")
        data = stream.read(limit + 1)
        after = os.fstat(descriptor)
        if len(data) != after.st_size or _stamp(after) != opened:
            raise AgentError("INSTALL_FILE_CHANGED")
        return data


@dataclass(frozen=True)
class ControlledInstall:
    """External evidence for one session, rechecked before every mutation.

    Pass original absolute paths without resolving aliases. Obtain the SHA-256
    of the encrypted artifact through a trusted channel separate from the
    module. The source file must be exported from the selected registration.
    """

    artifact: Path
    artifact_sha256: str
    registered_source: Path
    session: str
    build: str

    def verify(self, identity: AgentIdentity, source_sha256: str) -> None:
        """Raise AgentError on missing, changed or unbound installation inputs."""
        if any(
            type(pin) is not str or not BUILD.fullmatch(pin)
            for pin in (self.artifact_sha256, self.build, source_sha256)
        ):
            raise AgentError("INSTALL_INVALID_PIN")
        if (
            not isinstance(identity, AgentIdentity)
            or type(self.session) is not str
            or not ID.fullmatch(self.session)
            or identity.session != self.session
            or identity.build != self.build
            or identity.module != "org.ciscomuejeje.agent"
            or identity.version != "1.1.0"
            or identity.pt != "9.0.1.0858"
        ):
            raise AgentError("INSTALL_IDENTITY_MISMATCH")
        try:
            artifact_stamp = _inspect(self.artifact, _ARTIFACT_LIMIT)
            source_stamp = _inspect(self.registered_source, 2 * _SOURCE_LIMIT)
            if artifact_stamp[:2] == source_stamp[:2]:
                raise AgentError("INSTALL_DUPLICATE_FILE")
            artifact = _read(self.artifact, artifact_stamp, _ARTIFACT_LIMIT)
            exported = _read(self.registered_source, source_stamp, 2 * _SOURCE_LIMIT)
            if (
                _inspect(self.artifact, _ARTIFACT_LIMIT) != artifact_stamp
                or _inspect(self.registered_source, 2 * _SOURCE_LIMIT) != source_stamp
            ):
                raise AgentError("INSTALL_FILE_CHANGED")
        except (ValueError, OSError, RuntimeError) as exc:
            if isinstance(exc, AgentError):
                raise
            raise AgentError("INSTALL_UNREADABLE") from exc
        if hashlib.sha256(artifact).hexdigest() != self.artifact_sha256:
            raise AgentError("INSTALL_ARTIFACT_MISMATCH")
        source = exported.replace(b"\r\n", b"\n")
        if (
            not 0 < len(source) <= _SOURCE_LIMIT
            or b"\r" in source
            or b"\x00" in source
            or hashlib.sha256(source).hexdigest() != source_sha256
        ):
            raise AgentError("INSTALL_SOURCE_MISMATCH")
        header, _, body = source.partition(b"\n")
        if (
            header != b'var CM_BUILD = "' + self.build.encode("ascii") + b'";'
            or not body.strip()
            or hashlib.sha256(body).hexdigest() != self.build
        ):
            raise AgentError("INSTALL_BUILD_MISMATCH")
        # The single-script verifier has no independent Custom Interface export.
        # Check the bound script even when a caller omitted manifest metadata.
        if b"\nvar CM_PANEL_SHA256 = " in source:
            raise AgentError("INSTALL_EXTERNAL_INTERFACE")
