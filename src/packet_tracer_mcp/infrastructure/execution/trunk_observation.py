"""Judge one registered trunk table answer against one expectation.

An observation is the evidence record itself, so it keeps its mapping shape:
the transitions, signatures and reports that ship in a verification are
projections of it.
"""

from __future__ import annotations

from typing import Any

from ...domain.enterprise.models.configuration import (
    VerificationExpectation,
    VerificationKind,
)
from ...domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
    FieldVerificationStatus,
)
from .ios_terminal import DeviceIdentityProvenance, IosCommandResult


def expected_trunk_interface(expectation: VerificationExpectation) -> str:
    """Return the interface one trunk expectation names, or nothing."""
    return str(expectation.expected.get("interface") or "")


def expected_trunk_vlans(expectation: VerificationExpectation) -> set[int]:
    """Return the VLANs one trunk expectation requires."""
    declared: Any = expectation.expected.get("allowed_vlans", [])
    return {int(item) for item in declared}


def trunk_observation(
    expectation: VerificationExpectation,
    show: IosCommandResult,
    row,
    *,
    authoritative: bool,
) -> dict[str, object]:
    """Judge one expected trunk against one table row, field by field.

    The four VLAN dimensions stay independent: a section the answer did not
    expose is unobservable, and an answer without authority decides nothing.
    """
    expected_vlans = expected_trunk_vlans(expectation)

    def vlan_field(attribute: str) -> FieldVerificationStatus:
        if not authoritative:
            return FieldVerificationStatus.UNOBSERVABLE
        if row is None:
            return FieldVerificationStatus.FAILED
        value = getattr(row, attribute)
        if value is None:
            return FieldVerificationStatus.UNOBSERVABLE
        return (
            FieldVerificationStatus.VERIFIED
            if expected_vlans.issubset(value)
            else FieldVerificationStatus.FAILED
        )

    if not authoritative:
        interface_status = FieldVerificationStatus.UNOBSERVABLE
        operational_status = FieldVerificationStatus.UNOBSERVABLE
    else:
        interface_status = (
            FieldVerificationStatus.VERIFIED
            if row is not None
            else FieldVerificationStatus.FAILED
        )
        operational_status = (
            FieldVerificationStatus.VERIFIED
            if row is not None and row.status.casefold() == "trunking"
            else FieldVerificationStatus.FAILED
        )
    fields = {
        "interface": interface_status,
        "status": operational_status,
        "allowed_vlans": vlan_field("allowed_vlans"),
        "active_vlans": vlan_field("active_vlans"),
    }
    configured = expectation.kind is VerificationKind.TRUNK_CONFIGURATION
    component_vlans = expectation.expected.get("component_vlans")
    source_link = expectation.expected.get("source_link_id")
    scope_valid = (
        isinstance(component_vlans, list)
        and bool(component_vlans)
        and all(type(value) is int and 1 <= value <= 4094 for value in component_vlans)
        and len(set(component_vlans)) == len(component_vlans)
        and set(component_vlans).issubset(expected_vlans)
        and isinstance(source_link, str)
        and bool(source_link)
    )
    if configured:
        fields["declared_component_scope"] = (
            FieldVerificationStatus.VERIFIED
            if scope_valid
            else FieldVerificationStatus.UNOBSERVABLE
        )
    else:
        fields["forwarding_vlans"] = vlan_field("forwarding_vlans")
    return {
        "authoritative": authoritative,
        "executed": bool(show.executed),
        "fresh_output_observed": bool(show.fresh_output_observed),
        "output_complete": bool(show.output_complete),
        "observed_device_name": show.observed_device_name,
        "device_identity_provenance": (show.device_identity_provenance),
        "failure_reason": show.failure_reason,
        # Retain exactly the current-command window that fed the parser.
        # Without it, a later missing row cannot be separated from a
        # delimiter/completion defect using the immutable LIVE artifact.
        "raw_output": show.output,
        "row_present": row is not None,
        "row_interface": row.interface if row is not None else "",
        "status": row.status if row is not None else "",
        "native_vlan": row.native_vlan if row is not None else None,
        "allowed_vlans": (
            list(row.allowed_vlans)
            if row is not None and row.allowed_vlans is not None
            else None
        ),
        "active_vlans": (
            list(row.active_vlans)
            if row is not None and row.active_vlans is not None
            else None
        ),
        "forwarding_vlans": (
            list(row.forwarding_vlans)
            if row is not None and row.forwarding_vlans is not None
            else None
        ),
        "fields": fields,
        **(
            {
                "verification_scope": "configured_trunk",
                "component_vlans": component_vlans,
                "source_link_id": source_link,
                "component_scope_valid": scope_valid,
            }
            if configured
            else {}
        ),
    }


