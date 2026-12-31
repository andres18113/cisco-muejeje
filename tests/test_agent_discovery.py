"""Discovery must inspect historical sessions without resolving every ancestor."""

import stat
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from test_agent_protocol import BUILD, SESSION, make_session

from packet_tracer_mcp.infrastructure.agent import AgentError, session


@pytest.mark.parametrize("mutation", [False, True])
def test_history_never_multiplies_resolution_cost(tmp_path, mutation):
    """Six old sessions add no resolutions, but a second live one always counts."""
    make_session(tmp_path, last_seq=7)

    def measure():
        with patch.object(
            session, "resolve_within", wraps=session.resolve_within
        ) as fn:
            identity, seq = session.discover(tmp_path, BUILD, mutation=mutation)
            assert (identity.session, seq) == (SESSION, 7)
            return fn.call_count

    count = measure()
    for digit in "123456":
        make_session(tmp_path, digit * 32, heartbeat_ms=1)
    assert 0 < count == measure()
    make_session(tmp_path, "a" * 32)
    with pytest.raises(AgentError, match="MULTIPLE_SESSIONS"):
        session.discover(tmp_path, BUILD, mutation=mutation)


@pytest.mark.parametrize("history", [{"heartbeat_ms": 1}, {"state": "stopped"}])
def test_history_still_quarantines_writes(tmp_path, history):
    """New journals in inactive sessions cannot disappear behind a cached result."""
    make_session(tmp_path)
    old = make_session(tmp_path, "c" * 32, **history)
    session.discover(tmp_path, BUILD, mutation=True)
    (old / "mutation-old.pending").touch()
    assert session.discover(tmp_path, BUILD, mutation=False)[0].session == SESSION
    with pytest.raises(AgentError, match="PRIOR_MUTATION_UNRESOLVED"):
        session.discover(tmp_path, BUILD, mutation=True)


@pytest.mark.parametrize("target", ["directory", "engine", "broken", "missing"])
def test_damaged_history_is_not_filtered_out(tmp_path, target):
    """Refuse unsafe or unreadable entries even with a healthy active engine."""
    make_session(tmp_path)
    old = make_session(tmp_path, "c" * 32, state="stopped")
    path = old if target == "directory" else old / "engine.json"
    if target in ("directory", "engine"):
        dest = path.rename(tmp_path / "outside")
        try:
            path.symlink_to(dest, target_is_directory=target == "directory")
        except OSError as exc:
            pytest.skip(f"Test environment cannot create symlinks: {exc}")
        cause = "INVALID_PATH"
    elif target == "broken":
        path.write_bytes(b"{")
        cause = "MALFORMED_DOCUMENT"
    else:
        path.unlink()
        cause = "SESSION_UNREADABLE"
    with pytest.raises(AgentError, match=cause):
        session.discover(tmp_path, BUILD, mutation=False)


@pytest.mark.parametrize("mode", [stat.S_IFDIR, stat.S_IFREG])
def test_reparse_point_refused_even_with_normal_mode(mode):
    """Windows can report a reparse point without a symbolic link mode."""
    metadata = SimpleNamespace(
        st_mode=mode, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT
    )
    with pytest.raises(AgentError, match="INVALID_PATH"):
        session._require_plain(metadata, mode)


@pytest.mark.parametrize("mutation", [True, False])
def test_busy_heartbeat_can_be_read_again_before_any_effect(tmp_path, mutation):
    """A single busy heartbeat must not turn a completed effect into another dispatch."""
    make_session(tmp_path)
    read = session.read_object
    calls = []

    def busy(path):
        calls.append(path)
        if len(calls) == 1:
            raise PermissionError("busy")
        return read(path)

    with patch.object(session, "read_object", side_effect=busy):
        assert (
            session.discover(tmp_path, BUILD, mutation=mutation)[0].session == SESSION
        )
    assert len(calls) == 2


def test_new_journal_seen_on_second_inspection(tmp_path):
    """A retry revalidates every journal even when the heartbeat is readable again."""
    folder = make_session(tmp_path)

    def busy(path):
        (folder / "mutation-found.pending").touch()
        raise PermissionError("busy")

    with patch.object(session, "read_object", side_effect=busy):
        with pytest.raises(AgentError, match="PRIOR_MUTATION_UNRESOLVED"):
            session.discover(tmp_path, BUILD, mutation=True)


@pytest.mark.parametrize("diagnostic", [b'{"stage":"MANAGER"}', b"{"])
@pytest.mark.parametrize("mutation", [False, True])
def test_optional_panel_diagnostic_is_not_authority(tmp_path, mutation, diagnostic):
    """A local diagnostic cannot replace an identity or suppress a pending write."""
    folder = make_session(tmp_path, last_seq=3)
    (folder / "panel.json").write_bytes(diagnostic)
    identity, seq = session.discover(tmp_path, BUILD, mutation=mutation)
    assert (identity.session, seq) == (SESSION, 3)
    (folder / "mutation-old.pending").touch()
    with pytest.raises(AgentError, match="PRIOR_MUTATION_UNRESOLVED"):
        session.discover(tmp_path, BUILD, mutation=True)
