"""Activate mail DHCP once and recheck fresh leases around each exchange."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import asdict
from typing import Any, Protocol

from ...domain.enterprise.models.configuration import SetEndpointStaticAddress
from ...domain.enterprise.models.configuration_runtime import decide_mutation
from ...domain.enterprise.models.service_plan import (
    ConfigureServerDhcpPool,
    EnableServerDhcp,
)
from ...domain.enterprise.services.dhcp_lease_evidence import (
    ClientReading,
    client_readings,
)
from ...domain.enterprise.services.mail_dhcp import (
    PORT,
    MailDhcpError,
    MailDhcpPending,
    MailDhcpPlan,
    MailLease,
    client_macs,
    clients_ready,
    match_leases,
)
from .apply_services import ServiceRuntime


class MailDhcpPort(Protocol):
    """All I/O belongs to one guarded, reserved lab and a single transport."""

    def check_server(self, *, initial: bool = False, enabled: bool = False) -> None:
        """Require the expected static server address and exact pool policy."""
        ...

    def clients(self) -> Mapping[str, Any]:
        """Read each selected port, including mode, MAC, address and lease."""
        ...

    def switch(self, pc: SetEndpointStaticAddress, mac: str) -> None:
        """Reserve and change one matching static port to DHCP exactly once."""
        ...

    def admit_server(
        self, action: ConfigureServerDhcpPool | EnableServerDhcp
    ) -> tuple[str, ServiceRuntime]:
        """Reserve the planned server effect and supply its label and bound runtime."""
        ...

    def bindings(self) -> object:
        """Read PC gateway, resolver and addressing independently."""
        ...

    def leases(self) -> Mapping[str, Any]:
        """Read the native server's indexed lease window."""
        ...

    def record(self, label: str, value: dict[str, Any]) -> None:
        """Journal a bounded reading or refusal with a fresh sequence."""
        ...


class MailDhcp:
    """A failed activation or lost binding stops this job without replay."""

    def __init__(
        self, plan: MailDhcpPlan, port: MailDhcpPort, sleeper: Callable[[float], None]
    ) -> None:
        """Use the lab owner's preauthorized plan, port and bounded waits."""
        self._plan = plan
        self._port = port
        self._sleep = sleeper
        self._started = False
        self._macs: tuple[str, ...] = ()
        self._addresses: tuple[str, ...] = ()

    def _clients(self) -> tuple[ClientReading, ...]:
        names = self._plan.names
        payload = self._port.clients()
        rows = tuple(
            client_readings(
                payload, names, interfaces=dict.fromkeys(names, PORT)
            ).values()
        )
        if (
            not isinstance(payload.get("clients"), list)
            or len(payload["clients"]) != len(names)
            or any(not row.observed for row in rows)
        ):
            raise MailDhcpError("incomplete_client_readings")
        macs = client_macs(rows)
        if self._macs and self._macs != macs:
            raise MailDhcpError("client_identity_changed")
        self._macs = macs
        return rows

    def _wait(self, *, acquiring: bool) -> tuple[MailLease, ...]:
        for index in range(30):
            if index:
                self._sleep(1.0)
            rows = self._clients()
            if not clients_ready(self._plan, rows, acquiring=acquiring):
                continue
            if not acquiring:
                self._port.record(
                    "pending", {"clients": list(self._plan.names), "reads": index + 1}
                )
                return ()
            self._port.check_server(enabled=True)
            try:
                return self._sample(rows)
            except MailDhcpPending:
                continue
        raise MailDhcpError(
            "missing_leases" if acquiring else "static_address_retained"
        )

    def _sample(self, rows: tuple[ClientReading, ...]) -> tuple[MailLease, ...]:
        leases = match_leases(
            self._plan, rows, self._port.bindings(), self._port.leases()
        )
        addresses = tuple(item.ipv4 for item in leases)
        if self._addresses and addresses != self._addresses:
            raise MailDhcpError("lease_changed_during_mail")
        self._port.record("leases", {"clients": [asdict(item) for item in leases]})
        self._addresses = addresses
        return leases

    def _apply_server(self, action: ConfigureServerDhcpPool | EnableServerDhcp) -> None:
        effect, runtime = self._port.admit_server(action)
        (row,) = runtime.apply_actions([action])
        self._port.record(
            effect,
            row.model_dump(
                mode="json",
                include={
                    "action_id",
                    "dispatch",
                    "result",
                    "attempted",
                    "applied",
                    "postcondition",
                    "transition",
                },
            ),
        )
        decision = decide_mutation(row)
        if (
            decision.sticky
            or not decision.frontier
            or row.action_id != action.id
            or row.attempted is not True
            or row.applied is not True
        ):
            raise MailDhcpError("server_mutation_unsettled")

    def activate(self) -> tuple[MailLease, ...]:
        """Configure the pool, transition every PC, then enable and acquire."""
        if self._started:
            raise MailDhcpError("activation_already_started")
        self._started = True
        try:
            plan, port = self._plan, self._port
            port.check_server(initial=True)
            baseline = self._clients()
            if any(
                row.mode is not False
                or (row.ipv4, row.netmask) != (pc.ipv4, pc.netmask)
                for row, pc in zip(baseline, plan.clients, strict=True)
            ):
                raise MailDhcpError("static_baseline_mismatch")
            # Install the SP-2 pool while service is off. Observe clients leave
            # their static addresses before releasing leases on the server.
            self._apply_server(plan.pool)
            port.check_server()
            for pc, row in zip(plan.clients, baseline, strict=True):
                port.switch(pc, row.mac)
            self._wait(acquiring=False)
            port.check_server()
            if not clients_ready(plan, self._clients(), acquiring=False):
                raise MailDhcpError("not_pending_before_enable")
            self._apply_server(plan.enable)
            return self._wait(acquiring=True)
        except MailDhcpError as error:
            self._port.record("activation-stop", {"reason": str(error)})
            raise

    def observe(self) -> tuple[MailLease, ...]:
        """Require all original PC identities and leases in fresh readbacks."""
        if not self._addresses:
            raise MailDhcpError("no_active_leases")
        try:
            self._port.check_server(enabled=True)
            return self._sample(self._clients())
        except Exception as error:
            self._addresses = ()
            if isinstance(error, MailDhcpError):
                self._port.record("observation-stop", {"reason": str(error)})
            raise
