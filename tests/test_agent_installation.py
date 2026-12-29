"""Independent installation inputs are mandatory for every controlled write."""

import hashlib
import os
from dataclasses import replace
from pathlib import Path

import pytest

from packet_tracer_mcp.application.ports.packet_tracer_agent import (
    AgentError,
    AgentIdentity,
)
from packet_tracer_mcp.infrastructure.agent.installation import ControlledInstall


def _digest(data):
    return hashlib.sha256(data).hexdigest()


_BODY = b"// synthetic fixture\nfunction main() {}\n"
_BUILD = _digest(_BODY)
_HEADER = b'var CM_BUILD = "' + _BUILD.encode("ascii") + b'";\n'
_SOURCE = _HEADER + _BODY
_PIN = _digest(_SOURCE)
_ARTIFACT = b"synthetic local asset"
_ID = AgentIdentity(
    _BUILD,
    "9.0.1.0858",
    "1" * 32,
    frozenset({"topology.observe"}),
    "org.ciscomuejeje.agent",
    "1.1.0",
)


@pytest.fixture
def install(tmp_path):
    """Create only inert fixtures. No installed or genuine .pts is required."""
    artifact = tmp_path / "candidate.pts"
    editor = tmp_path / "registered-main.js"
    artifact.write_bytes(_ARTIFACT)
    editor.write_bytes(_SOURCE)
    return ControlledInstall(artifact, _digest(_ARTIFACT), editor, _ID.session, _BUILD)


@pytest.mark.parametrize("ending", [b"\n", b"\r\n"])
def test_exact_source_or_crlf_only(install, ending):
    """Cisco exports CRLF on Windows, while the build hashes LF."""
    install.registered_source.write_bytes(_SOURCE.replace(b"\n", ending))
    assert install.verify(_ID, _PIN) is None


@pytest.mark.parametrize(
    "field,value",
    [
        ("session", "2" * 32),
        ("session", ""),
        ("session", None),
        ("build", "a" * 64),
        ("pt", "9.0.1"),
        ("module", "org.other.agent"),
        ("version", "1.0.0"),
    ],
)
def test_identity_must_match_even_with_valid_files(install, field, value):
    """Reject foreign sessions, simulation versions and module builds."""
    with pytest.raises(AgentError):
        install.verify(replace(_ID, **{field: value}), _PIN)


@pytest.mark.parametrize(
    "field", ["artifact", "artifact_sha256", "registered_source", "session", "build"]
)
def test_missing_install_input(install, field):
    """A plausible module identity cannot supply a missing verifier input."""
    with pytest.raises(AgentError):
        replace(install, **{field: None}).verify(_ID, _PIN)


@pytest.mark.parametrize(
    "pin", [None, True, "0" * 64, _PIN.upper(), _PIN + "\n", _PIN[:-1], ""]
)
def test_mutation_needs_exact_external_source_pin(install, pin):
    """Source integrity must be known independently of the running process."""
    with pytest.raises(AgentError):
        install.verify(_ID, pin)


@pytest.mark.parametrize("field", ["artifact", "registered_source"])
@pytest.mark.parametrize(
    "failure",
    [
        "missing",
        "directory",
        "oversize",
        "empty",
        "substitute",
        "relative",
        "traversal",
    ],
)
def test_each_verification_reads_both_files_again(install, field, failure):
    """A prior match never authorizes another call."""
    install.verify(_ID, _PIN)
    path = getattr(install, field)
    if failure == "missing":
        path.unlink()
    elif failure == "directory":
        path.unlink()
        path.mkdir()
    elif failure == "oversize":
        with path.open("wb") as output:
            output.truncate((16 << 20) + 1)
    elif failure == "empty":
        path.write_bytes(b"")
    elif failure == "substitute":
        path.write_bytes(b"X" + path.read_bytes()[1:])
    elif failure == "relative":
        install = replace(install, **{field: Path(path.name)})
    elif failure == "traversal":
        subdir = path.parent / "child"
        subdir.mkdir()
        install = replace(install, **{field: subdir / ".." / path.name})
    with pytest.raises(AgentError) as error:
        install.verify(_ID, _PIN)
    assert str(path.parent) not in str(error.value)


@pytest.mark.parametrize(
    "change",
    [
        b"\xef\xbb\xbf" + _SOURCE,
        _SOURCE.replace(b"\n", b"\r"),
        _SOURCE + b"\n",
        _SOURCE[:-1],
        _SOURCE.replace(b" ", b"  "),
        _SOURCE + b"\x00",
    ],
)
def test_no_other_editor_normalization(install, change):
    """BOM, bare CR, whitespace, truncation and extra bytes never compare equal."""
    install.registered_source.write_bytes(change)
    with pytest.raises(AgentError):
        install.verify(_ID, _PIN)


@pytest.mark.parametrize(
    "source",
    [
        _HEADER + b"other",
        _SOURCE.replace(_BUILD.encode(), b"a" * 64),
        _BODY,
        _SOURCE.replace(b" = ", b"="),
    ],
)
def test_build_is_bound_to_header_and_body(install, source):
    """A trusted source digest for the wrong build must still fail."""
    install.registered_source.write_bytes(source)
    with pytest.raises(AgentError):
        install.verify(_ID, _digest(source))


