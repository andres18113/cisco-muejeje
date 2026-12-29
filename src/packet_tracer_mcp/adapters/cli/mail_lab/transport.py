"""Use the product HTTP bridge for one bounded job, including SP-2 and mail."""

from __future__ import annotations

import re
import time

from packet_tracer_mcp.application.use_cases.mail_flow import require
from packet_tracer_mcp.infrastructure.execution.bridge_token import token_path
from packet_tracer_mcp.infrastructure.execution.live_bridge import (
    PacketTracerHttpTransport,
)
from packet_tracer_mcp.infrastructure.execution.mail_lab.graph import persisted
from packet_tracer_mcp.infrastructure.execution.mail_lab.http_custody import HttpCustody

_FORBIDDEN = re.compile(
    "getMailIpc|cancelSend|registerIpcEvent|getPassword|getPage|setPageContents|saveAs|saveFile",
    re.I,
)


class Wire:
    """One fixed generation with independent dispatch and cleanup allowances."""

    def __init__(self, guard, cutoff: float, calls: int):
        """Reserve two minutes for process retirement, plus two for workspace removal."""
        token = persisted(token_path())
        self.channel = PacketTracerHttpTransport(token=token)
        self.deadline = cutoff - 120
        self.http = HttpCustody(self.channel, token, self.deadline, max_calls=calls)
        self.calls = 0
        self._native = guard
        self.pending = self.restoring = self.setup = False
        self._uncertain = False
        self._submissions: set[int] = set()

    def open(self):
        """Bind one HTTP listener to the persisted local credential."""
        require(self._native() and self.left() >= 50, "open_scope")
        require(
            self.channel.start(timeout_seconds=45) and self.http.bind(), "http_start"
        )
        require(self.guard(), "http_binding")

    def left(self):
        """Bound this phase without using the time reserved for removal and retirement."""
        return max(
            0.0, self.deadline - time.monotonic() - (0 if self.restoring else 120)
        )

    def guard(self) -> bool:
        """Require the same bridge, live process and unexpired authorization."""
        require(
            self.left() > 1
            and self.calls < self.http.limit - (0 if self.restoring else 100)
            and self.channel is self.http.http
            and self.http.live()
            and self._native() is True
            and not self._uncertain,
            "channel_guard",
        )
        return True

    def _call(self, method, js, timeout, *, submission=False, plain=False):
        require(
            not _FORBIDDEN.search(js)
            and js.casefold().count("sendmail") == int(submission)
            and (not submission or ".sendMail(" in js)
            and (self.setup or (".addUser(" not in js and ".setPassword(" not in js))
            and (not plain or (self.setup and not self.restoring)),
            "forbidden_dispatch",
        )
        self.guard()
        self.calls += 1
        self._uncertain = True
        until = time.monotonic() + min(timeout, self.left())

        def before():
            # The bridge calls this while holding its queue lock. Never enter it again.
            return self._native() is True and time.monotonic() < until

        if plain:
            result = self.http.transmit(method, js, plain=True)
            require(result is True and self.http.live(), "setup_handoff")
        else:
            result = self.http.transmit(
                method, js, until - time.monotonic(), before_handoff=before
            )
            require(self.http.drained() and self._native(), "unconfirmed_reply")
        self._uncertain = False
        return result

    def send(self, js):
        """Admit only existing E5 fire-and-forget payloads while configuring."""
        return self._call(self.channel.send, js, 3, plain=True)

    def send_and_wait(self, js, timeout):
        """Read a single correlated, guarded command."""
        return self._call(self.channel.send_and_wait, js, timeout)

    def dispatch_and_wait(self, js, timeout):
        """Preserve the shared bridge's typed result for SP-2 and E5/E6."""
        return self._call(self.channel.dispatch_and_wait, js, timeout)

    def submit(self, index, js, reserve):
        """Spend the matching operation before the only permitted SMTP dispatch."""
        require(
            not self.setup
            and not self.restoring
            and not self.pending
            and index not in self._submissions
            and self.http.drained(),
            "submission_phase",
        )
        self._submissions.add(index)
        require(reserve(f"send-{index}") is True, "submission_reservation")
        self.pending = True
        return self._call(self.channel.dispatch_and_wait, js, 12, submission=True)

    def cleanup(self):
        """Enter restoration only with a fully settled handoff and a responsive owner."""
        require(
            not self._uncertain and not self.pending and self.http.drained(),
            "unresolved_effect",
        )
        self.setup = False
        self.restoring = True
        self.guard()

    def close(self):
        """Require the same drained socket generation to be retired."""
        facts = self.http.close()
        require(
            facts == {"drained": True, "bridge_closed": True}
            and self.http.released()
            and self._native() is True,
            "bridge_retirement",
        )
        return self.http.released()
