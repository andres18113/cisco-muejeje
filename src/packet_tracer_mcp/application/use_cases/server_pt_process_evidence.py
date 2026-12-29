"""Pure ownership and process-exit evidence rules for Server-PT campaigns."""

from __future__ import annotations

from collections.abc import Mapping

from ...domain.enterprise.models.service_qualification import (
    DiagnosticLifecycleObservation,
)
from ...domain.enterprise.services import process_windows, server_pt_process_exit
from ...domain.enterprise.services.process_windows import (
    DIALOG_WINDOW_CLASSES,
    BuildWindowSignature,
    WindowRole,
    launched_blank,
    title_names_file,
    window_signature_record,
)
from ...domain.enterprise.services.server_pt_process_exit import (
    FORCED_TERMINATION_MAX_GRACEFUL_WAIT_SECONDS,
    GRACEFUL_CLOSE_METHODS,
    RetirementProcessCensus,
    empty_exit_census,
    empty_retirement_mailbox,
    exit_was_forced,
    incarnation_ticks,
    packet_tracer_process_role,
)
from ..ports.packet_tracer_windows import (
    BLANK_DOCUMENT_TITLE,
    EXTENSION_LOG_WINDOW_TITLE,
    PT_WINDOW_SIGNATURES,
)
from .prepare_server_pt_commissioning import SERVER_PT_BUILD

#: Rules now owned by the domain stay importable here.
__all__ = [
    "BLANK_DOCUMENT_TITLE",
    "DIALOG_WINDOW_CLASSES",
    "EXTENSION_LOG_WINDOW_TITLE",
    "FORCED_TERMINATION_MAX_GRACEFUL_WAIT_SECONDS",
    "GRACEFUL_CLOSE_METHODS",
    "PT_WINDOW_SIGNATURES",
    "SERVER_PT_BUILD",
    "BuildWindowSignature",
    "RetirementProcessCensus",
    "WindowRole",
    "earlier_close_findings",
    "empty_exit_census",
    "empty_retirement_mailbox",
    "exit_evidence_findings",
    "exit_was_forced",
    "force_window_findings",
    "incarnation_ticks",
    "launch_evidence_findings",
    "launched_blank",
    "observed_process_findings",
    "packet_tracer_process_role",
    "select_document_window",
    "select_owned_save_prompt",
    "title_names_file",
    "window_signature_for_launch",
    "window_signature_record",
]


def launch_evidence_findings(
    launch: Mapping[str, object], process: DiagnosticLifecycleObservation
) -> tuple[str, ...]:
    """Bind the campaign's owned launch to the fresh OS process reading."""
    found: list[str] = []
    if (
        process.error
        or not process.process_id
        or not process.process_path
        or not process.process_incarnation
        or launch.get("pid") != process.process_id
        or launch.get("process_path") != process.process_path
        or launch.get("process_incarnation") != process.process_incarnation
    ):
        found.append("foreign_launch_identity")
    if (
        launch.get("created_by_campaign") is not True
        or launch.get("workspace_kind") != "disposable_declared"
        or launch.get("launch_method") != "Start-Process"
    ):
        found.append("campaign_creation_unproven")
    if SERVER_PT_BUILD not in (process.product_version, process.file_version):
        found.append("process_build_mismatch")
    return tuple(found)


