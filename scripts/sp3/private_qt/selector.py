"""Run only the approved helper and validate its response."""

import math
import os
import re
import time
from collections.abc import Callable
from pathlib import Path

from packet_tracer_mcp.infrastructure.execution.mail_lab.qt import (
    private_contract as contract,
)

from ..view_observer import _SHELL
from . import recipient


def probe(
    *,
    exchange: Callable[[str, str], dict],
    pid: int,
    ticks: int,
    document: int,
    log_handle: int,
    deadline: float,
    cancelled: Callable[[], bool],
) -> dict:
    """Observe a fresh pair in an already reserved and guarded private lab.

    The supervisor owns launch, namespace, document and inventory checks.
    Its authenticated exchange must recheck those guards before dispatch.
    Restored covers worker effects only. A refusal before handoff has none.
    Exceptions after handoff leave the operation and release unknown.
    """
    if (
        any(type(i) is not int or i <= 0 for i in (pid, ticks, document, log_handle))
        or document == log_handle
        or not re.fullmatch("SP3D[0-9a-f]{32}", os.environ.get("SP3_DESK", ""))
        or type(deadline) not in (float, int)
        or not math.isfinite(deadline)
        or time.monotonic() >= deadline
        or cancelled()
    ):
        return {"Status": "BLOCKED", "Reason": "precondition", "Restored": True}
    context = contract.context(exchange("context", contract.CONTEXT), pid)
    if context["status"] != "VERIFIED" or cancelled() or time.monotonic() >= deadline:
        return {"Status": "INCONCLUSIVE", "Reason": "context", "Restored": True}
    if recipient.read(exchange, "before") != "absent":
        return {"Status": "INCONCLUSIVE", "Reason": "baseline", "Restored": True}
    raw, state = recipient.run(
        [
            str(_SHELL),
            "-NoProfile",
            "-NonInteractive",
            "-Mta",
            "-File",
            str(Path(__file__).resolve().with_name("Workspace.ps1")),
            "-ProcessId",
            str(pid),
            "-StartTicks",
            str(ticks),
            "-Document",
            str(document),
            "-LogHandle",
            str(log_handle),
        ],
        exchange,
        cancelled,
        deadline,
    )
    reading = contract.decode_recipient(raw, state)
    if "Click" not in reading:
        raise ValueError("wrong worker")
    return reading
