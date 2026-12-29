"""Verify E5 expectations against Packet Tracer's own device objects."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping

from ...domain.enterprise.models.configuration import VerificationExpectation
from ...domain.enterprise.models.configuration_runtime import (
    ConvergenceReport,
    FieldVerificationStatus,
    RuntimeVerification,
)
from ...domain.enterprise.models.discovery import DeviceInitializationState
from .access_port_decision import (
    AccessPortClaim,
    access_port_read_js,
    decide_access_port,
)
from .verification_outcomes import (
    ConvergenceWait,
    action_outcome,
    expected_integer,
    field_outcome,
    unobservable_verification,
)


def read_json_object(
    send_and_wait: Callable[[str, float], str | None], js: str, timeout: float
) -> dict:
    """Return the script's JSON object, or why there is none to inspect."""
    raw = send_and_wait(js, timeout)
    if raw is None:
        return {
            "found": False,
            "configuration_channel": False,
            "failure_reason": "timeout",
        }
    if raw.startswith(("ERROR:", "PT_ERROR:")):
        return {
            "found": False,
            "configuration_channel": False,
            "failure_reason": raw,
        }
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        return {
            "found": False,
            "configuration_channel": False,
            "failure_reason": "malformed_json",
        }
    return (
        value
        if isinstance(value, dict)
        else {
            "found": False,
            "configuration_channel": False,
            "failure_reason": "non_object_json",
        }
    )


def hostname_from_prompt(prompt: str) -> str:
    """Return the name in one complete EXEC prompt, or nothing."""
    match = re.fullmatch(r"([^\s()]+)[>#]", prompt.strip())
    return match.group(1) if match else ""


def hostname_from_output(output: str) -> str:
    """Return the name in the latest complete EXEC prompt, or nothing."""
    # PT 9.0.1 may expose an empty getPrompt() on a 3560 while getOutput()
    # still retains the current IOS prompt. Ignore asynchronous syslog at
    # the tail and select the latest complete EXEC prompt, never a device
    # display name or an inferred model default.
    for line in reversed(output.splitlines()):
        candidate = line.strip()
        if not candidate or candidate.startswith("%"):
            continue
        hostname = hostname_from_prompt(candidate)
        if hostname:
            return hostname
    return ""


def observed_hostname(reading: Mapping[str, object]) -> tuple[str, str]:
    """Return the device's own name and the strongest source that exposed it."""
    name = str(reading.get("hostname") or "").strip()
    if name:
        return name, "packet_tracer_device_hostname_getter"
    name = hostname_from_prompt(str(reading.get("prompt") or "").strip())
    if name:
        return name, "ios_terminal_prompt_identity"
    return (
        hostname_from_output(str(reading.get("output") or "")),
        "ios_terminal_output_prompt_identity",
    )


def hostname_read_js(device_name: str) -> str:
    """Render the read of one device's name, prompt and retained output."""
    return "".join(
        (
            "try{var d=ipc.network().getDevice(",
            json.dumps(device_name),
            ");",
            "var t=d&&typeof d.getCommandLine==='function'?d.getCommandLine():null;",
            "var hs=!!d&&typeof d.getHostName==='function';",
            "var h=hs?String(d.getHostName()):'';",
            "var p=t&&typeof t.getPrompt==='function'?String(t.getPrompt()):'';",
            "var o=t&&typeof t.getOutput==='function'?String(t.getOutput()):'';",
            "reportResult(JSON.stringify({found:!!d,terminal:!!t,",
            "hostname_supported:hs,hostname:h,prompt:p,output:o}));",
            "}catch(e){reportResult('ERROR:'+e);}",
        )
    )


def vlan_read_js(device_name: str, vlan_id: int) -> str:
    """Render the search for one VLAN number in the switch's VLAN manager."""
    return "".join(
        (
            "try{var d=ipc.network().getDevice(",
            json.dumps(device_name),
            ");",
            "var vm=d&&typeof d.getProcess==='function'?d.getProcess('VlanManager'):null;",
            "var present=false;if(vm){for(var i=0;i<vm.getVlanCount();i++){var v=vm.getVlanAt(i);",
            "if(v&&v.getVlanNumber()===",
            str(vlan_id),
            "){present=true;break;}}}",
            "reportResult(JSON.stringify({found:!!d,configuration_channel:present,present:present}));",
            "}catch(e){reportResult('ERROR:'+e);}",
        )
    )


