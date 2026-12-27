"""Single-use paired setup execution behind the witnessed mail submission gate."""

import hashlib
import json
import math
import secrets
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from packet_tracer_mcp.adapters.cli.mail_setup_authority import (
    account_binding,
    mail_clients,
)
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import Sp3aFixture
from packet_tracer_mcp.adapters.cli.sp3b_dispatch import dispatch_once
from packet_tracer_mcp.application.ports.secret_resolver import (
    SecretResolver,
    SecretValue,
)
from packet_tracer_mcp.application.use_cases.mail_setup import RoutedMailReadback
from packet_tracer_mcp.application.use_cases.mail_submission import reserved_mail_sender
from packet_tracer_mcp.application.use_cases.monitor_server_mail import (
    MailboxScope,
    monitor_server_mail,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import AccountGrant
from packet_tracer_mcp.domain.enterprise.models.mail_trace import MailSample, MailTrace
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    SendMailMessage,
    ServicePhase,
    ServiceType,
)
from packet_tracer_mcp.domain.enterprise.services.mail_census import ServerMailCensus
from packet_tracer_mcp.infrastructure.execution.enterprise_service_runtime import (
    PacketTracerEnterpriseServiceRuntime,
)
from packet_tracer_mcp.infrastructure.execution.live_bridge import (
    PacketTracerHttpTransport,
)
from packet_tracer_mcp.infrastructure.execution.mail_census import (
    read_mail_census,
    read_server_mail_census,
)
from packet_tracer_mcp.infrastructure.execution.mail_command import guard_mail_command

_REFUSAL = "Mail operation preconditions are unavailable."