@pytest.mark.parametrize("field", ["artifact", "registered_source"])
@pytest.mark.parametrize("redirect", ["leaf", "directory", "hardlink"])
def test_redirects_rejected_even_when_contents_match(install, field, redirect):
    """A matching alias is outside the controlled directory contract."""
    target = getattr(install, field)
    redirected = target.parent / "alias"
    try:
        if redirect == "leaf":
            redirected.symlink_to(target)
        elif redirect == "directory":
            redirected.symlink_to(target.parent, target_is_directory=True)
            redirected = redirected / target.name
        else:
            redirected.hardlink_to(target)
    except (NotImplementedError, OSError):
        pytest.skip("Filesystem does not permit this fixture")
    with pytest.raises(AgentError):
        replace(install, **{field: redirected}).verify(_ID, _PIN)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="POSIX named pipe fixture")
def test_nonregular_file_rejected_before_open(install, monkeypatch):
    """Never block reading a pipe purporting to be the pinned artifact."""
    install.artifact.unlink()
    os.mkfifo(install.artifact)
    monkeypatch.setattr(os, "open", lambda *a, **kw: pytest.fail("opened FIFO"))
    with pytest.raises(AgentError):
        install.verify(_ID, _PIN)


def test_replace_after_check_before_open(install, monkeypatch):
    """File identity must match between path inspection and the held descriptor."""
    original = os.open
    replacement = install.artifact.with_name("replacement.pts")
    replacement.write_bytes(_ARTIFACT)

    def swap(path, flags, *args, **kwargs):
        if Path(path) == install.artifact:
            replacement.replace(path)
        return original(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", swap)
    with pytest.raises(AgentError):
        install.verify(_ID, _PIN)


def test_source_open_does_not_permit_artifact_swap(install, monkeypatch):
    """Recheck the original identity after the other file was read."""
    original = os.open

    def swap(path, flags, *args, **kwargs):
        if Path(path) == install.registered_source:
            install.artifact.write_bytes(b"wrong")
        return original(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", swap)
    with pytest.raises(AgentError):
        install.verify(_ID, _PIN)


def test_foreign_session_cannot_be_claimed_by_a_pinned_reader(
    tmp_path, install, monkeypatch
):
    """Reject before persisting ownership or sending even the handshake."""
    from packet_tracer_mcp.infrastructure.agent import mailbox

    foreign = replace(_ID, session="a" * 32)
    folder = tmp_path / foreign.session
    folder.mkdir()
    monkeypatch.setattr(mailbox, "discover", lambda *a, **kw: (foreign, 0))
    client = mailbox.MailboxAgent(_BUILD, tmp_path, installation=install)
    monkeypatch.setattr(client, "_send", lambda *a: pytest.fail("foreign handshake"))
    with pytest.raises(AgentError, match="INSTALL_IDENTITY_MISMATCH"):
        client.identity()
    assert not list(folder.iterdir())


@pytest.mark.skipif(os.name != "nt", reason="NTFS metadata")
def test_windows_copied_artifact(install):
    """Changing metadata before admission must not invalidate identical bytes."""
    import time

    time.sleep(0.02)
    install.artifact.write_bytes(_ARTIFACT)
    assert install.verify(_ID, _PIN) is None


def test_descriptor_metadata_must_stay_stable(install, monkeypatch):
    """A changed ctime on the same open descriptor still invalidates admission."""
    from types import SimpleNamespace

    original = os.fstat
    calls = 0

    def changed(fd):
        nonlocal calls
        metadata = original(fd)
        calls += 1
        if calls != 2:
            return metadata
        fields = {k: getattr(metadata, k) for k in dir(metadata) if k.startswith("st_")}
        fields["st_ctime_ns"] += 1
        return SimpleNamespace(**fields)

    monkeypatch.setattr(os, "fstat", changed)
    with pytest.raises(AgentError, match="INSTALL_FILE_CHANGED"):
        install.verify(_ID, _PIN)


@pytest.mark.parametrize("ending", [b"\n", b"\r\n"])
@pytest.mark.parametrize("mode", ["headless", "embedded", "resource"])
def test_registered_script_cannot_establish_an_external_page(
    install, tmp_path, ending, mode
):
    """Even without manifest metadata, a resource script needs separate custody."""
    from scripts.build_agent import assemble

    stage = tmp_path / "stage"
    manifest = assemble(
        stage, panel=mode == "embedded", panel_resource=mode == "resource"
    )
    install.registered_source.write_bytes(
        (stage / "main.js").read_bytes().replace(b"\n", ending)
    )
    identity = replace(_ID, build=manifest["build"])
    bound = replace(install, build=identity.build)
    if mode == "resource":
        with pytest.raises(AgentError, match="INSTALL_EXTERNAL_INTERFACE"):
            bound.verify(identity, manifest["source_sha256"])
    else:
        bound.verify(identity, manifest["source_sha256"])
