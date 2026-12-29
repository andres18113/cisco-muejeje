"""Exercise the public SDK example without authorizing any native process."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from mcp.types import CallToolResult, TextContent

from scripts import mail_flow_example as example

JOB = "a" * 32
SOURCE = "b" * 40
INVENTORY = "c" * 64
BASE = [
    "--windows-root",
    "/mnt/example/checkout",
    "--windows-git",
    "C:/Example Git/cmd",
    "--source",
    SOURCE,
    "--inventory",
    INVENTORY,
    "--job",
    JOB,
]
PLAN = "pt_plan_mail_exchange"
RUN = "pt_run_mail_exchange"
STATUS = "pt_mail_exchange_status"
CASES = [
    ("pair", 2, False, 2),
    ("dhcp3", 3, False, 6),
    ("vlan6", 6, False, 30),
    ("sites9", 9, True, 18),
    ("lan20", 20, True, 20),
]


def test_official_stdio_server_exposes_planning_without_any_native_grant():
    """Use the installed SDK and actual server process without a Windows root."""

    async def probe():
        async with example._session([]) as client:
            for profile, pcs, representative, messages in CASES:
                plan = await example._call(
                    client, PLAN, pcs=pcs, representative=representative
                )
                assert plan["status"] == "PLANNED" and plan["messages"] == messages
                assert profile in plan["profiles"]
            for pcs in (4, 9, 20, 54, 100, 200, 1_000):
                plan = await example._call(client, PLAN, pcs=pcs)
                assert plan["status"] == "PLANNED"
                assert plan["all_pairs"] == plan["messages"] == pcs * (pcs - 1)
                assert plan["profiles"] == []
            for name, fields in [
                (RUN, {"job": JOB, "profile": "pair"}),
                (STATUS, {"job": JOB}),
            ]:
                assert await example._call(client, name, **fields) == {
                    "status": "REFUSED",
                    "reason": "no_approval",
                }

    asyncio.run(probe())


def _result(profile, count):
    return {
        "status": "VERIFIED",
        "job": JOB,
        "source": SOURCE,
        "profile": profile,
        "tree": "d" * 40,
        "approval": "e" * 64,
        "inventory": INVENTORY,
        "witness": "f" * 64,
        "planned": count,
        "events": 42,
        "outcome": {
            "messages": [{"index": i, "body_sha256": "0" * 64} for i in range(count)]
        },
    }


def _reply(value):
    text = json.dumps(value)
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structuredContent={"result": text},
    )


@pytest.fixture
def sdk(monkeypatch):
    """Replace both process and SDK boundaries before supplying synthetic flags."""
    state = SimpleNamespace(
        servers=[],
        calls=[],
        sleeps=[],
        tools=[PLAN, RUN, STATUS],
        live=0,
        plan={},
        start=None,
        final=_result("pair", 2),
        restarted=None,
        stages=["pending", "pending", "send_1_of_2"],
        fault=None,
    )

    @asynccontextmanager
    async def transport(params, *, errlog):
        assert state.live == 0
        state.live += 1
        state.servers.append(params)
        try:
            yield (len(state.servers), None)
        finally:
            state.live -= 1

    @asynccontextmanager
    async def session(number, _writer, *, read_timeout_seconds):
        async def initialize():
            state.calls.append((number, "initialize", {}))

        async def list_tools():
            state.calls.append((number, "discover", {}))
            return SimpleNamespace(
                tools=[SimpleNamespace(name=name) for name in state.tools]
            )

        async def call_tool(name, fields):
            state.calls.append((number, name, fields))
            if name == PLAN:
                profile, pcs, representative, count = next(
                    c for c in CASES if c[1] == fields["pcs"]
                )
                data = {
                    "status": "PLANNED",
                    "pcs": pcs,
                    "messages": count,
                    "profiles": [profile],
                    "mode": "representative" if representative else "all_pairs",
                    **state.plan,
                }
            elif name == RUN:
                if isinstance(state.start, BaseException):
                    raise state.start
                data = state.start or {"status": "STARTED", **fields}
            else:
                assert name == STATUS
                if "--approve" in state.servers[-1].args and state.stages:
                    data = {
                        "job": JOB,
                        "status": "RUNNING",
                        "stage": state.stages.pop(0),
                    }
                else:
                    data = (
                        state.restarted
                        if number == 2 and state.restarted is not None
                        else state.final
                    )
            if state.fault:
                return state.fault(name, data)
            return _reply(data)

        yield SimpleNamespace(
            initialize=initialize, list_tools=list_tools, call_tool=call_tool
        )

    async def wait(seconds):
        state.sleeps.append(seconds)

    monkeypatch.setattr(example, "stdio_client", transport)
    monkeypatch.setattr(example, "ClientSession", session)
    monkeypatch.setattr(example.asyncio, "sleep", wait)
    monkeypatch.setenv("XDG_STATE_HOME", "/test/witness")
    monkeypatch.setenv("WSL_INTEROP", "/test/interop")
    monkeypatch.setenv("PT_MCP_BRIDGE_TOKEN", "sensitive-example")
    return state


@pytest.mark.parametrize(("profile", "pcs", "representative", "count"), CASES)
def test_reopen_each_job_read_only_and_persist_only_matching_final_json(
    sdk, tmp_path, capsys, profile, pcs, representative, count
):
    """An explicit restart cannot inherit start permission or dispatch a second job."""
    output = tmp_path / "final.json"
    sdk.final = _result(profile, count)
    sdk.restarted = dict(reversed(list(sdk.final.items())))
    assert example.main([*BASE, "--approve", profile, "--output", str(output)]) == 0
    assert sdk.live == 0 and len(sdk.servers) == 2
    for params, mode in zip(sdk.servers, ("--approve", "--status-only"), strict=True):
        assert params.command == sys.executable
        assert params.args == [
            "-I",
            "-B",
            "-m",
            "packet_tracer_mcp.adapters.cli.mail_lab",
            *BASE,
            mode,
            profile,
        ]
        assert params.env["WSL_INTEROP"] == "/test/interop"
        assert params.env["XDG_STATE_HOME"] == "/test/witness"
        assert "PT_MCP_BRIDGE_TOKEN" not in params.env
    assert sdk.calls == [
        (1, "initialize", {}),
        (1, "discover", {}),
        (1, PLAN, {"pcs": pcs, "representative": representative}),
        (1, RUN, {"job": JOB, "profile": profile}),
        *[(1, STATUS, {"job": JOB})] * 4,
        (2, "initialize", {}),
        (2, "discover", {}),
        (2, STATUS, {"job": JOB}),
    ]
    assert sdk.sleeps == [4, 4, 4]
    assert json.loads(output.read_text()) == sdk.final
    if os.name == "posix":
        assert output.stat().st_mode & 0o077 == 0
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        "pending",
        "send_1_of_2",
        profile + " VERIFIED",
    ]
    assert not captured.err


@pytest.mark.parametrize(
    "status", ["VERIFIED", "STOPPED", "INTERRUPTED", "UNAVAILABLE"]
)
def test_status_only_never_plans_starts_or_polls(sdk, status):
    """A lookup is a single public observation, including nonverified results."""
    sdk.final["status"] = status
    assert example.main([*BASE, "--status-only", "pair"]) == int(status != "VERIFIED")
    assert len(sdk.servers) == 1 and "--approve" not in sdk.servers[0].args
    assert [name for _, name, _ in sdk.calls] == ["initialize", "discover", STATUS]
    assert not sdk.sleeps


@pytest.mark.parametrize(
    "fault",
    [
        "job",
        "profile",
        "source",
        "inventory",
        "planned",
        "tree",
        "approval",
        "witness",
        "restart",
        "secret",
        "body",
        "stage",
    ],
)
def test_do_not_disclose_or_save_unbound_inconsistent_or_sensitive_results(
    sdk, tmp_path, capsys, fault
):
    """No error detail, mismatched witness or nested secret belongs in the export."""
    target = tmp_path / "result"
    marker = "sensitive-example"
    if fault == "restart":
        sdk.restarted = {**sdk.final, "events": sdk.final["events"] + 1}
    elif fault in ("secret", "body"):
        sdk.final["outcome"]["messages"][0][
            "access_TOKEN" if fault == "secret" else "body"
        ] = marker
    elif fault == "stage":
        sdk.stages = ["bad\n" + marker]
    else:
        sdk.final[fault] = marker
    assert example.main([*BASE, "--approve", "pair", "--output", str(target)]) == 1
    assert not target.exists()
    output = capsys.readouterr()
    assert marker not in output.out + output.err
    assert sum(name == RUN for _, name, _ in sdk.calls) == 1


@pytest.mark.parametrize(
    "fault", ["tools", "plan", "rejected", "lost", "tool_error", "ambiguous"]
)
def test_refusals_and_lost_start_are_never_retried(sdk, capsys, fault):
    """An ambiguous answer cannot grant a second start."""
    if fault == "tools":
        sdk.tools.remove(STATUS)
    elif fault == "plan":
        sdk.plan["messages"] = 0
    elif fault == "rejected":
        sdk.start = {"status": "REFUSED", "reason": "sensitive-example"}
    elif fault == "lost":
        sdk.start = TimeoutError("sensitive-example")
    else:

        def malformed(name, data):
            answer = _reply(data)
            if name == RUN:
                if fault == "tool_error":
                    answer.isError = True
                else:
                    answer.content.append(
                        TextContent(type="text", text="sensitive-example")
                    )
            return answer

        sdk.fault = malformed
    assert example.main([*BASE, "--approve", "pair"]) == 1
    assert sum(name == RUN for _, name, _ in sdk.calls) == int(
        fault not in ("tools", "plan")
    )
    output = capsys.readouterr()
    assert "sensitive-example" not in output.out + output.err


def test_exclusive_export_and_invalid_flags_are_refused_before_start(
    sdk, tmp_path, capsys
):
    """Protect existing files and avoid echoing invalid input or invoking the host."""
    output = tmp_path / "existing"
    output.write_text("keep")
    assert example.main([*BASE, "--approve", "pair", "--output", str(output)]) == 1
    assert output.read_text() == "keep"
    assert example.main([*BASE, "--approve", "pair", "--status-only", "pair"]) == 1
    assert example.main([*BASE, "--approve", "sensitive-example"]) == 1
    assert example.main([*BASE[:-1], "sensitive-example", "--approve", "pair"]) == 1
    assert not sdk.calls and not sdk.servers
    captured = capsys.readouterr()
    assert "sensitive-example" not in captured.out + captured.err


def test_ambiguous_start_only_reconciles_read_only(sdk, tmp_path):
    """A response failure keeps status available but never certifies the missed start."""
    sdk.start = TimeoutError("lost")
    output = tmp_path / "ambiguous"
    assert example.main([*BASE, "--approve", "pair", "--output", str(output)]) == 1
    assert not output.exists()
    assert [(i, name) for i, name, _ in sdk.calls if name in (RUN, STATUS)] == [
        (1, RUN),
        (1, STATUS),
        (1, STATUS),
        (1, STATUS),
        (1, STATUS),
        (2, STATUS),
    ]


def test_duplicate_job_arguments_are_ambiguous(sdk):
    """An approval can name exactly one job."""
    assert example.main([*BASE, "--job=" + JOB, "--approve", "pair"]) == 1
    assert not sdk.calls


def test_export_created_during_the_run_stays_untouched(sdk, tmp_path):
    """The no-clobber check must still hold at the actual open."""
    output = tmp_path / "race"

    def create_before_export(name, data):
        if name == STATUS and len(sdk.servers) == 2:
            output.write_text("existing")
        return _reply(data)

    sdk.fault = create_before_export
    assert example.main([*BASE, "--approve", "pair", "--output", str(output)]) == 1
    assert output.read_text() == "existing"