def _plan(
    fixture: Sp3aFixture, grant: AccountGrant
) -> tuple[SendMailMessage, MailboxScope]:
    """Derive the only possible sender and target from the host's paired setup."""
    request = grant.request
    try:
        sender, recipient = mail_clients(fixture, request)
    except ValueError:
        raise RuntimeError(_REFUSAL) from None
    if not (
        grant.valid()
        and fixture.manifest.backend_version == "9.0.1.0858"
        and fixture.manifest.deployment_id == request.deployment_id
        and account_binding(sender, recipient)
        == (grant.sender_name, grant.sender_account, grant.recipient_account)
    ):
        raise RuntimeError(_REFUSAL)
    nonce = grant.message_ref.removeprefix("msg/")
    action = SendMailMessage(
        id="sp3b-" + nonce,
        nonce=nonce,
        message_ref=grant.message_ref,
        phase=ServicePhase.MESSAGE,
        service_type=ServiceType.SMTP,
        sender_mail_id=sender.mail_id,
        recipient_mail_id=recipient.mail_id,
        recipient_username=recipient.username,
        smtp_server=sender.smtp_server,
        **sender.model_dump(
            include={
                "service_id",
                "host_device_id",
                "host_device_name",
                "host_model",
                "site_id",
                "required_capability",
                "secret_ref",
            }
        ),
    )
    digest = hashlib.sha256(
        json.dumps(asdict(grant), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return action, MailboxScope(
        digest, fixture.mail_host, (sender.username, recipient.username)
    )


@dataclass(frozen=True, repr=False)
class MailExecution:
    """Run one admitted operation under a host-owned session and active cutoff.

    The host verifies live ownership, setup, addressing and forwarding in
    current() and retains exclusive ownership across unresolved transfers.
    The active monotonic cutoff excludes the host's cleanup allowance.
    A routed host must also challenge the deployment against the grant pin
    and a fresh nonce. Its bounded readback uses no mailbox or credential.
    The continuous guard remains responsible for drift after that check.
    """

    fixture: Sp3aFixture
    transport: PacketTracerHttpTransport
    secret_resolver: SecretResolver
    reservations: Path
    cutoff: float = field(kw_only=True)
    routed_readback: Callable[[str, str], RoutedMailReadback] | None = field(
        default=None, kw_only=True
    )
    handoff: Callable[[AccountGrant], tuple[int, Callable[[], bool]]] | None = field(
        default=None, kw_only=True
    )
    clock: Callable[[], float] = time.monotonic
    wait: Callable[[float], None] = time.sleep

    @property
    def transport_name(self) -> str:
        """Admit only the transport's own connected, authenticated HTTP bridge."""
        wire = self.transport
        if (
            isinstance(wire, PacketTracerHttpTransport)
            and wire.bridge_transport == "http"
            and wire._owner is not None
            and wire._owner is wire._bridge
            and wire.is_connected is True
        ):
            return "http"
        return ""

    def __call__(self, grant: AccountGrant, current: Callable[[], bool]) -> MailTrace:
        """Return only bounded evidence. Refusal leaves the reservation consumed."""
        action, scope = _plan(self.fixture, grant)
        wire = self.transport
        deadline = self.cutoff
        expiry = None
        queue = {}
        if self.handoff is not None:
            expiry, check = self.handoff(grant)
            queue["before_handoff"] = check

        def budget(limit: float) -> float:
            if current() is not True or self.transport_name != "http":
                raise RuntimeError(_REFUSAL)
            remaining = deadline - self.clock()
            if expiry is not None:
                remaining = min(remaining, expiry - time.time())
            if not math.isfinite(remaining) or remaining <= 0:
                raise RuntimeError(_REFUSAL)
            return min(remaining, limit)

        def read(js, timeout):
            return wire.send_and_wait(js, budget(timeout), **queue)

        if self.fixture.private_routed_pair is not None:
            if self.routed_readback is None:
                raise RuntimeError(_REFUSAL)
            budget(1)
            challenge = secrets.token_hex(16)
            try:
                network = self.routed_readback(scope.digest, challenge)
            except Exception:
                raise RuntimeError(_REFUSAL) from None
            if type(network) is not RoutedMailReadback or not network.accepts(
                scope.digest, challenge
            ):
                raise RuntimeError(_REFUSAL)

        pc = read_mail_census(
            read, action, scope.server_name, scope.accounts, sequence=0
        )
        if not pc.empty:
            raise RuntimeError(_REFUSAL)
        elapsed = [0]

        def sample(sequence, timeout):
            answer = read_server_mail_census(
                read,
                action,
                scope.server_name,
                scope.accounts,
                sequence=sequence,
                scope_digest=scope.digest,
                timeout=timeout,
            )
            if sequence:
                elapsed.append(int((self.clock() - start) * 1000))
            return answer

        before = sample(0, 5)
        if not scope.accepts(action, before, 0) or not before.empty:
            raise RuntimeError(_REFUSAL)
        budget(1)
        start = self.clock()
        deadline = min(start + 40, self.cutoff)
        issued = False
        resolver = self.secret_resolver

        class SenderOnly:
            def resolve(self, secret_ref: str) -> SecretValue:
                if secret_ref != action.secret_ref:
                    raise RuntimeError(_REFUSAL)
                budget(1)
                return resolver.resolve(secret_ref)

        def dispatch(js, timeout):
            nonlocal issued
            if issued:
                raise RuntimeError(_REFUSAL)
            issued = True
            allowance = budget(min(10, timeout))
            issued_ms = time.time_ns() // 1_000_000
            lifetime_ms = int(allowance * 1000)
            if expiry is not None:
                lifetime_ms = min(lifetime_ms, expiry * 1000 - issued_ms)
            script = guard_mail_command(
                js,
                action,
                issued_ms=issued_ms,
                lifetime_ms=lifetime_ms,
            )
            outcome = wire.dispatch_and_wait(script, allowance, **queue)
            if self.clock() >= deadline:
                raise RuntimeError(_REFUSAL)
            return outcome

        runtime = PacketTracerEnterpriseServiceRuntime(
            lambda: [],
            lambda *_: None,
            dispatch_and_wait=dispatch,
            secret_resolver=SenderOnly(),
        )
        receipt = dispatch_once(
            self.reservations,
            action,
            reserved_mail_sender(runtime, action),
            channel=wire.bridge_transport,
            build=self.fixture.manifest.backend_version,
            deployment_id=grant.request.deployment_id,
            baseline=pc,
        )
        if receipt.status == "BLOCKED":
            raise RuntimeError(_REFUSAL)
        samples: tuple[ServerMailCensus, ...] = (before,)
        copy, reason = "UNKNOWN", "not_requested"
        if grant.request.mode == "dispatch_and_observe":
            result = monitor_server_mail(
                action,
                sample,
                scope=scope,
                baseline=before,
                deadline=deadline,
                cancelled=lambda: current() is not True,
                clock=self.clock,
                wait=self.wait,
            )
            samples = result.samples
            copy, reason = result.status, result.reason
        accepted = []
        for reading in samples:
            if len(reading.counts) != 2 or len(reading.matches) != 2:
                raise RuntimeError(_REFUSAL)
            accepted.append(
                MailSample(
                    reading.sequence,
                    elapsed[reading.sequence],
                    reading.counts,
                    reading.matches,
                )
            )
        return MailTrace(receipt.status, receipt.reason, copy, reason, tuple(accepted))
