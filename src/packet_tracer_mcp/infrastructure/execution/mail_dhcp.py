"""Bind the governed mail job to SP-2 DHCP operations and census probes."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from ipaddress import IPv4Address
from pathlib import Path
from typing import Any

from ...domain.enterprise.models.configuration import (
    SetEndpointStaticAddress,
)
from ...domain.enterprise.models.configuration_runtime import (
    RuntimeConfigurationTarget,
    decide_mutation,
)
from ...domain.enterprise.models.execution import DispatchFact, ResultFact
from ...domain.enterprise.models.service_plan import (
    ConfigureServerDhcpPool,
    EnableServerDhcp,
)
from ...domain.enterprise.services.mail_dhcp import (
    POOL,
    PORT,
    MailDhcpError,
    MailDhcpPlan,
)
from ...domain.enterprise.services.service_qualification_evidence import (
    ProbeReading,
    default_pool_snapshot,
    native_policy_enabled_admitted,
    native_policy_probe_baseline_admitted,
)
from .endpoint_address_observer import PacketTracerEndpointAddressObserver
from .enterprise_service_runtime import PacketTracerEnterpriseServiceRuntime
from .import_isolation_preflight import ImportIsolationPreflight
from .service_qualification_probes import PacketTracerDhcpCensusProbes
from .transport_outcome import BridgeDispatchOutcome

Dispatch = Callable[[str, float], BridgeDispatchOutcome]
Record = Callable[[str, dict[str, Any]], bool | None]

# E5's native transition requires an unaddressed PC. Here the approved
# precondition is the original static port. Check it in the setter evaluation.
_SWITCH = """
var ok=false;
try {
  var device=ipc.network().getDevice(c.client), port=null;
  var count=device.getPortCount();
  if(typeof count!=='number'||!(count>=1&&count<=32&&count===Math.floor(count)))throw 0;
  for(var i=0;i<count;i++){
    var item=device.getPortAt(i);
    if(item&&String(item.getName())===c.port){if(port)throw 0;port=item;}
  }
  var server=ipc.network().getDevice(c.server);
  var process=server.getProcess("DhcpServerMain").getDhcpServerProcessByPortName(c.port);
  if(port&&port.isDhcpClientOn()===false&&port.getIpAddress()===c.ip&&
     port.getSubnetMask()===c.mask&&port.getMacAddress()===c.mac&&
     process&&process.isEnable()===false&&process.getPoolCount()===1&&
     process.getExcludedAddressCount()===0&&process.getPool(c.pool).getDhcpPoolName()===c.pool){
    ok=configurePcIp(c.client,true,null,null,null,null,c.port)===true&&port.isDhcpClientOn()===true;
  }
}catch(e){ok=false;}
reportResult(JSON.stringify({changed:ok}));
"""


@dataclass
class _ProbeOutcome:
    """Copy the frozen bridge result into the census probe protocol."""

    dispatch: DispatchFact
    result: ResultFact
    body: str | None
    detail: str


class PacketTracerMailDhcpPort:
    """Own every PT operation under the mail supervisor's exact callbacks."""

    def __init__(
        self,
        plan: MailDhcpPlan,
        inventory: tuple[RuntimeConfigurationTarget, ...],
        dispatch: Dispatch,
        guard: Callable[[], bool],
        reserve: Callable[[str], bool],
        record: Record,
    ) -> None:
        """Bind the read and write paths to one guarded transport."""
        self.plan = plan
        self._dispatch = dispatch
        self._guard = guard
        self._reserve = reserve
        self._record = record
        self._sequence = 0
        self._probes = PacketTracerDhcpCensusProbes(dispatch_and_wait=self._probe)
        self._server = PacketTracerEndpointAddressObserver(self._body)
        self._runtime = PacketTracerEnterpriseServiceRuntime(
            lambda: [row.model_dump(mode="json") for row in inventory],
            self._body,
            dispatch_and_wait=self._send,
        )

    def record(self, label: str, value: dict[str, Any]) -> None:
        """Sequence the sanitized records across activation and later reads."""
        self._sequence += 1
        if self._record(f"dhcp-{self._sequence:04d}-{label}", value) is False:
            raise MailDhcpError("journal_refused")

    def _send(self, script: str, timeout: float) -> BridgeDispatchOutcome:
        if self._guard() is not True:
            raise MailDhcpError("transport_not_admitted")
        result = self._dispatch(script, timeout)
        if (
            self._guard() is not True
            or result.dispatch is not DispatchFact.ACCEPTED
            or result.result is not ResultFact.CORRELATED
            or result.disposition != ""
            or not isinstance(result.body, str)
        ):
            raise MailDhcpError("uncorrelated_response")
        return result

    def _probe(self, script: str, timeout: float) -> _ProbeOutcome:
        outcome = self._send(script, timeout)
        return _ProbeOutcome(
            outcome.dispatch, outcome.result, outcome.body, outcome.detail
        )

    def _body(self, script: str, timeout: float) -> str:
        return self._send(script, timeout).body or ""

    def _admit(self, effect: str) -> None:
        if (
            self._guard() is not True
            or not ImportIsolationPreflight(Path.cwd()).ensure_isolated().isolated
            or self._reserve(effect) is not True
        ):
            raise MailDhcpError("effect_not_admitted")

    def switch(self, pc: SetEndpointStaticAddress, mac: str) -> None:
        """Guard the exact static port within the DHCP-mode evaluation."""
        if pc not in self.plan.clients:
            raise MailDhcpError("unexpected_client")
        config = dict(
            client=pc.device_name,
            port=PORT,
            ip=pc.ipv4,
            mask=pc.netmask,
            mac=mac,
            server=self.plan.server.device_name,
            pool=POOL,
        )
        script = (
            "var c="
            + json.dumps(config, separators=(",", ":"))
            + ";"
            + " ".join(_SWITCH.splitlines())
        )
        self._admit(f"dhcp-mode-PC{self.plan.names.index(pc.device_name) + 1:02d}")
        try:
            reply = json.loads(self._body(script, 10.0))
        except json.JSONDecodeError as error:
            raise MailDhcpError("missing_mode_result") from error
        changed = isinstance(reply, dict) and reply.get("changed") is True
        self.record("mode", {"client": pc.device_name, "changed": changed})
        if not changed:
            raise MailDhcpError("mode_change_unsettled")

    def apply(self, action: ConfigureServerDhcpPool | EnableServerDhcp) -> None:
        """Drive a single native SP-2 action with a new effect reservation."""
        if action not in (self.plan.pool, self.plan.enable):
            raise MailDhcpError("unexpected_server_action")
        effect = "pool" if isinstance(action, ConfigureServerDhcpPool) else "enable"
        self._admit("dhcp-" + effect)
        (row,) = self._runtime.apply_actions([action])
        self.record(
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

    @staticmethod
    def _read(answer: ProbeReading) -> Mapping[str, Any]:
        if not answer.observed or answer.cause:
            raise MailDhcpError("missing_" + answer.step)
        return answer.payload

    def check_server(self, *, initial: bool = False, enabled: bool = False) -> None:
        """Require both the static endpoint and the exact physical pool."""
        pool = self.plan.pool
        server = pool.host_device_name
        address = self._server.observe(server, PORT)
        if not (
            address.device_found
            and address.port_found
            and address.address_channel
            and address.fresh_evidence
            and address.ipv4 == self.plan.server.ipv4
            and address.netmask == pool.netmask
        ):
            raise MailDhcpError("server_address_mismatch")
        reading = self._probes.read_dhcp_server_policy(server, PORT)
        snapshot = default_pool_snapshot(
            "mail",
            reading,
            intended_pool=pool.pool_name,
            server=server,
            interface=PORT,
        )
        expected: dict[str, object] = dict(
            name=POOL,
            network=pool.network,
            mask=pool.netmask,
            gateway=pool.gateway,
            dns=pool.dns_server,
            start=pool.lease_start,
            end=pool.lease_end,
            max=pool.max_users,
        )
        if initial:
            expected.update(
                gateway="0.0.0.0",
                dns="0.0.0.0",
                start=pool.network,
                end=str(IPv4Address(pool.network) + 511),
                max=512,
            )
        admit = (
            native_policy_enabled_admitted
            if enabled
            else native_policy_probe_baseline_admitted
        )
        if not admit(
            snapshot,
            server=server,
            interface=PORT,
            expected_row=expected,
            expected_exclusions=[],
        ):
            raise MailDhcpError("server_policy_mismatch")

    def clients(self) -> Mapping[str, Any]:
        """Read all selected MACs and addresses."""
        return self._read(
            self._probes.read_dhcp_clients([(name, PORT) for name in self.plan.names])
        )

    def bindings(self) -> object:
        """Read HostIp and DnsClient independently of DHCP mode."""
        return self._read(self._probes.read_client_bindings(self.plan.names)).get(
            "clients"
        )

    def leases(self) -> Mapping[str, Any]:
        """Read exactly the positive indices the authorized pool can hold."""
        return self._read(
            self._probes.read_dhcp_lease_calibration(
                self.plan.server.device_name,
                PORT,
                [(POOL, len(self.plan.clients))],
            )
        )
