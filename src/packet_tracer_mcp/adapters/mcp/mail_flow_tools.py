"""Public stdio tools for a host-approved Packet Tracer mail job."""

from __future__ import annotations

import json
from typing import Protocol

from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.application.use_cases.mail_flow import PROFILES


class ExchangeHost(Protocol):
    """The tool caller cannot supply a worker, a permit or a native target."""

    def start(self, job: str, profile: str) -> dict:
        """Consume an authorized job."""

    def status(self, job: str) -> dict:
        """Read without side effects."""


def register_mail_flow_tools(mcp: FastMCP, host: ExchangeHost | None) -> None:
    """Register planning, single-use execution and separate read-only status."""

    @mcp.tool()
    def pt_plan_mail_exchange(pcs: int, representative: bool = False) -> str:
        """Plan directed mail traffic for 2 to 1,000 PCs. This never opens a lab."""
        from packet_tracer_mcp.domain.enterprise.services.mail_exchange import (
            ExchangePlan,
        )

        if type(pcs) is not int or not 2 <= pcs <= 1000:
            return json.dumps({"status": "REFUSED", "reason": "unsupported_size"})
        sites = PROFILES["sites9"].sites if pcs == 9 else ("HQ",) * pcs
        mode = "representative" if representative else "all_pairs"
        plan = ExchangePlan(sites, "0" * 32, mode=mode)
        if not plan.validate().is_valid:
            return json.dumps({"status": "REFUSED", "reason": "invalid_plan"})
        supported = [
            name
            for name, item in PROFILES.items()
            if len(item.sites) == pcs and item.mode == mode
        ]
        return json.dumps(
            {
                "status": "PLANNED",
                "pcs": pcs,
                "messages": plan.count,
                "mode": mode,
                "profiles": supported,
                "all_pairs": pcs * (pcs - 1),
            }
        )

    @mcp.tool()
    def pt_run_mail_exchange(job: str, profile: str) -> str:
        """Start the exact authorized disposable lab once and return immediately.

        Profiles include pair, dhcp3, vlan6, sites9 and lan20. The product creates the
        lab, configures addresses and accounts, delivers each message, uses native Qt
        to receive on each target, checks contents and removes its disposable lab.
        Use pt_mail_exchange_status to observe completion. Never retry a lost start.
        """
        if host is None:
            return json.dumps({"status": "REFUSED", "reason": "no_approval"})
        return json.dumps(host.start(job, profile), sort_keys=True)

    @mcp.tool()
    def pt_mail_exchange_status(job: str) -> str:
        """Read progress or the witnessed delivery, exact PC receipts and cleanup.

        This cannot send, receive, start a lab, or release an interrupted job.
        """
        if host is None:
            return json.dumps({"status": "REFUSED", "reason": "no_approval"})
        return json.dumps(host.status(job), sort_keys=True)
