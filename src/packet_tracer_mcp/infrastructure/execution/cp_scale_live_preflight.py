"""Local environment readers for the CP-SCALE LIVE preflight."""

from __future__ import annotations

import json
import ntpath
import re
import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from ...application.ports.cp_scale_preflight import (
    CPScaleImportIsolationObservation,
    CPScaleProcessObservation,
    CPScaleRepositoryObservation,
)
from ...domain.enterprise.models.cp_scale_preflight import (
    CPScaleProcessRecord,
    CPScaleRuntimeEvidence,
)
from .import_isolation_preflight import (
    LEGACY_NAMESPACE,
    PRODUCTION_NAMESPACE,
    ImportIsolationPreflight,
)
from .source_preflight import GitOutput, GitSourceReader
from .windows_process_queries import PACKET_TRACER_WMI_QUERY, WMI_CREATION_TIME_UTC

CommandRunner = Callable[..., Any]


class PythonRuntimeEvidenceReader:
    """Read only the already-loaded process identity; never import a namespace."""

    def __init__(
        self,
        *,
        executable: Callable[[], str] = lambda: sys.executable,
        modules: Callable[[], Mapping[str, object]] = lambda: sys.modules,
    ) -> None:
        """Inject the executable and module-table readers, defaulting to this process."""
        self._executable = executable
        self._modules = modules

    def read(self) -> CPScaleRuntimeEvidence:
        """Return the loaded namespaces and package file without importing anything."""
        modules = self._modules()
        loaded = tuple(
            name for name in (PRODUCTION_NAMESPACE, LEGACY_NAMESPACE) if name in modules
        )
        production = modules.get(PRODUCTION_NAMESPACE)
        package_file = getattr(production, "__file__", "") if production else ""
        return CPScaleRuntimeEvidence(
            python_executable=str(self._executable() or ""),
            package_file=str(package_file or ""),
            loaded_namespaces=loaded,
        )


class PacketTracerImportIsolationReader:
    """Run the import-isolation preflight for a declared governed root."""

    def __init__(
        self,
        *,
        factory: Callable[[Path], ImportIsolationPreflight] = ImportIsolationPreflight,
    ) -> None:
        """Inject the preflight factory, defaulting to `ImportIsolationPreflight`."""
        self._factory = factory

    def read(self, governed_root: Path) -> CPScaleImportIsolationObservation:
        """Return the isolation observation for `governed_root`, rendering any refusal."""
        result = self._factory(governed_root).ensure_isolated()
        return CPScaleImportIsolationObservation(
            isolated=result.isolated,
            isolation_state=result.state.value,
            detail=result.detail,
            error="" if result.isolated else result.render(),
        )


class GitCPScaleRepositoryReader:
    """Read branch, cleanliness, pushed HEAD and source tree without mutation."""

    def __init__(self, *, git_output: GitOutput | None = None) -> None:
        """Inject the Git output runner used by the source reader."""
        self._reader = GitSourceReader(git_output=git_output)

    def read(self, governed_root: Path) -> CPScaleRepositoryObservation:
        """Return the repository identity and cleanliness under `governed_root`."""
        observed = self._reader.read(governed_root)
        return CPScaleRepositoryObservation(
            branch=observed.branch,
            upstream=observed.upstream,
            head=observed.head,
            upstream_head=observed.upstream_head,
            source_tree=observed.source_tree,
            dirty=observed.dirty,
            error=observed.error,
            dirty_error=observed.dirty_error,
            upstream_head_error=observed.upstream_head_error,
            source_tree_error=observed.source_tree_error,
        )