def observed_process_findings(
    launch: Mapping[str, object], observed: object
) -> tuple[str, ...]:
    """Compare one fresh OS observation of the owned PID with its launch.

    `observed` carries `process_id`, `present`, `process_path`,
    `process_incarnation`, `command_line` and `error`. Any difference, and
    any unreadable or absent process, is a finding: the caller then performs
    no close or termination on that reading.

    The main window title is deliberately not compared. Packet Tracer with
    the extension shows two unowned top-level windows, and which one .NET
    calls "main" follows focus and enumeration order; document evidence comes
    from the window census (`select_document_window`) instead.
    """
    if getattr(observed, "error", ""):
        return ("process_unobservable",)
    if getattr(observed, "present", False) is not True:
        return ("process_absent",)
    found: list[str] = []
    if (
        getattr(observed, "process_id", None),
        getattr(observed, "process_path", None),
        getattr(observed, "process_incarnation", None),
    ) != (
        launch.get("pid"),
        launch.get("process_path"),
        launch.get("process_incarnation"),
    ):
        found.append("process_identity_changed")
    if getattr(observed, "command_line", None) != launch.get("observed_command_line"):
        found.append("process_command_line_changed")
    if not launched_blank(launch):
        found.append("launch_does_not_prove_blank_document")
    return tuple(found)


def _window_role(window: object, signature: BuildWindowSignature) -> str:
    """Classify one visible window; anything not positively known is doubt."""
    if getattr(window, "owner_handle", 0):
        return "owned"
    if getattr(window, "class_name", None) in DIALOG_WINDOW_CLASSES:
        return "dialog"
    if signature.document.matches(window):
        return "document"
    if signature.extension_log.matches(window):
        return "extension_log"
    return "unclassified"


def select_document_window(
    pid: int,
    census: object,
    *,
    signature: BuildWindowSignature | None,
    start_ticks: int | None = None,
) -> tuple[object | None, tuple[str, ...]]:
    """Select the one window a normal close may target, or name the doubt.

    `census` carries `process_id`, `windows`, `complete` and `error`; each
    window carries `handle`, `owner_pid`, `class_name`, `title`, `visible`,
    `enabled` and `owner_handle`. Only visible windows matter, whatever their
    order. Each one must be positively classified by the build's
    `signature`: exactly one enabled document window, at most one extension
    log window, and nothing else. A native dialog, an unclassified window or
    a visible owned window (possibly a modal prompt) is reported, never
    filtered out, and withholds any close. Without a signature nothing is
    selected. The selection is auxiliary: it never proves that no user
    document exists. With `start_ticks`, the census must also have been taken
    of the process created at that instant.
    """
    if getattr(census, "error", ""):
        return None, ("window_census_unobservable",)
    if start_ticks is not None and getattr(census, "process_start_ticks", None) != (
        start_ticks
    ):
        return None, ("window_census_process_changed",)
    windows = tuple(getattr(census, "windows", ()) or ())
    if getattr(census, "process_id", None) != pid or any(
        getattr(window, "owner_pid", None) != pid for window in windows
    ):
        return None, ("window_attribution_mismatch",)
    if getattr(census, "complete", False) is not True:
        return None, ("window_census_incomplete",)
    if signature is None:
        return None, ("document_signature_unestablished",)
    visible = [window for window in windows if window.visible is True]
    roles = [(window, _window_role(window, signature)) for window in visible]
    found: list[str] = []
    if any(role == "owned" for _, role in roles):
        found.append("modal_or_owned_window_visible")
    if any(role == "dialog" for _, role in roles):
        found.append("dialog_window_visible")
    unclassified = [window for window, role in roles if role == "unclassified"]
    if unclassified:
        found.append("unclassified_window_visible")
    if any(
        window.class_name in signature.document.class_names
        and (not window.title or title_names_file(window.title))
        for window in unclassified
    ):
        found.append("document_window_names_file_or_nothing")
    if sum(role == "extension_log" for _, role in roles) > 1:
        found.append("extension_window_ambiguous")
    documents = [window for window, role in roles if role == "document"]
    if not documents:
        found.append("document_window_absent")
    elif len(documents) > 1:
        found.append("document_window_ambiguous")
    elif documents[0].enabled is not True:
        found.append("document_window_disabled")
    if found:
        return None, tuple(found)
    return documents[0], ()


