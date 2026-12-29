"""Verify E5 expectations against registered IOS interface and route tables."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from ...domain.enterprise.models.configuration import VerificationExpectation
from ...domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    ConvergenceReport,
    FieldVerificationStatus,
    RuntimeVerification,
)
from ...domain.enterprise.models.discovery import DeviceInitializationState
from ...shared.utils import same_interface_name
from .bounded_terminal_channel import RegisteredIosReader
from .ios_terminal import (
    InterfaceStatusRow,
    IosCommandResult,
    OperationalQueryId,
    parse_serial_controller,
    parse_show_ip_interface_brief,
)
from .registered_table_readback import static_route_decision
from .verification_outcomes import (
    ConvergenceWait,
    action_outcome,
    expected_integer,
    field_outcome,
)


class InterfaceIosReader(Protocol):
    """Run one registered query that names a single interface."""

    def execute(
        self, device_name: str, query_id: OperationalQueryId, *, interface: str
    ) -> IosCommandResult:
        """Return the query's answer with its provenance."""


@dataclass(frozen=True)
class InterfaceClaim:
    """What one expectation says about a routed interface's configuration."""

    interface: str
    ipv4: str
    administrative_up: bool

    @classmethod
    def of(cls, expectation: VerificationExpectation) -> InterfaceClaim:
        """Read the claim before any dispatch, so a malformed one reads nothing."""
        expected = expectation.expected
        return cls(
            interface=str(expected["interface"]),
            ipv4=str(expected["ipv4"]),
            administrative_up=bool(expected.get("administrative_up", True)),
        )

    def row_in(self, show: IosCommandResult) -> InterfaceStatusRow | None:
        """Return the first row naming the interface, if the read ran."""
        if not show.executed:
            return None
        return next(
            (
                row
                for row in parse_show_ip_interface_brief(show.output)
                if same_interface_name(row.interface, self.interface)
            ),
            None,
        )

    def administratively_matches(self, row: InterfaceStatusRow | None) -> bool:
        """Whether the row is shut down exactly when the plan says so."""
        return row is not None and self.administrative_up is (
            row.status.casefold() != "administratively down"
        )

    def configured_by(self, row: InterfaceStatusRow | None) -> bool:
        """Whether the row shows the planned address and administrative state."""
        return (
            row is not None
            and row.ip_address == self.ipv4
            and self.administratively_matches(row)
        )


def decide_interface(
    claim: InterfaceClaim, show: IosCommandResult, *, converged: bool
) -> tuple[dict[str, FieldVerificationStatus], str]:
    """Decide each configured field, and say what the reading leaves open.

    Carrier and protocol are deliberately absent from the fields: this
    expectation claims interface, address and administrative configuration, not
    reachability. Serial up/up and end-to-end behavior have their own typed
    operational gates; emitting supplemental UNKNOWN fields here made an
    absent future LAN link look like unknown E5 state.
    """
    row = claim.row_in(show)
    fields = {
        "interface": field_outcome(row is not None),
        "ipv4": field_outcome(
            converged
            and row is not None
            and row.ip_address == claim.ipv4
            and show.fresh_output_observed
        ),
        "administrative_state": field_outcome(claim.administratively_matches(row)),
    }
    if not converged:
        return fields, "L3 configuration convergence timed out."
    operational = (
        row is not None
        and row.status.casefold() == "up"
        and row.protocol.casefold() == "up"
    )
    return fields, show.failure_reason or (
        "" if operational else "Configuration verified; operational link is not up/up."
    )


