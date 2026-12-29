"""Run one approved public mail job or look up its witnessed result with the MCP SDK."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any, Never

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

_PLAN = "pt_plan_mail_exchange"
_RUN = "pt_run_mail_exchange"
_STATUS = "pt_mail_exchange_status"
# Profile, PC count and planned directed messages in the public examples.
_PROFILES = {
    "pair": (2, 2),
    "dhcp3": (3, 6),
    "vlan6": (6, 30),
    "sites9": (9, 18),
    "lan20": (20, 20),
}
_POLL_SECONDS = 4
_MAX_POLLS = 1200  # Longer than the largest host allowance, including release.
_SENSITIVE = re.compile(
    r"password|passwd|passphrase|credential|secret|token|apikey|privatekey|authorization"
)


def _require(condition: object) -> None:
    if not condition:
        raise ValueError("Invalid public mail request or response.")


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        # argparse normally echoes rejected arguments, including unknown options.
        raise ValueError("Invalid mail example arguments.")


def _arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = _Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--windows-root", required=True)
    parser.add_argument("--windows-git", default="")
    parser.add_argument("--source", required=True)
    parser.add_argument("--inventory", required=True)
    parser.add_argument("--job", required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--approve", choices=_PROFILES, help="Start this job once.")
    group.add_argument(
        "--status-only", choices=_PROFILES, help="Only consult the stored result."
    )
    parser.add_argument(
        "--output", type=Path, help="New JSON file for the final tool result."
    )
    raw = list(sys.argv[1:] if argv is None else argv)
    flags = [word.partition("=")[0] for word in raw if word.startswith("--")]
    _require(len(set(flags)) == len(flags))
    args = parser.parse_args(raw)
    _require(
        args.windows_root
        and re.fullmatch("[a-f0-9]{40}", args.source)
        and re.fullmatch("[a-f0-9]{64}", args.inventory)
        and re.fullmatch("[a-f0-9]{32}", args.job)
    )
    if args.output is not None:
        _require(args.output.parent.is_dir() and not os.path.lexists(args.output))
    return args


def _launch(args: argparse.Namespace, *, read_only: bool) -> list[str]:
    return [
        "--windows-root",
        args.windows_root,
        "--windows-git",
        args.windows_git,
        "--source",
        args.source,
        "--inventory",
        args.inventory,
        "--job",
        args.job,
        "--status-only" if read_only else "--approve",
        args.approve or args.status_only,
    ]


@asynccontextmanager
async def _session(flags: Sequence[str]) -> AsyncIterator[ClientSession]:
    # Preserve WSL interop and the independent witness root alongside the SDK's
    # default environment. Never forward the caller's entire environment.
    params = StdioServerParameters(
        command=sys.executable,
        args=["-I", "-B", "-m", "packet_tracer_mcp.adapters.cli.mail_lab", *flags],
        env={
            key: os.environ[key]
            for key in ("WSL_INTEROP", "WSL_DISTRO_NAME", "XDG_STATE_HOME")
            if key in os.environ
        },
    )
    with open(os.devnull, "w", encoding="utf-8") as quiet:
        async with (
            stdio_client(params, errlog=quiet) as streams,
            ClientSession(
                streams[0], streams[1], read_timeout_seconds=timedelta(seconds=180)
            ) as sdk,
        ):
            await sdk.initialize()
            names = [tool.name for tool in (await sdk.list_tools()).tools]
            _require(all(names.count(name) == 1 for name in (_PLAN, _RUN, _STATUS)))
            yield sdk


def _object(items: list[tuple[str, Any]]) -> dict[str, Any]:
    # Apply this check recursively before printing or persisting any result.
    value: dict[str, Any] = {}
    for key, item in items:
        name = re.sub("[^a-z0-9]", "", key.lower())
        _require(key not in value and not _SENSITIVE.search(name))
        _require(
            name not in {"body", "rawbody", "command", "commands", "script", "path"}
        )
        value[key] = item
    return value


def _canonical(data: dict[str, Any]) -> bytes:
    return json.dumps(
        data, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode("ascii")


async def _call(sdk: ClientSession, name: str, **arguments: Any) -> dict[str, Any]:
    answer = await sdk.call_tool(name, arguments)
    _require(answer.isError is False and len(answer.content) == 1)
    block = answer.content[0]
    if block.type != "text":
        raise ValueError("Expected one text result.")
    _require(answer.structuredContent in (None, {"result": block.text}))
    data = json.loads(block.text, object_pairs_hook=_object)
    _require(isinstance(data, dict))
    return data


async def _start(sdk: ClientSession, job: str, profile: str) -> bool:
    pcs, messages = _PROFILES[profile]
    representative = pcs in (9, 20)
    plan = await _call(sdk, _PLAN, pcs=pcs, representative=representative)
    _require(
        plan.get("status") == "PLANNED"
        and plan.get("pcs") == pcs
        and plan.get("messages") == messages
        and plan.get("mode") == ("representative" if representative else "all_pairs")
        and isinstance(plan.get("profiles"), list)
        and profile in plan["profiles"]
    )
    # This is the only start call. A lost reply never authorizes a retry.
    try:
        started = await _call(sdk, _RUN, job=job, profile=profile)
    except Exception:
        # The host may be working. Keep its connection for read-only reconciliation.
        return False
    _require(started.get("status") != "REFUSED")
    return started == {"status": "STARTED", "job": job, "profile": profile}


async def _status(sdk: ClientSession, args: argparse.Namespace) -> dict[str, Any]:
    profile = args.approve or args.status_only
    result = await _call(sdk, _STATUS, job=args.job)
    _require(result.get("job") == args.job)
    status = result.get("status")
    if status in ("VERIFIED", "STOPPED"):
        _require(
            result.get("profile") == profile
            and result.get("source") == args.source
            and result.get("inventory") == args.inventory
            and result.get("planned") == _PROFILES[profile][1]
            and re.fullmatch("[a-f0-9]{40}", result.get("tree", ""))
            and re.fullmatch("[a-f0-9]{64}", result.get("approval", ""))
            and re.fullmatch("[a-f0-9]{64}", result.get("witness", ""))
        )
    else:
        _require(status in ("RUNNING", "INTERRUPTED", "UNAVAILABLE"))
    return result


async def _exchange(args: argparse.Namespace) -> dict[str, Any]:
    first = None
    acknowledged = True
    if args.approve:
        async with _session(_launch(args, read_only=False)) as sdk:
            acknowledged = await _start(sdk, args.job, args.approve)
            stage = None
            for _ in range(_MAX_POLLS):
                first = await _status(sdk, args)
                if first["status"] != "RUNNING":
                    break
                current = first.get("stage", "")
                _require(re.fullmatch("[a-zA-Z0-9_.-]{1,80}", current))
                if stage != current:
                    stage = current
                    print(stage, flush=True)
                await asyncio.sleep(_POLL_SECONDS)
            else:
                raise TimeoutError("Polling limit reached.")
    # A fresh SDK connection has no execution grant, even after an approved run.
    async with _session(_launch(args, read_only=True)) as reader:
        final = await _status(reader, args)
    _require(final["status"] != "RUNNING")
    if first is not None:
        _require(_canonical(first) == _canonical(final) and acknowledged)
    return final


def main(argv: Sequence[str] | None = None) -> int:
    """Return zero only for a verified result. Never relay exception details."""
    try:
        args = _arguments(argv)
        final = asyncio.run(_exchange(args))
        if args.output is not None:
            data = _canonical(final) + b"\n"
            fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
        print(args.approve or args.status_only, final["status"], flush=True)
        return 0 if final["status"] == "VERIFIED" else 1
    except (Exception, KeyboardInterrupt):
        print(
            "Mail result unavailable. Use --status-only for an existing job.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