class DeviceObjectVerification:
    """Read hostname, VLAN and switch-port state without an IOS session."""

    def __init__(
        self,
        send_and_wait: Callable[[str, float], str | None],
        *,
        wait: ConvergenceWait,
        hostname_timeout_seconds: float,
        vlan_timeout_seconds: float,
    ) -> None:
        """Bind the correlated read channel and each wait's own budget."""
        self._send_and_wait = send_and_wait
        self._wait = wait
        self._hostname_timeout = hostname_timeout_seconds
        self._vlan_timeout = vlan_timeout_seconds

    def verify_hostname(
        self,
        expectation: VerificationExpectation,
    ) -> RuntimeVerification:
        """Wait for the planned name on the getter, prompt or last output."""
        expected = str(expectation.expected["hostname"])
        last_observed: dict = {}

        def inspect() -> dict:
            current = read_json_object(
                self._send_and_wait, hostname_read_js(expectation.device_name), 3.0
            )
            actual, method = observed_hostname(current)
            current["actual_hostname"] = actual
            current["evidence_method"] = method
            current["configuration_channel"] = actual == expected
            last_observed.clear()
            last_observed.update(current)
            return current

        convergence = self._wait(inspect, timeout_seconds=self._hostname_timeout)
        actual = str(last_observed.get("actual_hostname") or "")
        evidence_method = str(
            last_observed.get("evidence_method") or "ios_terminal_prompt_identity"
        )
        if not last_observed.get("found") or not actual:
            return unobservable_verification(expectation)
        verified = (
            convergence.state is DeviceInitializationState.CONFIGURATION_READY
            and actual == expected
        )
        return RuntimeVerification(
            expectation_id=expectation.id,
            status=action_outcome(verified),
            evidence_method=evidence_method,
            fresh_evidence=True,
            fields={
                "hostname": field_outcome(verified),
            },
            message="" if verified else f"IOS prompt identity is {actual!r}.",
            convergence=ConvergenceReport(
                attempts=convergence.attempts,
                elapsed_ms=convergence.elapsed_ms,
                final_status=action_outcome(verified),
                last_observable_state=actual or "unobservable",
            ),
        )

    def verify_vlan(self, expectation: VerificationExpectation) -> RuntimeVerification:
        """Wait for the VLAN number in the switch's own VLAN manager."""
        vlan_id = expected_integer(expectation, "vlan_id")

        def inspect() -> dict:
            return read_json_object(
                self._send_and_wait, vlan_read_js(expectation.device_name, vlan_id), 3.0
            )

        convergence = self._wait(inspect, timeout_seconds=self._vlan_timeout)
        verified = convergence.configuration_channel
        return RuntimeVerification(
            expectation_id=expectation.id,
            status=action_outcome(verified),
            evidence_method="vlan_manager_object_state",
            fresh_evidence=True,
            fields={
                "vlan_id": (
                    FieldVerificationStatus.VERIFIED
                    if verified
                    else FieldVerificationStatus.FAILED
                )
            },
            convergence=ConvergenceReport(
                attempts=convergence.attempts,
                elapsed_ms=convergence.elapsed_ms,
                final_status=action_outcome(verified),
                last_observable_state="present" if verified else "absent",
            ),
        )

    def verify_access_port(
        self,
        expectation: VerificationExpectation,
    ) -> RuntimeVerification:
        """Read the port as an OBJECT, which is where this backend exposes it.

        `show interfaces <if> switchport` carries the same fields and was
        captured in the same qualification, but it pages even when limited to
        ONE interface: that capture ended at `--More--` with
        `output_complete=False`. The query is NOT in
        `_PAGINATION_QUALIFIED_QUERIES` and is not added there for
        convenience, so it cannot support a complete claim. The object read
        has no pager and returns the whole record or nothing.
        """
        claim = AccessPortClaim.of(expectation)
        observation = self._read_port(access_port_read_js(claim))
        if observation is None or observation.get("port_found") is not True:
            return unobservable_verification(
                expectation,
                message=(
                    "The switch port object could not be observed."
                    if observation is not None
                    else "The access-port read-back returned no usable observation."
                ),
                extra_fields=("switchport_mode", "device_identity"),
            )
        decision = decide_access_port(claim, observation)
        return RuntimeVerification(
            expectation_id=expectation.id,
            status=decision.status,
            evidence_method="switch_port_object_state",
            fresh_evidence=True,
            fields=decision.fields,
            message=decision.message,
        )

    def _read_port(self, js: str) -> dict | None:
        raw = self._send_and_wait(js, 6.0)
        if raw is None or raw.startswith(("ERROR:", "PT_ERROR:")):
            return None
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            return None
        return value if isinstance(value, dict) else None
