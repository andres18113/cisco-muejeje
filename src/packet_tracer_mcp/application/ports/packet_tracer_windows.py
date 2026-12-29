"""The windows each qualified Packet Tracer build is expected to show.

Live selection and recorded exit evidence are held to the same expectations.
"""

from __future__ import annotations

from collections.abc import Mapping

from ...domain.enterprise.services.process_windows import (
    BuildWindowSignature,
    WindowRole,
)

#: The Script Engine extension's own window. On 9.0.1.0858 it is a second
#: visible, unowned top-level window of the Packet Tracer process (FASTLOOP
#: episode 1). It is never a close target and never evidence about a document.
EXTENSION_LOG_WINDOW_TITLE = "Logs - MCP BUILDER"
#: The title Packet Tracer 9.0.1.0858 gives its unnamed document window.
BLANK_DOCUMENT_TITLE = "Cisco Packet Tracer"
#: The one Qt 6.8.7 class that 9.0.1.0858's document and extension log were
#: observed to have. Another class Qt could register for a top-level window
#: is not evidence that this build shows it, so it stays unclassified.
_QT_687_OBSERVED_CLASSES = frozenset({"Qt687QWindowIcon"})
#: The one build whose window listing was recorded.
OBSERVED_WINDOW_BUILD = "9.0.1.0858"
#: Only builds whose windows are known are listed. Another build selects
#: nothing until its own signature is established.
PT_WINDOW_SIGNATURES: Mapping[str, BuildWindowSignature] = {
    OBSERVED_WINDOW_BUILD: BuildWindowSignature(
        build=OBSERVED_WINDOW_BUILD,
        document=WindowRole(_QT_687_OBSERVED_CLASSES, BLANK_DOCUMENT_TITLE),
        extension_log=WindowRole(_QT_687_OBSERVED_CLASSES, EXTENSION_LOG_WINDOW_TITLE),
        basis=(
            "titles observed on 9.0.1.0858 (FASTLOOP episode 1 window listing; "
            "UIA inventory 2026-09-15: PtApp.CAppWindowBase, Qt class CAppWindow, "
            "named Cisco Packet Tracer); class Qt687QWindowIcon observed for "
            "both roles in the three Addendum 03 lifecycle censuses of "
            "2026-09-24; no other Qt class is qualified"
        ),
    ),
}
