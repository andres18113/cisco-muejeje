"""Retain the serial pager readings behind a failed CP-SCALE repeat."""

import json
import re
from collections.abc import Callable

from ...application.use_cases.observe_serial_orientation import (
    SerialControllerObservation,
    SerialOrientationObserver,
    SerialOrientationResult,
)
from ...domain.enterprise.models.deployment import DeploymentManifest
from ...domain.models.plans import TopologyPlan
from ...infrastructure.execution.command_dispatch import (
    DispatchClassification,
    classify_echo,
    fresh_command_window,
    rendered_terminal_text,
)
from ...infrastructure.execution.serial_orientation_runtime import (
    PacketTracerSerialOrientationRuntime,
)


class _PagerFailureResult(SerialOrientationResult):
    """Supplement a refusal without changing any orientation decision."""

    pager_failures: list[dict[str, object]]


_CREDENTIAL = re.compile(
    r"password|passwd|secret|token|credential|authorization|community|private.key"
    r"|\b(?:username|key|authentication|login)\b",
    re.IGNORECASE,
)


def _sanitize(window: str) -> str:
    """Retain pager control characters while removing whole credential rows."""
    return "".join(
        "[redacted]\n"
        if _CREDENTIAL.search(line) or _CREDENTIAL.search(rendered_terminal_text(line))
        else line
        for line in window.splitlines(keepends=True)
    )


def _windows(replies: list[str], interface: str) -> list[str]:
    """Keep only the current command's echo and its anchored terminal windows."""
    before = None
    command = "show controllers " + interface
    windows = []
    for raw in replies:
        try:
            reply = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        if not isinstance(reply, dict):
            continue
        if reply.get("ok") is True and isinstance(reply.get("before"), str):
            before = reply["before"]
            windows.clear()
            continue
        output = reply.get("output")
        if not before or not isinstance(output, str):
            continue
        if output.startswith(before):
            window = output[len(before) :]
        else:
            delta = fresh_command_window(before, output)
            if not delta.fresh:
                continue
            window = delta.output
        if classify_echo(command, window)[0] is not DispatchClassification.DISPATCHED:
            continue
        if not windows or window != windows[-1]:
            windows.append(window)
    return [_sanitize(window) for window in windows]


class RecordingSerialObserver:
    """Pass through the registered serial reader, recording failed pagers only."""

    def __init__(self, send_and_wait: Callable[[str, float], str | None]) -> None:
        """Bind the recorder to one serial runtime and its existing channel."""
        self._send_and_wait = send_and_wait
        self._replies: list[str] = []
        self._failures: list[dict[str, object]] = []
        self._runtime = PacketTracerSerialOrientationRuntime(self._send)

    def _send(self, script: str, timeout: float) -> str | None:
        response = self._send_and_wait(script, timeout)
        if isinstance(response, str):
            self._replies.append(response)
        return response

    def observe_serial_controller(
        self, device_name: str, interface: str
    ) -> SerialControllerObservation:
        """Collect evidence after the bounded read, outside the pager wait."""
        try:
            result = self._runtime.observe_serial_controller(device_name, interface)
            if result.truncated and result.pagination == "failed":
                self._failures.append(
                    {
                        "device_name": device_name,
                        "interface": interface,
                        "pages_captured": result.pages_captured,
                        "windows": _windows(self._replies, interface),
                    }
                )
            return result
        finally:
            self._replies.clear()

    def observe(
        self, topology: TopologyPlan, manifest: DeploymentManifest
    ) -> SerialOrientationResult:
        """Keep verified results byte-compatible with the ordinary observer."""
        self._failures.clear()
        result = SerialOrientationObserver(self).observe(topology, manifest)
        if result.verified or not self._failures:
            return result
        return _PagerFailureResult(**result.model_dump(), pager_failures=self._failures)
