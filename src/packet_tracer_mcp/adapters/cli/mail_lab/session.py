"""Product orchestration of one approved disposable mail exchange."""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict

from packet_tracer_mcp.adapters.cli.mail_dhcp import PacketTracerMailDhcp
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import mail_exchange_fixture
from packet_tracer_mcp.application.use_cases.mail_flow import (
    Refused,
    Reservations,
    digest,
    require,
)
from packet_tracer_mcp.domain.enterprise.models.physical_deployment import (
    PhysicalWorkspaceObservation,
    physical_workspace_restoration_matches,
)
from packet_tracer_mcp.domain.enterprise.services.mail_dhcp import MailDhcpError
from packet_tracer_mcp.infrastructure.execution.bridge_token import token_path
from packet_tracer_mcp.infrastructure.execution.mail_lab import graph
from packet_tracer_mcp.infrastructure.execution.product_channel import (
    FixedChannelProductTransport,
)

from . import setup
from .delivery import deliver, native_receipt
from .projection import project
from .routing import verify_routes
from .transport import Wire

_REALTIME = (
    "reportResult(JSON.stringify({real:ipc.simulation().isSimulationMode()===false}));"
)


class Workspace:
    """Require exact, witnessed changes to the empty space and no others."""

    def __init__(self, f, wire, reserve, commit):
        """Own only devices attributed to this job, in creation order."""
        self.f = f
        self.wire = wire
        self.reserve = reserve
        self.commit = commit
        self.physical = graph.Topology(wire.send_and_wait)
        self.devices = []
        self.links = []
        self.configured = False
        self.baseline: PhysicalWorkspaceObservation | None = None
        self.state: PhysicalWorkspaceObservation | None = None

    def _real(self):
        require(
            json.loads(self.wire.send_and_wait(_REALTIME, 5)).get("real") is True,
            "simulation_mode",
        )
        require(
            self.wire.http.drained() and self.wire.channel.token == persisted_token(),
            "channel_changed",
        )

    def _change(self, state, kind, item, index):
        require(
            not self.wire.pending and self.reserve(f"{kind}-{index}"),
            "pending_workspace_effect",
        )
        self.wire.pending = True
        after = self.physical.change(state, kind, item)
        self.wire.pending = False
        return after

    def deploy(self):
        """Prove the fresh blank baseline and the exact physical graph."""
        initial = self.physical.observe_workspace()
        self._real()
        require(
            initial.safe_for_disposable_mutation
            and graph.same_graph(
                initial, [], [], tuple(initial.backend_managed_devices)
            ),
            "unusable_baseline",
        )
        self.baseline = self.state = initial
        for i, device in enumerate(self.f.topology.devices):
            self.state = self._change(self.state, "device", device, i)
            self.devices.append(device)
        for i, link in enumerate(self.f.topology.links):
            self.state = self._change(self.state, "link", link, i)
            self.links.append(link)
        current = self.check()
        self.commit(
            "physical",
            dict(
                devices=len(self.devices),
                links=len(self.links),
                managed=len(current.backend_managed_devices),
            ),
        )
        return current

    def check(self):
        """Allow only the exact E5 subinterfaces after the setup record was verified."""
        actual = self.physical.observe_workspace()
        self._real()
        projected = actual.model_copy(
            update={"devices": list(project(self.f, actual.devices, self.configured))}
        )
        require(
            self.state is not None
            and graph.same_graph(
                actual,
                self.devices,
                self.links,
                tuple(self.state.backend_managed_devices),
            )
            and graph.residual(self.state, projected, {d.name for d in self.devices}),
            "workspace_drift",
        )
        return actual

    def remove(self):
        """Remove only the devices still proved present. Require two independent readings."""
        self.wire.cleanup()
        if self.baseline is None:
            raise Refused("no_baseline")
        current = self.check()
        for i, device in enumerate(reversed(self.devices)):
            current = self._change(current, "remove", device, i)
        for i in (1, 2):
            restored = self.physical.observe_workspace()
            self._real()
            require(
                graph.residual(current, restored, set())
                and physical_workspace_restoration_matches(self.baseline, restored),
                "restoration",
            )
            self.commit(
                "restored", {"ordinal": i, "baseline_matches": True, "real_time": True}
            )
        return 2


def persisted_token():
    """Read without provisioning a credential or making it available to MCP callers."""
    return graph.persisted(token_path())


