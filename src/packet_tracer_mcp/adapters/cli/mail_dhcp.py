"""Compose the SP-3 mail DHCP use case with its guarded Packet Tracer port."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Self

from ...application.use_cases.mail_dhcp import MailDhcp
from ...domain.enterprise.models.configuration import ConfigurationPlan
from ...domain.enterprise.models.configuration_runtime import RuntimeConfigurationTarget
from ...domain.enterprise.services.mail_dhcp import MailDhcpError, plan_mail_dhcp
from ...infrastructure.execution.mail_dhcp import (
    Dispatch,
    PacketTracerMailDhcpPort,
    Record,
)


class PacketTracerMailDhcp(MailDhcp):
    """One authorized mail job with durable, per-effect reservations."""

    @classmethod
    def from_plan(
        cls,
        configuration_plan: ConfigurationPlan,
        clients: tuple[str, ...],
        mail_host: str,
        *,
        inventory: tuple[RuntimeConfigurationTarget, ...],
        dispatch_and_wait: Dispatch,
        guard: Callable[[], bool],
        reserve: Callable[[str], bool],
        record: Record,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> Self:
        """Bind E5 to this exact guarded channel or raise before any lab I/O."""
        result, plan = plan_mail_dhcp(configuration_plan, clients, mail_host, inventory)
        if not result.is_valid or plan is None:
            raise MailDhcpError(result.errors[0].message)
        port = PacketTracerMailDhcpPort(
            plan, inventory, dispatch_and_wait, guard, reserve, record
        )
        return cls(plan, port, sleeper)
