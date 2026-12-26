"""Exercise independent listeners through compiled SP-4 commands on the Node engine."""

import json

import pytest
from service_qualification_engine import NodeEngine, NodeEngineTransport

from packet_tracer_mcp.adapters.cli.sp4_fixtures import SERVER_PT_BUILD, sp4_fixture
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ServiceVerificationKind as Kind,
)
from packet_tracer_mcp.domain.enterprise.models.service_runtime import ObservationFact
from packet_tracer_mcp.infrastructure.execution.enterprise_service_runtime import (
    PacketTracerEnterpriseServiceRuntime,
)

# Instrument only the offline engine. Observe property access before the method
# can throw, even when the generated script catches and suppresses that error.
_MONITOR = r"""
const net = ipc.network();
const server = net.getDevice(cfg.server);
const pc = net.getDevice(cfg.pc);
const dns = server.getProcess("DnsServer");
dns.setEnable(true);
dns.addARecordToNameServerDb(cfg.hostname, cfg.ip);
configurePcIp(cfg.server,false,cfg.ip,"255.255.255.0","","","FastEthernet0");
configurePcIp(cfg.pc,false,"198.51.100.3","255.255.255.0","",cfg.ip,"FastEthernet0");
server.getProcess("HttpServer").setEnable(cfg.http);
server.getProcess("HttpsServer").setHttpsEnable(cfg.https);
const audit = globalThis.listenerAudit = {handles:[], members:[], starts:[], releases:[]};
const handles = new WeakMap();
const original = server.getProcess;
server.getProcess = name => {
  audit.handles.push(name);
  const target = original(name);
  if (!handles.has(target)) {
    handles.set(target, new Proxy(target, {get(obj, member) {
      audit.members.push(member);
      return obj[member];
    }}));
  }
  return handles.get(target);
};
const getManager = pc.getProcess;
pc.getProcess = name => {
  const manager = getManager(name);
  const create = manager.createClient, remove = manager.deleteClient;
  manager.createClient = () => {
    const client = create(), go = client.go;
    client.go = url => {
      audit.starts.push([client.id, url, client.isHttps()]);
      return go(url);
    };
    return client;
  };
  manager.deleteClient = client => {audit.releases.push(client.id); remove(client);};
  return manager;
};
reportResult("ready");
"""


@pytest.fixture(scope="module")
def compiled_web():
    """Use production server writers and IP/name expectations with fresh markers."""
    fixture = sp4_fixture(1, SERVER_PT_BUILD, "offline-listener-isolation")
    plan = fixture.service_plan
    bound = plan.with_operation_nonces(
        {name: f"{i:016x}" for i, name in enumerate(plan.operation_nonce_refs(), 1)}
    )
    return fixture, bound


@pytest.mark.parametrize(
    "identity,tables",
    [("same", "shared"), ("distinct", "shared"), ("distinct", "separate")],
)
@pytest.mark.parametrize("scheme", ["https", "http"])
@pytest.mark.parametrize("peer_enabled", [False, True], ids=["peer-off", "both-on"])
def test_enabled_listener_alone_serves_its_page(
    tmp_path, compiled_web, identity, tables, scheme, peer_enabled
):
    """The other handle cannot be used, even if it would return the same page."""
    fixture, plan = compiled_web
    secure = scheme == "https"
    server = fixture.web_hosts[scheme]
    pc = fixture.clients[0]
    actions = [a for a in plan.actions if a.host_device_name == server]
    (direct,) = (
        e
        for e in plan.verification_expectations
        if e.host_device_name == server and e.kind is Kind.DIRECT_SERVICE_STATE
    )
    kinds = (
        (Kind.HTTPS_FETCH, Kind.HTTPS_BY_HOSTNAME)
        if secure
        else (Kind.HTTP_FETCH, Kind.HTTP_BY_HOSTNAME)
    )
    requests = {
        e.kind: e
        for e in plan.verification_expectations
        if e.host_device_name == server and e.client_device_name == pc
    }
    ip = requests[kinds[0]].expected["address"]
    hostname = requests[kinds[1]].expected["hostname"]
    config = dict(
        server=server,
        pc=pc,
        ip=ip,
        hostname=hostname,
        http=not secure or peer_enabled,
        https=secure or peer_enabled,
    )
    engine = NodeEngine(
        tmp_path, https_identity=identity, page_tables=tables, dns_server_stub=True
    )
    try:
        engine.seed_device(server, "Server-PT")
        engine.seed_device(pc, "PC-PT")
        assert (
            engine.evaluate("const cfg=" + json.dumps(config) + ";" + _MONITOR)
            == "ready"
        )
        wire = NodeEngineTransport(engine)
        runtime = PacketTracerEnterpriseServiceRuntime(
            list,
            wire.send_and_wait,
            dispatch_and_wait=wire.dispatch_and_wait,
            http_timeout_seconds=0,
        )
        enabled, written = runtime.apply_actions(actions)
        assert enabled.postcondition.value == "satisfied"
        assert written.attempted and written.postcondition.value == "satisfied"
        assert runtime.verify(direct).observation is ObservationFact.OBSERVED
        starts = []
        for index, (kind, target) in enumerate(
            zip(kinds, (ip, hostname), strict=True), 1
        ):
            result = runtime.verify(requests[kind])
            assert result.status is ActionExecutionStatus.VERIFIED
            assert (
                result.fresh_evidence and result.observation is ObservationFact.OBSERVED
            )
            assert result.observed["marker"] == direct.expected["marker"]
            assert result.observed["released"] == "released"
            assert engine.snapshot()["live_clients"] == 0
            starts.append([f"client-{index}", f"{scheme}://{target}/", secure])
        audit = json.loads(
            engine.evaluate("reportResult(JSON.stringify(listenerAudit));")
        )
        assert set(audit["handles"]) == {"HttpsServer" if secure else "HttpServer"}
        flag, setter = (
            ("isHttpsEnabled", "setHttpsEnable")
            if secure
            else ("isEnabled", "setEnable")
        )
        assert set(audit["members"]) == {flag, setter, "getPage", "setPageContents"}
        assert audit["starts"] == starts
        assert audit["releases"] == [x[0] for x in starts]
        state = engine.snapshot()["servers"][server]
        assert (state["http_enabled"], state["https_enabled"]) == (
            config["http"],
            config["https"],
        )
    finally:
        engine.close()
