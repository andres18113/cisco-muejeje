"""Check shared CP-SCALE identities using only synthetic preflight readings."""

from __future__ import annotations

import json
from dataclasses import replace
from subprocess import CompletedProcess
from unittest.mock import Mock

import pytest

from packet_tracer_mcp.application.cp_scale_live import admission, contracts
from packet_tracer_mcp.infrastructure.catalog.cp_scale_qualification_policy import (
    packet_tracer_cp_scale_qualification_policy,
)
from packet_tracer_mcp.infrastructure.execution.cp_scale_live_preflight import (
    PowerShellPacketTracerProcessReader,
)
from packet_tracer_mcp.infrastructure.execution.live_environment_preflight import (
    packet_tracer_process_error,
)

_BUILD = "9.0.1.0858"
_OWNER = {
    "ProcessName": "PacketTracer",
    "Id": 101,
    "MainWindowHandle": 0,
    "ProductVersion": "",
    "FileVersion": _BUILD,
    "Path": "C:/synthetic/PacketTracer.exe",
    "ParentProcessId": 42,
    "CommandLine": "PacketTracer.exe",
}
_HELPER = dict(
    _OWNER,
    Id=102,
    ParentProcessId=101,
    CommandLine="PacketTracer.exe --progress-bar-server",
)


def _observe(helper: dict[str, object]):
    command = Mock(
        return_value=CompletedProcess(
            [],
            0,
            stdout=json.dumps([_OWNER, helper]),
            stderr="",
        )
    )
    reader = PowerShellPacketTracerProcessReader(run_command=command, timeout_seconds=5)
    command.assert_not_called()
    observation = reader.read(timeout_seconds=3)
    command.assert_called_once()
    assert command.call_args.kwargs["timeout"] == 3
    return observation


def test_reader_projects_only_an_owned_receiver_to_the_process_policy():
    """Use the file version when the owner has no product version or window."""
    observed = _observe(_HELPER)
    assert not observed.error
    (owner,) = observed.processes
    assert owner.coherent
    fields = admission.process_record_mapping(owner)
    assert list(fields) == [
        "ProcessName",
        "Id",
        "MainWindowHandle",
        "ProductVersion",
        "FileVersion",
        "Path",
    ]
    assert fields == {key: _OWNER[key] for key in fields}
    assert packet_tracer_process_error([fields], _BUILD) == ""
    conflicting = admission.process_record_mapping(
        replace(owner, executable_path="C:/other.exe")
    )
    assert "identity is ambiguous" in packet_tracer_process_error(
        [fields, conflicting], _BUILD
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"ParentProcessId": 0},
        {"Path": "C:/other.exe"},
        {"Path": None},
        {"CommandLine": False},
        {"ProductVersion": 99},
    ],
)
def test_invalid_helper_cannot_leave_partial_owner_evidence(changes):
    """Stop before classifying an invalid helper as a harmless background process."""
    result = _observe(dict(_HELPER, **changes))
    assert result.processes == ()
    assert result.error.startswith(
        "Packet Tracer process inspection failed: ValueError:"
    )


def test_policy_matches_only_the_declared_build_and_preserves_enum_rendering():
    """Preserve status values, string rendering and exact policy binding."""
    policy = packet_tracer_cp_scale_qualification_policy(_BUILD)
    assert policy.call_behavior is contracts.CPScaleQualificationStatus.UNQUALIFIED
    assert contracts.qualification_policy_describes(
        policy,
        backend=policy.backend,
        backend_version=_BUILD,
    )
    assert not contracts.qualification_policy_describes(
        policy,
        backend=policy.backend,
        backend_version=_BUILD + "9",
    )
    for value in [
        contracts.CPScaleCheckState.NOT_RUN,
        contracts.CPScaleQualificationStatus.QUALIFIED,
        contracts.CPScalePreflightOutcome.REJECTED,
    ]:
        assert str(value) == f"{value}" == f"{type(value).__name__}.{value.name}"
        assert json.dumps(value) == json.dumps(value.value)


def test_preflight_ports_keep_legacy_objects_and_adapter_results_identical():
    """Preserve type and function identity at both sides of the preflight boundary."""
    from packet_tracer_mcp.application import cp_scale_live
    from packet_tracer_mcp.application.cp_scale_live import process_identity
    from packet_tracer_mcp.application.ports import cp_scale_preflight as ports
    from packet_tracer_mcp.domain.enterprise.models import (
        cp_scale_preflight as evidence,
    )
    from packet_tracer_mcp.domain.enterprise.models import cp_scale_topology
    from packet_tracer_mcp.domain.enterprise.services import (
        cp_scale_admission as decisions,
    )

    for name in (
        "CPScaleBackendQualificationPolicy",
        "CPScaleCallObservabilityEvidence",
        "CPScaleCheckState",
        "CPScaleImportIsolationEvidence",
        "CPScaleLiveAuthorizationEvidence",
        "CPScaleLiveSessionIdentity",
        "CPScalePreflightOutcome",
        "CPScaleProcessEvidence",
        "CPScaleProcessRecord",
        "CPScaleQualificationStatus",
        "CPScaleRepositoryEvidence",
        "CPScaleRuntimeEvidence",
    ):
        assert (
            getattr(cp_scale_live, name)
            is getattr(contracts, name)
            is getattr(evidence, name)
        )
    for name in ("CPScaleLiveAuthorizationRequest", "CPScaleLiveRequest"):
        assert (
            getattr(cp_scale_live, name)
            is getattr(contracts, name)
            is getattr(ports, name)
        )
    for name in ("CPScalePreflightResult", "call_observations_required"):
        assert (
            getattr(cp_scale_live, name)
            is getattr(contracts, name)
            is getattr(decisions, name)
        )
    assert (
        contracts.qualification_policy_describes
        is decisions.qualification_policy_describes
    )
    for name in (
        "CPScaleImportIsolationObservation",
        "CPScaleProcessObservation",
        "CPScaleRepositoryObservation",
        "process_record_mapping",
    ):
        assert (
            getattr(cp_scale_live, name)
            is getattr(admission, name)
            is getattr(ports, name)
        )
    for name in (
        "CPScaleRuntimeReader",
        "CPScaleImportIsolationReader",
        "CPScaleRepositoryReader",
        "CPScaleProcessReader",
        "CPScaleCallObservabilityReader",
    ):
        assert getattr(admission, name) is getattr(ports, name)
    assert (
        decisions.packet_tracer_version_path_error
        is process_identity.packet_tracer_version_path_error
    )
    assert contracts.CPScaleCanonicalTarget is cp_scale_topology.CPScaleCanonicalTarget
    assert (
        contracts.CPScaleCanonicalTargetContract
        is cp_scale_topology.CPScaleCanonicalTargetContract
    )
    assert type(_observe(_HELPER)) is ports.CPScaleProcessObservation
