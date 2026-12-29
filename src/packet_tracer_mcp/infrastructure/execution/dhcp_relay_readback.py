"""Read and judge the DHCP helper addresses of one routed interface."""

from __future__ import annotations

from ...domain.enterprise.models.configuration import VerificationExpectation
from ...domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    DhcpRelayObservation,
    FieldVerificationStatus,
    RuntimeVerification,
)
from ...shared.utils import same_interface_name
from .forwarding_evidence import attributed_read
from .ios_table_verification import InterfaceIosReader
from .ios_terminal import (
    IosCommandResult,
    OperationalQueryId,
    console_excerpt,
    parse_show_ip_interface_helpers,
)
from .verification_outcomes import action_outcome, field_outcome

#: Executor failure prefixes a relay record may name. The reason itself can
#: carry terminal text or a foreign device name, so only these labels leave.
_RELAY_READ_STAGES = (
    ("IOS privileged EXEC mode", "privileged_exec_unavailable"),
    ("IOS session state", "session_not_ready"),
    ("IOS command submission timed out", "dispatch_timed_out"),
    ("IOS console never showed", "command_not_seen"),
    ("IOS console shows more than one", "overlapping_dispatches"),
    ("IOS query bridge-call ceiling", "query_call_ceiling"),
    ("IOS query wall deadline", "query_deadline"),
    ("DEVICE_PROVENANCE_MISMATCH", "device_provenance_mismatch"),
    ("prompt_not_ready", "pager_active"),
    ("IOS pager", "pager_incomplete"),
)


def _relay_read_stage(show: IosCommandResult) -> str:
    """Name the executor step that ended an unattributed relay read."""
    if not show.failure_reason:
        return "none_reported"
    for prefix, stage in _RELAY_READ_STAGES:
        if show.failure_reason.startswith(prefix):
            return stage
    return "other"


def read_dhcp_relay(
    ios: InterfaceIosReader, device_name: str, interface: str
) -> DhcpRelayObservation:
    """Read the helper set once; the executor owns every bounded repeat."""
    try:
        show = ios.execute(
            device_name,
            OperationalQueryId.SHOW_IP_INTERFACE_HELPER,
            interface=interface,
        )
    except Exception:
        return DhcpRelayObservation(cause="relay_read_failed")
    if not attributed_read(show, device_name):
        return DhcpRelayObservation(
            fresh_evidence=show.fresh_output_observed,
            # Bounded capture facts, so a negative names which condition
            # failed; no raw terminal text enters the record here.
            cause=(
                "relay_read_not_attributed_complete_fresh:"
                f"executed={show.executed};"
                f"fresh={show.fresh_output_observed};"
                f"complete={show.output_complete};"
                f"pager={show.pager_continuation};"
                f"pages={show.pager_pages_captured};"
                f"truncated={show.truncated_by_pager};"
                f"identity={show.device_identity_provenance};"
                f"device_match={show.observed_device_name == device_name};"
                f"stage={_relay_read_stage(show)}"
            ),
        )
    row = parse_show_ip_interface_helpers(show.output)
    if row is None:
        # The console text is this device's own complete answer. Without
        # it a record cannot show which rule the answer failed.
        return DhcpRelayObservation(
            fresh_evidence=True,
            cause="relay_helper_unreadable:console=" + console_excerpt(show.output),
        )
    matching = same_interface_name(row.interface, interface)
    return DhcpRelayObservation(
        addresses=row.addresses,
        matching_interface=matching,
        fresh_evidence=True,
        cause=""
        if matching
        else "relay_interface_unproven:console=" + console_excerpt(show.output),
    )


def decide_dhcp_relay(
    expectation: VerificationExpectation, observation: DhcpRelayObservation
) -> RuntimeVerification:
    """Require one fresh complete exact-interface helper reading."""
    if observation.addresses is None:
        unreadable = FieldVerificationStatus.UNOBSERVABLE
        return RuntimeVerification(
            expectation_id=expectation.id,
            status=ActionExecutionStatus.UNOBSERVABLE,
            evidence_method="fresh_show_ip_interface_helper",
            fresh_evidence=observation.fresh_evidence,
            fields={"interface": unreadable, "server_address": unreadable},
            message=observation.cause,
        )
    planned = (str(expectation.expected["server_address"]),)
    matches = observation.matching_interface and observation.addresses == planned
    fields = {
        "interface": field_outcome(observation.matching_interface),
        "server_address": field_outcome(matches),
    }
    return RuntimeVerification(
        expectation_id=expectation.id,
        status=action_outcome(matches),
        evidence_method="fresh_show_ip_interface_helper",
        fresh_evidence=True,
        fields=fields,
        message="" if matches else "relay_helper_differs",
    )
