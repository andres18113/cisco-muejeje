"""Identify an application's document window from recorded observations."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

#: Title fragments that name a Packet Tracer document on disk.
_DOCUMENT_MARKERS = (".pkt", ".pka", ".pkz", ".pksz", "\\", "/")


@dataclass(frozen=True)
class WindowRole:
    """One top-level window role: the classes it may have and its exact title."""

    class_names: frozenset[str]
    title: str

    def matches(self, window: object) -> bool:
        """Whether one observed window has this role's class and title."""
        return (
            getattr(window, "class_name", None) in self.class_names
            and getattr(window, "title", None) == self.title
        )


@dataclass(frozen=True)
class BuildWindowSignature:
    """The windows one Packet Tracer build is known to show, and why.

    A window is the document only when it matches `document`; a window that
    matches neither role is unclassified, and withholds every effect. The
    title is one conjunct among class, owner, visibility, enablement and the
    process, never a selection by itself.
    """

    build: str
    document: WindowRole
    extension_log: WindowRole
    basis: str


#: Win32's own dialog class. Such a window is never a document.
DIALOG_WINDOW_CLASSES = frozenset({"#32770"})


def window_signature_for_launch(
    launch: Mapping[str, object],
    signatures: Mapping[str, BuildWindowSignature],
) -> BuildWindowSignature | None:
    """Return the signature of the build the launch record observed, or `None`.

    The build is what the operating system reported for the launched image
    (`observed_product_version`, `observed_file_version`). A launch without
    it, or with two readings naming different known builds, has none.
    """
    found = {
        signatures[value]
        for value in (
            launch.get("observed_product_version"),
            launch.get("observed_file_version"),
        )
        if isinstance(value, str) and value in signatures
    }
    return found.pop() if len(found) == 1 else None


def window_signature_record(signature: BuildWindowSignature) -> dict[str, object]:
    """One signature as evidence: how the document role was identified."""
    return {
        "build": signature.build,
        "document_classes": sorted(signature.document.class_names),
        "document_title": signature.document.title,
        "extension_log_classes": sorted(signature.extension_log.class_names),
        "extension_log_title": signature.extension_log.title,
        "dialog_classes": sorted(DIALOG_WINDOW_CLASSES),
        "basis": signature.basis,
    }


def title_names_file(title: str) -> bool:
    """Whether a window title names a Packet Tracer document or a path."""
    return any(marker in title.casefold() for marker in _DOCUMENT_MARKERS)


def launched_blank(launch: Mapping[str, object]) -> bool:
    """Whether the launch record proves a new, unnamed document at start.

    It reads only what the CLI itself observed from the operating system when
    it recorded the launch (`observed_command_line`, `observed_main_window_
    title`), never what a capture claimed. The process must have been started
    with no argument besides its own executable, so the launch opened no
    document, and its main window title must be non-empty and name no file.
    """
    title = launch.get("observed_main_window_title")
    command = launch.get("observed_command_line")
    path = launch.get("process_path")
    if not (
        isinstance(title, str)
        and title
        and isinstance(command, str)
        and isinstance(path, str)
        and path
    ):
        return False
    if any(marker in title.casefold() for marker in _DOCUMENT_MARKERS):
        return False
    return command.strip() in {path, f'"{path}"'}