def trunk_observation_signature(
    observed: dict[str, object],
) -> tuple[object, ...]:
    """Return the facts whose change makes a round a new transition."""

    def vlan_set(name: str) -> tuple[object, ...] | None:
        value: Any = observed.get(name)
        return None if value is None else tuple(value)

    return (
        observed.get("authoritative"),
        observed.get("row_present"),
        observed.get("row_interface"),
        observed.get("status"),
        observed.get("native_vlan"),
        vlan_set("allowed_vlans"),
        vlan_set("active_vlans"),
        vlan_set("forwarding_vlans"),
        observed.get("failure_reason"),
    )


def trunk_transition_payload(
    observed: dict[str, object],
) -> dict[str, object]:
    """Keep the observed facts of one round, without the decided fields."""
    payload = {
        key: observed.get(key)
        for key in (
            "authoritative",
            "executed",
            "fresh_output_observed",
            "output_complete",
            "observed_device_name",
            "device_identity_provenance",
            "failure_reason",
            "raw_output",
            "row_present",
            "row_interface",
            "status",
            "native_vlan",
            "allowed_vlans",
            "active_vlans",
            "forwarding_vlans",
        )
    }
    if observed.get("verification_scope") == "configured_trunk":
        payload["verification_scope"] = "configured_trunk"
        for key in ("component_vlans", "source_link_id", "component_scope_valid"):
            payload[key] = observed.get(key)
    return payload


def observed_trunk_fields(
    observed: dict[str, object],
) -> dict[str, FieldVerificationStatus]:
    """Return a copy of the decided fields, empty when nothing was observed."""
    retained: Any = observed.get("fields")
    return dict(retained or {})


def trunk_observation_status(
    fields: dict[str, FieldVerificationStatus],
) -> ActionExecutionStatus:
    """Reduce the fields; one contradiction outweighs anything unobserved."""
    if FieldVerificationStatus.FAILED in fields.values():
        return ActionExecutionStatus.FAILED
    if fields and all(
        item is FieldVerificationStatus.VERIFIED for item in fields.values()
    ):
        return ActionExecutionStatus.VERIFIED
    return ActionExecutionStatus.UNOBSERVABLE


def trunk_observation_verified(
    observed: dict[str, object],
) -> bool:
    """Whether every field of one retained observation is verified."""
    return (
        trunk_observation_status(observed_trunk_fields(observed))
        is ActionExecutionStatus.VERIFIED
    )


def trunk_failure_dimension(
    observed: dict[str, object],
    fields: dict[str, FieldVerificationStatus],
) -> str:
    """Name the most fundamental thing the terminal observation lacks."""
    if not observed.get("executed"):
        return "EXECUTION"
    if not observed.get("fresh_output_observed"):
        return "FRESHNESS"
    if not observed.get("output_complete"):
        return "COMPLETENESS"
    if observed.get(
        "device_identity_provenance"
    ) != DeviceIdentityProvenance.CONFIRMED_UNIQUE.value or not observed.get(
        "observed_device_name"
    ):
        return "IDENTITY"
    if not observed.get("row_present"):
        return "NO_MATCHING_ROW"
    if fields.get("status") is FieldVerificationStatus.FAILED:
        return "NOT_TRUNKING"
    if fields.get("allowed_vlans") is FieldVerificationStatus.FAILED:
        return "ALLOWED_VLAN_OMISSION"
    if fields.get("active_vlans") is FieldVerificationStatus.FAILED:
        return "ACTIVE_VLAN_OMISSION"
    if fields.get("forwarding_vlans") is FieldVerificationStatus.FAILED:
        return "NON_FORWARDING"
    if FieldVerificationStatus.UNOBSERVABLE in fields.values():
        return "PARSING"
    return "NONE"


def trunk_observation_message(
    expectation: VerificationExpectation,
    observed: dict[str, object],
    fields: dict[str, FieldVerificationStatus],
    status: ActionExecutionStatus,
) -> str:
    """Explain an unverified trunk from its own terminal observation."""
    if status is ActionExecutionStatus.VERIFIED:
        return ""
    if not observed.get("authoritative"):
        return str(
            observed.get("failure_reason")
            or "Trunk evidence was not fresh, complete, and uniquely attributed."
        )
    if not observed.get("row_present"):
        return "Trunk convergence timed out."
    expected_vlans = expected_trunk_vlans(expectation)
    omissions = []
    for field_name, label in (
        ("allowed_vlans", "allowed"),
        ("active_vlans", "active"),
        ("forwarding_vlans", "forwarding"),
    ):
        if fields.get(field_name) is not FieldVerificationStatus.FAILED:
            continue
        value = observed.get(field_name)
        if isinstance(value, list):
            missing = sorted(expected_vlans - set(value))
            if missing:
                omissions.append(
                    f"{label} omitted " + ",".join(str(item) for item in missing)
                )
    return "; ".join(omissions) or "Trunk convergence timed out."