def select_owned_save_prompt(
    pid: int,
    census: object,
    *,
    document: object,
    signature: BuildWindowSignature | None,
    start_ticks: int,
) -> tuple[object | None, tuple[str, ...]]:
    """Select one exact save prompt owned by the identified disposable document.

    The actual prompt text and `No` button remain separate in-band UIA checks
    in the process helper immediately before invocation. A surprising window
    set is never answered.
    """
    if getattr(census, "error", "") or getattr(census, "complete", False) is not True:
        return None, ("save_prompt_window_census_unobservable",)
    if (
        getattr(census, "process_id", None) != pid
        or getattr(census, "process_start_ticks", None) != start_ticks
    ):
        return None, ("save_prompt_process_changed",)
    windows = tuple(getattr(census, "windows", ()) or ())
    if any(getattr(window, "owner_pid", None) != pid for window in windows):
        return None, ("save_prompt_window_attribution_mismatch",)
    if signature is None or not signature.document.matches(document):
        return None, ("save_prompt_document_identity_unestablished",)
    visible = [window for window in windows if window.visible is True]
    documents = [
        window
        for window in visible
        if window.handle == document.handle
        and window.identity_digest == document.identity_digest
        and signature.document.matches(window)
    ]
    if len(documents) != 1:
        return None, ("save_prompt_document_changed",)
    other = [window for window in visible if window.handle != document.handle]
    logs = [window for window in other if signature.extension_log.matches(window)]
    prompts = [
        window
        for window in other
        if window.owner_handle == document.handle
        and window.title == "Exit -- Cisco Packet Tracer"
        and bool(window.class_name)
        and window.enabled is True
    ]
    if len(logs) > 1 or len(prompts) != 1 or len(other) != len(logs) + 1:
        return None, ("save_prompt_window_set_unexpected",)
    return prompts[0], ()


def earlier_close_findings(
    attempts: tuple[Mapping[str, object], ...], *, interrupted: bool
) -> tuple[str, ...]:
    """Withhold a close unless every earlier command proves that it sent none.

    An interrupted command may have sent its close before it could record it.
    """
    if interrupted or any(
        attempt.get("requested") is not False or attempt.get("close_error")
        for attempt in attempts
    ):
        return ("earlier_close_sent_or_unknown",)
    return ()


def force_window_findings(
    pid: int,
    target: object,
    census: object,
    *,
    signature: BuildWindowSignature | None,
    start_ticks: int | None = None,
) -> tuple[str, ...]:
    """Name what, in the census after a failed close, withholds a force.

    The force needs the same document window the close targeted, with the
    same identity digest, and nothing modal, unclassified or ambiguous beside
    it. A document window that closed while the process stays alive is
    recorded, not forced.
    """
    selected, found = select_document_window(
        pid, census, signature=signature, start_ticks=start_ticks
    )
    if found:
        return tuple(
            "document_window_closed_process_alive"
            if item == "document_window_absent"
            else item
            for item in found
        )
    if (
        getattr(selected, "handle", None),
        getattr(selected, "identity_digest", None),
    ) != (getattr(target, "handle", None), getattr(target, "identity_digest", None)):
        return ("document_window_changed",)
    return ()


def window_signature_for_launch(
    launch: Mapping[str, object],
) -> BuildWindowSignature | None:
    """Return the signature of the build the launch record observed, or `None`."""
    return process_windows.window_signature_for_launch(launch, PT_WINDOW_SIGNATURES)


def exit_evidence_findings(
    launch: Mapping[str, object],
    close: Mapping[str, object],
    *,
    process_count: int | None,
    allow_forced: bool = False,
) -> tuple[str, ...]:
    """Require graceful request and actual exit of exactly the owned process.

    The qualified builds' window expectations identify the close target; a
    forced termination counts only where the caller's campaign allows it.
    """
    return server_pt_process_exit.exit_evidence_findings(
        launch,
        close,
        process_count=process_count,
        signatures=PT_WINDOW_SIGNATURES,
        allow_forced=allow_forced,
    )