def _phase(grant, f, wire, workspace, directory, launch, ticks, reserve, commit, stage):
    n = len(f.clients)
    accounts, _ = setup.layout(f, n)
    plan = grant.limit.plan(grant.job)
    require(plan.validate().is_valid and len(plan.sites) == n, "traffic_plan")
    qt = native_receipt()
    target = qt.NativeTarget(
        launch["pid"],
        ticks,
        launch["document_handle"],
        launch["log_handle"],
        directory / "CANCEL",
    )
    target.validate()
    fixed = FixedChannelProductTransport("http", wire)
    stage("deploy")
    deployed = workspace.deploy()
    manifest = setup.manifest_for(f, fixed)
    graph.physical(deployed, manifest)

    def record(label, data):
        # Keep selected diagnostic facts private and hash raw lease and route samples.
        if label in {
            "qt_receipt",
            "mail_snapshot",
            "service_result",
            "durable",
            "routing_stop",
            "routing_gate",
            "routing_ping",
        }:
            commit(label, data)
        else:
            commit("observation", {"label": label, "sha256": digest(data)})

    dhcp = None
    samples = []
    if grant.limit.dhcp:
        dhcp = PacketTracerMailDhcp.from_plan(
            f.configuration_plan,
            f.clients,
            f.mail_host,
            inventory=tuple(f.inventory),
            dispatch_and_wait=wire.dispatch_and_wait,
            guard=wire.guard,
            reserve=reserve,
            record=record,
        )

    def leases(phase):
        if dhcp is None:
            return
        observed = dhcp.activate() if phase == "acquired" else dhcp.observe()
        rows = [
            {k: v for k, v in asdict(item).items() if k not in {"mac", "lease_mac"}}
            for item in observed
        ]
        samples.append(rows)
        commit("leases", dict(phase=phase, clients=rows))

    transitions: list[bool] = []

    def before_mail():
        require(not transitions, "duplicate_e6_boundary")
        transitions.append(True)
        if dhcp is not None:
            stage("dhcp")
            leases("acquired")
        stage("mail_accounts")
        require(reserve("configure-e6"), "no_e6")

    stage("network")
    require(reserve("configure-e5"), "no_e5")
    wire.pending = True
    resolver, setup_hash = setup.configure(
        f, manifest, fixed, wire, grant, directory, before_mail, record
    )
    require(transitions == [True], "missing_e6")
    workspace.configured = True
    workspace.check()
    wire.pending = False
    leases("accounts_configured")
    stage("routes")
    leases_by_pc = (
        {row["client"]: row["ipv4"] for row in samples[-1]} if samples else None
    )
    routes = verify_routes(
        f,
        wire,
        tuple(deployed.backend_managed_devices),
        reserve,
        record,
        leased=leases_by_pc,
    )
    require(routes.get("pings") == n and not wire.pending, "routes_unconfirmed")
    stage("exchange")
    result = deliver(
        plan, f, accounts, resolver, wire, reserve, target, qt, leases, commit, record
    )
    leases("final")
    if dhcp is not None:
        require(len(samples) == 3 + 2 * (plan.count + n), "lease_coverage")
        result.update(
            dhcp="VERIFIED",
            lease_samples=len(samples),
            initial_leases=samples[0],
            leases=samples[-1],
        )
    result.update(configured=n, setup_sha256=setup_hash, routes=routes)
    return result


def run(grant, guard, cutoff, launch, ticks, directory, commit):
    """Keep cleanup independent of success and retain custody on an unresolved effect."""
    start = time.monotonic()
    f = mail_exchange_fixture(len(grant.limit.sites), grant.job)
    wire = Wire(guard, cutoff, grant.limit.calls)
    reserve = Reservations(commit, wire.guard)
    workspace = Workspace(f, wire, reserve, commit)

    def stage(name):
        commit(
            "stage",
            dict(
                name=name, calls=wire.calls, seconds=round(time.monotonic() - start, 2)
            ),
        )

    stage("http")
    wire.open()
    result = {}
    try:
        try:
            result = _phase(
                grant,
                f,
                wire,
                workspace,
                directory,
                launch,
                ticks,
                reserve,
                commit,
                stage,
            )
        except Exception as exc:
            reason = type(exc).__name__
            if isinstance(exc, (Refused, MailDhcpError)) and re.fullmatch(
                "[a-zA-Z0-9_ ]{1,75}", str(exc)
            ):
                reason = str(exc).replace(" ", "_").lower()
            commit("failure", {"reason": reason})
        stage("cleanup")
        result["restorations"] = workspace.remove()
    finally:
        result["http_closed"] = wire.close()
    result.update(calls=wire.calls, seconds=round(time.monotonic() - start, 2))
    return result