class IosTableVerification:
    """Verify interfaces and routes, reading each device table once per pass.

    One instance serves one verification pass. A fresh answer that already
    satisfies an expectation is reused; any other answer is waited for.
    """

    def __init__(
        self,
        ios: RegisteredIosReader,
        *,
        wait: ConvergenceWait,
        timeout_seconds: float,
    ) -> None:
        """Bind the registered reader and start with no reusable answer."""
        self._ios = ios
        self._wait = wait
        self._timeout = timeout_seconds
        self._cache: dict[tuple[str, OperationalQueryId], IosCommandResult] = {}

    def _converged_query(
        self,
        expectation: VerificationExpectation,
        query_id: OperationalQueryId,
        predicate: Callable[[IosCommandResult], bool],
    ) -> tuple[IosCommandResult, ConvergenceReport, bool]:
        """Reuse a fresh matching answer of this pass, or wait for a new one."""
        key = (expectation.device_name, query_id)
        cached = self._cache.get(key)
        if cached is not None and cached.fresh_output_observed and predicate(cached):
            return (
                cached,
                ConvergenceReport(
                    attempts=0,
                    elapsed_ms=0,
                    final_status=ActionExecutionStatus.VERIFIED,
                    last_observable_state="cached_current_query",
                ),
                True,
            )

        latest: dict[str, IosCommandResult] = {}

        def inspect() -> dict:
            show = self._ios.execute(expectation.device_name, query_id)
            latest["show"] = show
            matched = bool(show.fresh_output_observed and predicate(show))
            return {
                "found": show.executed,
                "configuration_channel": matched,
                "failure_reason": show.failure_reason,
            }

        observed = self._wait(inspect, timeout_seconds=self._timeout)
        show = latest["show"]
        converged = observed.state is DeviceInitializationState.CONFIGURATION_READY
        if show.fresh_output_observed:
            self._cache[key] = show
        convergence = ConvergenceReport(
            attempts=observed.attempts,
            elapsed_ms=observed.elapsed_ms,
            final_status=action_outcome(converged),
            last_observable_state=(
                "matched" if converged else show.failure_reason or "not_matched"
            ),
        )
        return show, convergence, converged

    def verify_interface(
        self,
        expectation: VerificationExpectation,
    ) -> RuntimeVerification:
        """Verify the planned address and administrative state of one interface."""
        claim = InterfaceClaim.of(expectation)
        show, convergence, converged = self._converged_query(
            expectation,
            OperationalQueryId.SHOW_IP_INTERFACE_BRIEF,
            lambda answer: claim.configured_by(claim.row_in(answer)),
        )
        fields, message = decide_interface(claim, show, converged=converged)
        return RuntimeVerification(
            expectation_id=expectation.id,
            status=action_outcome(
                fields["ipv4"] is FieldVerificationStatus.VERIFIED
                and fields["administrative_state"] is FieldVerificationStatus.VERIFIED
            ),
            evidence_method="fresh_show_ip_interface_brief",
            fresh_evidence=show.fresh_output_observed,
            fields=fields,
            message=message,
            convergence=convergence,
        )

    def verify_static_route(
        self,
        expectation: VerificationExpectation,
    ) -> RuntimeVerification:
        """Read the planned static route back from a fresh routing table.

        VERIFIED needs a fresh, complete (pager walked to the prompt), fully
        parsed table in which the exact prefix has an `S` row via the planned
        next hop and no `S` row via any other next hop. A route absent from the
        table is not installed, whatever the configuration accepted, and a
        second static next hop for the same prefix contradicts the plan.
        """
        network = str(expectation.expected["network"])
        prefix = expected_integer(expectation, "prefix")
        next_hop = str(expectation.expected["next_hop"])

        def decide(show: IosCommandResult) -> tuple[bool, str]:
            return static_route_decision(show, network, prefix, next_hop)

        show, convergence, converged = self._converged_query(
            expectation,
            OperationalQueryId.SHOW_IP_ROUTE,
            lambda value: decide(value)[0],
        )
        proven, reason = decide(show)
        if proven and converged:
            status = ActionExecutionStatus.VERIFIED
            field = FieldVerificationStatus.VERIFIED
        elif (
            show.fresh_output_observed
            and show.output_complete
            and reason.startswith("static_route")
        ):
            status = ActionExecutionStatus.FAILED
            field = FieldVerificationStatus.FAILED
        else:
            status = ActionExecutionStatus.UNOBSERVABLE
            field = FieldVerificationStatus.UNOBSERVABLE
        return RuntimeVerification(
            expectation_id=expectation.id,
            status=status,
            evidence_method="fresh_show_ip_route",
            fresh_evidence=show.fresh_output_observed,
            fields={"static_route": field},
            message=reason,
            convergence=convergence,
        )


def verify_serial_controller(
    ios: InterfaceIosReader,
    expectation: VerificationExpectation,
) -> RuntimeVerification:
    """Verify the physical DCE role and exact configured clock independently."""
    expected_interface = str(expectation.expected["interface"])
    expected_role = str(expectation.expected["serial_endpoint_role"]).casefold()
    expected_rate = expected_integer(expectation, "clock_rate_bps")
    show = ios.execute(
        expectation.device_name,
        OperationalQueryId.SHOW_CONTROLLERS_SERIAL,
        interface=expected_interface,
    )
    # `output_complete` is strictly stronger than "not truncated": for this
    # query, qualified for bounded continuation, it also requires the logical
    # read to have closed at a prompt.
    complete = bool(
        show.executed and show.fresh_output_observed and show.output_complete
    )
    row = parse_serial_controller(show.output) if complete else None
    if row is None:
        return RuntimeVerification(
            expectation_id=expectation.id,
            status=ActionExecutionStatus.UNOBSERVABLE,
            evidence_method=(
                "registered_ios_output_truncated"
                if show.truncated_by_pager
                else "fresh_show_controllers_serial"
            ),
            fresh_evidence=complete,
            fields={
                field: FieldVerificationStatus.UNOBSERVABLE
                for field in expectation.expected
            },
            message=(
                show.failure_reason
                or "Fresh, complete serial-controller output was unavailable."
            ),
        )
    interface_ok = same_interface_name(row.interface, expected_interface)
    role_ok = row.endpoint_role == expected_role
    rate_ok = row.clock_rate_bps == expected_rate
    verified = interface_ok and role_ok and rate_ok
    return RuntimeVerification(
        expectation_id=expectation.id,
        status=action_outcome(verified),
        evidence_method="fresh_show_controllers_serial",
        fresh_evidence=True,
        fields={
            "interface": field_outcome(interface_ok),
            "serial_endpoint_role": field_outcome(role_ok),
            "clock_rate_bps": field_outcome(rate_ok),
        },
        message=(
            ""
            if verified
            else "Serial controller does not match the planned DCE role and clock."
        ),
    )