class PowerShellPacketTracerProcessReader:
    """Enumerate Packet Tracer processes and retain exact version/path evidence."""

    _HELPER_ARGUMENT = re.compile(r"(?:^|\s)--progress-bar-server(?:\s|$)")
    _COMMAND = (
        "$ErrorActionPreference = 'Stop'; "
        f"{PACKET_TRACER_WMI_QUERY} | ForEach-Object {{ "
        "$item=$_; $process=Get-Process -Id $item.ProcessId -ErrorAction Stop; "
        f"$created = {WMI_CREATION_TIME_UTC}; "
        "if ([Math]::Abs($created.Ticks - $process.StartTime.ToUniversalTime().Ticks) -ge 10) { "
        "throw 'Process changed during inspection' }; "
        "[PSCustomObject]@{ ProcessName=$process.ProcessName; Id=$process.Id; "
        "ParentProcessId=$item.ParentProcessId; CommandLine=$item.CommandLine; "
        "MainWindowHandle=$process.MainWindowHandle; "
        "ProductVersion=$process.MainModule.FileVersionInfo.ProductVersion; "
        "FileVersion=$process.MainModule.FileVersionInfo.FileVersion; "
        "Path=$process.MainModule.FileName } } | ConvertTo-Json -Compress"
    )

    def __init__(
        self,
        *,
        run_command: CommandRunner = subprocess.run,
        timeout_seconds: float | None = None,
    ) -> None:
        """Inject the command runner and an optional finite observation bound.

        `timeout_seconds` defaults to `None`, which is the unbounded wait every
        existing CP-scale caller already performs. A caller that reads this
        pairing inside a time-bounded phase passes a finite value; the timeout
        terminates the owned PowerShell helper and nothing else.
        """
        self._run_command = run_command
        self._timeout_seconds = timeout_seconds

    def read(
        self, *, timeout_seconds: float | None = None
    ) -> CPScaleProcessObservation:
        """Return every process within the configured and per-call bounds."""
        try:
            extra: dict[str, float] = {}
            effective = self._timeout_seconds
            if timeout_seconds is not None:
                requested = max(0.0, float(timeout_seconds))
                effective = (
                    requested if effective is None else min(float(effective), requested)
                )
            if effective is not None:
                extra["timeout"] = effective
            completed = self._run_command(
                ["powershell.exe", "-NoProfile", "-Command", self._COMMAND],
                check=True,
                capture_output=True,
                text=True,
                **extra,
            )
            if str(getattr(completed, "stderr", "") or "").strip():
                raise ValueError("Windows process query reported an error.")
            raw = completed.stdout.strip()
            if not raw:
                return CPScaleProcessObservation()
            parsed = json.loads(raw)
            rows = parsed if isinstance(parsed, list) else [parsed]
            if not all(isinstance(item, dict) for item in rows):
                raise ValueError("Packet Tracer process output is not an object list.")
            return CPScaleProcessObservation(
                processes=tuple(
                    _process_record(item) for item in self._receiver_rows(rows)
                ),
            )
        except Exception as exc:
            return CPScaleProcessObservation(
                error=(
                    "Packet Tracer process inspection failed: "
                    f"{type(exc).__name__}: {exc}"
                ),
            )

    @classmethod
    def _receiver_rows(cls, rows: list[dict[str, object]]) -> list[dict[str, object]]:
        """Collapse only one exact primary/progress-helper runtime cohort."""
        if (
            len(rows) == 1
            and "ParentProcessId" not in rows[0]
            and "CommandLine" not in rows[0]
        ):
            # Preserve the injected single-row reader contract used before the
            # production command gained cohort fields. The real command always
            # emits both keys, including explicit nulls that fail validation.
            _process_record(rows[0])
            return rows
        commands: list[str] = []
        for item in rows:
            # A row that is excluded from receiver authority still belongs to
            # the observed process cohort, so its complete identity must be
            # validated rather than silently hidden by helper classification.
            _process_record(item)
            _required_int(item.get("ParentProcessId"), "ParentProcessId")
            commands.append(_required_string(item.get("CommandLine"), "CommandLine"))
        helpers = [
            item
            for item, command in zip(rows, commands, strict=True)
            if cls._HELPER_ARGUMENT.search(command)
        ]
        primary = [item for item in rows if item not in helpers]
        if not primary:
            raise ValueError("Packet Tracer process cohort has no primary receiver.")
        if len(primary) > 1:
            if helpers:
                raise ValueError(
                    "Packet Tracer process cohort has multiple primaries and helpers."
                )
            return primary
        if len(helpers) > 1:
            raise ValueError("Packet Tracer process cohort has multiple helpers.")
        if not helpers:
            return primary
        owner = primary[0]
        helper = helpers[0]
        if helper.get("ParentProcessId") != owner.get("Id") or ntpath.normcase(
            ntpath.normpath(_required_string(helper["Path"], "Path"))
        ) != ntpath.normcase(ntpath.normpath(_required_string(owner["Path"], "Path"))):
            raise ValueError(
                "Packet Tracer process cohort helper is not owned by the primary."
            )
        return primary


def _process_record(row: Mapping[str, object]) -> CPScaleProcessRecord:
    return CPScaleProcessRecord(
        pid=_required_int(row.get("Id"), "Id"),
        name=_required_string(row.get("ProcessName"), "ProcessName"),
        main_window_handle=_required_int(
            row.get("MainWindowHandle"),
            "MainWindowHandle",
        ),
        product_version=_optional_string(
            row.get("ProductVersion"),
            "ProductVersion",
        ),
        file_version=_optional_string(row.get("FileVersion"), "FileVersion"),
        executable_path=_required_string(row.get("Path"), "Path"),
    )


def _required_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an integer; got {value!r}.")
    return value


def _required_string(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string; got {value!r}.")
    return value


def _optional_string(value: object, field: str) -> str:
    if value is None:
        return ""
    return _required_string(value, field)
