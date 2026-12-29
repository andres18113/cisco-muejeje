"""Exercise named setup through the registered handler and both lower entry paths."""

import asyncio
import json
import secrets
from dataclasses import replace

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session
from service_entry_fixture import (
    EndpointObserver,
    IsolationPreflight,
    ManifestStore,
    RecordingServiceRuntime,
)
from service_product_simulation import SimulatedProductTransport
from test_service_mail_script_harness import SERVER, _client, _MailEngine, _needs_node
from test_sp3_named_plan import BUILD, NAME, SCOPE, _payload
from test_sp3a_scenarios import _StaticLab

from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.adapters.mcp import service_tools
from packet_tracer_mcp.application.use_cases.apply_enterprise_services import (
    ServiceInvocationBinding,
    ServiceStageRuntimes,
    TransportSelection,
    apply_enterprise_services,
)
from packet_tracer_mcp.application.use_cases.apply_services import ServiceApplicator
from packet_tracer_mcp.application.use_cases.compose_enterprise_reference import (
    compose_enterprise_reference,
)
from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    ActionExecutionStatus,
)
from packet_tracer_mcp.domain.enterprise.models.deployment import (
    EnvironmentFingerprint,
    build_deployment_manifest,
)
from packet_tracer_mcp.domain.enterprise.models.intent import EnterpriseIntent
from packet_tracer_mcp.domain.enterprise.models.service_entry import ServiceEntryRefusal
from packet_tracer_mcp.domain.enterprise.models.service_run_record import (
    SourceTreeIdentity,
)
from packet_tracer_mcp.infrastructure.execution.enterprise_service_runtime import (
    PacketTracerEnterpriseServiceRuntime,
)
from packet_tracer_mcp.infrastructure.execution.secret_resolver import (
    EnvironmentSecretResolver,
    secret_environment_name,
)
from packet_tracer_mcp.infrastructure.persistence.service_run_record_store import (
    ServiceRunRecordStore,
)

LABEL = SCOPE.upper()


class _Credentials:
    def __init__(self, refs):
        self.calls = []
        self.values = {
            secret_environment_name(ref): secrets.token_hex(16) for ref in refs
        }
        self.resolver = EnvironmentSecretResolver(self.values)

    def resolve(self, reference):
        self.calls.append(reference)
        return self.resolver.resolve(reference)


class _Case:
    def __init__(self, tmp_path):
        self.lab = sp3a_fixture(1, BUILD, SCOPE)
        self.intent = EnterpriseIntent.model_validate(_payload(self.lab))
        self.env = EnvironmentFingerprint(
            backend_version=BUILD,
            bridge_transport="http",
            runtime_mode="logical-workspace",
        )
        self.manifest = build_deployment_manifest(
            self.lab.topology,
            list(self.lab.inventory),
            fingerprint=self.env,
            deployment_id=self.lab.manifest.deployment_id,
        )
        result = compose_enterprise_reference(
            self.intent,
            packet_tracer_version=BUILD,
            deployment_manifest=self.manifest,
            services=True,
            service_capabilities=self.lab.service_capabilities,
        )
        assert not result.issues
        self.plan = result.services
        self.secrets = _Credentials(self.lab.secret_refs)
        self.config = _StaticLab(targets=list(self.lab.inventory))
        self.runtime = RecordingServiceRuntime(list(self.lab.inventory))
        self.store = ServiceRunRecordStore(tmp_path)
        self.admissions = []
        self.binding = ServiceInvocationBinding(
            runtimes=ServiceStageRuntimes(
                configuration=self.config, services=self.runtime
            ),
            record_store=self.store,
            environment_fingerprint=self.env,
            transport_selection=TransportSelection("http"),
            source_tree=SourceTreeIdentity(sha="a" * 40, tree="b" * 40, dirty=False),
            endpoint_observer=EndpointObserver(address=""),
            secret_resolver=self.secrets,
            effect_admission=lambda closure: self.admissions.append(closure) or "",
        )
        self.label = LABEL

    def arguments(self):
        return dict(
            intent_json=self.intent.model_dump_json(exclude_defaults=True),
            deployment_id=self.manifest.deployment_id,
            packet_tracer_version=BUILD,
            run_label=self.label,
        )

    def run(self, *, eager=False, catalog=None):
        binding = self.binding
        options = dict(session_factory=lambda: binding)
        if eager:
            options = dict(
                runtimes=binding.runtimes,
                record_store=self.store,
                environment_fingerprint=self.env,
                transport_selection=binding.transport_selection,
                endpoint_observer=binding.endpoint_observer,
                source_tree=binding.source_tree,
                secret_resolver=self.secrets,
                effect_admission=binding.effect_admission,
            )
        return apply_enterprise_services(
            **self.arguments(),
            capability_catalog=catalog,
            **options,
            manifest_store=ManifestStore(manifest=self.manifest),
            import_preflight=IsolationPreflight(),
        )

    def pin(self):
        from packet_tracer_mcp.application.use_cases.named_mail_trial import (
            named_setup_permit,
        )

        return named_setup_permit(
            self.intent, self.plan, self.manifest, self.binding.source_tree, LABEL
        )

    def untouched(self):
        assert not self.secrets.calls
        assert not self.config.applied
        assert not self.runtime.applied


@pytest.mark.parametrize("eager", [True, False])
def test_no_implicit_permission_even_with_a_generic_closure_guard(tmp_path, eager):
    """Neither entry can infer authority from ordinary P07 capabilities."""
    case = _Case(tmp_path)
    result = case.run(eager=eager)
    assert result.refusal_code is ServiceEntryRefusal.EFFECT_SCOPE_NOT_ADMITTED
    case.untouched()


@pytest.mark.parametrize("handoff", ["missing", "boolean", "issuer_pin"])
def test_no_direct_nominal_application(tmp_path, handoff):
    """A copied plan with a valid semantic hash grants no authority."""
    case = _Case(tmp_path)
    handoffs = {"missing": None, "boolean": True, "issuer_pin": case.pin()}
    result = ServiceApplicator(case.runtime).apply(
        case.plan,
        actual_source_topology_hash=case.manifest.physical_topology_hash,
        actual_source_configuration_hash=case.plan.source_configuration_hash,
        foundational_statuses={
            item.id: ActionExecutionStatus.VERIFIED
            for item in case.plan.foundational_requirements
        },
        deployment_manifest=case.manifest,
        named_setup=handoffs[handoff],
        capabilities=case.lab.service_capabilities,
    )
    assert any("named" in str(x).lower() for x in result.preflight_errors)
    case.untouched()


@pytest.mark.parametrize(
    "fault",
    [
        "digest",
        "issuer_exception",
        "issuer_bool",
        "issuer_missing",
        "authority",
        "identity",
        "runtime_identity",
        "label",
        "dirty",
        "tree",
        "sha",
        "channel",
        "environment",
        "closure",
        "closure_veto",
        "closure_drift",
        "closure_none",
        "closure_false",
        "intent",
        "ordinary",
    ],
)
def test_private_permit_drift_never_resolves_a_secret(tmp_path, fault):
    """Even an altered byte outside the service plan must invalidate the private pin."""
    case = _Case(tmp_path)
    permit = case.pin()

    def reader():
        if fault == "issuer_exception":
            raise RuntimeError("hidden diagnostic")
        if fault == "issuer_bool":
            return True
        if fault == "issuer_missing":
            return None
        return permit

    if fault == "digest":
        permit = replace(permit, digest="0" * 64)
    if fault == "authority":
        permit = replace(permit, scope="sp3c-name-a1-990002")
    if fault == "identity":
        case.manifest.deployment_id = "qualification/sp3c-name-a1-990002"
    if fault == "runtime_identity":
        case.manifest.bindings[0].runtime_identifier = "foreign-runtime"
    if fault == "label":
        case.label = "OTHER"
    if fault == "dirty":
        case.binding.source_tree.dirty = True
    if fault == "tree":
        case.binding.source_tree.tree = "d" * 40
    if fault == "sha":
        case.binding.source_tree.sha = "c" * 40
    if fault == "channel":
        case.binding = replace(
            case.binding, transport_selection=TransportSelection("file")
        )
    if fault == "environment":
        case.binding = replace(
            case.binding,
            environment_fingerprint=case.env.model_copy(
                update={"runtime_mode": "other"}
            ),
        )
    if fault == "closure":
        case.binding = replace(case.binding, effect_admission=None)
    if fault == "closure_veto":
        case.binding = replace(case.binding, effect_admission=lambda _: "no")
    if fault == "closure_drift":

        def swap(_):
            case.manifest.bindings[0].runtime_identifier = "replacement"
            return ""

        case.binding = replace(case.binding, effect_admission=swap)
    if fault == "closure_none":
        case.binding = replace(case.binding, effect_admission=lambda _: None)
    if fault == "closure_false":
        case.binding = replace(case.binding, effect_admission=lambda _: False)
    if fault == "intent":
        case.intent.metadata["unrelated"] = "drift"
    if fault == "ordinary":
        case.intent.sites[0].services[0].metadata.clear()
    case.binding = replace(case.binding, named_setup_reader=reader)
    result = case.run()
    assert result.refusal_code is not ServiceEntryRefusal.NONE
    assert "hidden diagnostic" not in result.model_dump_json()
    case.untouched()


async def _through_client(mcp, arguments):
    async with create_connected_server_and_client_session(mcp) as client:
        tools = (await client.list_tools()).tools
        [tool] = tools
        assert tool.name == "pt_apply_enterprise_services"
        assert set(tool.inputSchema["properties"]) == set(arguments)
        result = await client.call_tool(tool.name, arguments)
    assert not result.isError
    return result.content[0].text


@pytest.mark.parametrize(
    "authorized,drift", [(False, False), (True, False), (True, True)]
)
def test_registered_setup_only_reads_configured_names(
    monkeypatch, tmp_path, authorized, drift
):
    """Run the generated setters and independent getter scripts under Node."""
    _needs_node()
    case = _Case(tmp_path)
    engine = _MailEngine()
    engine.state["devices"] = {
        case.lab.mail_host: engine.state["devices"][SERVER],
        **{name: _client() for name in case.lab.clients},
    }
    bridge = SimulatedProductTransport(tmp_path, list(case.lab.inventory))

    def dispatch(script, timeout):
        if 'getProcess("DnsClient")' in script:
            bridge.resolvers = {
                item.device_name: item.dns_server
                for item in case.config.rendered
                if hasattr(item, "dns_server")
            }
            return bridge.dispatch_and_wait(script, timeout)
        if "var cp=d&&typeof d.getCommandPrompt" in script:
            reply = bridge.dispatch_and_wait(script, timeout)
            if (
                "var started=false" not in script
                and bridge.last_dns_command == "ping " + NAME
            ):
                server = engine.state["devices"][case.lab.mail_host]
                target = server["DnsServer"]["entries"][NAME]
                text = (
                    "C:\\>"
                    + bridge.last_dns_command
                    + "\nPinging "
                    + target
                    + " with 32 bytes of data:\nPackets: Sent = 4, Received = 4, Lost = 0"
                )
                return replace(reply, body=json.dumps({"found": True, "output": text}))
            return reply
        if drift and "out.fields=" in script and case.lab.clients[1] in script:
            engine.client(case.lab.clients[1])["pop3"] = "other.test"
        return engine.dispatch_and_wait(script, timeout)

    runtime = PacketTracerEnterpriseServiceRuntime(
        lambda: [target.model_dump(mode="json") for target in case.lab.inventory],
        lambda script, timeout: None,
        dispatch_and_wait=dispatch,
        secret_resolver=case.secrets,
        mail_timeout_seconds=0.0,
    )
    permit = case.pin()
    case.binding = replace(
        case.binding,
        runtimes=ServiceStageRuntimes(configuration=case.config, services=runtime),
        named_setup_reader=(lambda: permit) if authorized else None,
    )
    mcp = FastMCP("private-names")

    def unused(*args):
        raise AssertionError("outside bound session")

    monkeypatch.setattr(
        service_tools, "ImportIsolationPreflight", lambda _: IsolationPreflight()
    )
    service_tools.register_service_tools(
        mcp,
        send_and_wait=unused,
        dispatch_and_wait=unused,
        send_payload=unused,
        query_inventory=unused,
        pick_channel=unused,
        observe_environment=unused,
        manifest_store_factory=lambda: ManifestStore(manifest=case.manifest),
        record_store_factory=lambda: case.store,
        session_factory_override=lambda: case.binding,
    )
    answer = asyncio.run(_through_client(mcp, case.arguments()))
    record = case.store.load(case.manifest.deployment_id, json.loads(answer)["run_id"])
    if not authorized:
        assert record.refusal_code is ServiceEntryRefusal.EFFECT_SCOPE_NOT_ADMITTED
        case.untouched()
        assert not engine.scripts
        return
    assert record.refusal_code is ServiceEntryRefusal.NONE
    assert len(case.admissions) == 1
    assert record.service_semantic_hash == case.plan.semantic_hash
    assert not (
        engine.state["sends"] or engine.state["forbidden_calls"] or record.nonces
    )
    if any(
        value in text
        for text in (answer, record.model_dump_json())
        for value in case.secrets.values.values()
    ):
        pytest.fail("A synthetic credential reached the reply or record")
    observations = [
        check
        for client in record.clients
        for service in client.results.values()
        for check in service.checks
        if check.kind.value == "email_client_state"
    ]
    dns = [
        (check.kind.value, check.status.value, check.failure_code.value)
        for client in record.clients
        for service in client.results.values()
        for check in service.checks
        if check.kind.value.startswith(("client_dns_", "dns_"))
    ]
    assert len(dns) == 6 and all(status == "verified" for _, status, _ in dns), dns
    assert len(observations) == 2
    assert sum(x.status is ActionExecutionStatus.VERIFIED for x in observations) == (
        1 if drift else 2
    )
    if not drift:
        for pc in case.lab.clients:
            user = engine.client(pc)
            assert user["smtp"] == user["pop3"] == NAME


@pytest.mark.parametrize("reuse", ["original", "alias", "wrong_source"])
def test_one_issuer_answer_must_not_authorize_a_second_session(tmp_path, reuse):
    """A rejected closure consumes the attempted in-memory permission."""
    first = _Case(tmp_path / "first")
    permit = first.pin()
    if reuse == "wrong_source":
        first.binding = replace(
            first.binding,
            source_tree=SourceTreeIdentity(sha="c" * 40, tree="b" * 40, dirty=False),
        )
    first.binding = replace(
        first.binding,
        named_setup_reader=lambda: permit,
        effect_admission=lambda _: "stop",
    )
    assert first.run().refusal_code is ServiceEntryRefusal.EFFECT_SCOPE_NOT_ADMITTED
    first.untouched()
    second = _Case(tmp_path / "second")
    assert second.pin() == permit
    repeated = replace(permit) if reuse == "alias" else permit
    second.binding = replace(second.binding, named_setup_reader=lambda: repeated)
    assert second.run().refusal_code is ServiceEntryRefusal.EFFECT_SCOPE_NOT_ADMITTED
    second.untouched()


def test_carried_marker_outside_smtp_never_falls_back_to_ip(tmp_path):
    """A malformed private request cannot silently reach the older IP route."""
    case = _Case(tmp_path)
    smtp = case.intent.sites[0].services[0]
    case.intent.metadata = smtp.metadata
    smtp.metadata = {}
    assert case.run().refusal_code is not ServiceEntryRefusal.NONE
    case.untouched()


def test_named_setup_never_uses_injected_service_records(tmp_path):
    """An issuer cannot promote even a copy of the measured catalog."""
    case = _Case(tmp_path)
    permit = case.pin()
    case.binding = replace(case.binding, named_setup_reader=lambda: permit)
    result = case.run(catalog=lambda _: case.lab.service_capabilities)
    assert result.refusal_code is ServiceEntryRefusal.EFFECT_SCOPE_NOT_ADMITTED
    case.untouched()


@pytest.mark.parametrize(
    "replay", ["accepted", "refused", "altered", "copy", "replacement", "interrupted"]
)
def test_named_setup_execution_has_a_single_closure_decision(
    tmp_path, replay, monkeypatch
):
    """A repeated or copied handoff cannot arm another boundary."""
    from copy import copy

    from packet_tracer_mcp.application.use_cases.named_mail_trial import (
        authorize_named_setup,
        consume_named_setup,
    )

    case = _Case(tmp_path)
    closures = []

    def capture(closure):
        closures.append(closure)
        return "stop"

    case.binding = replace(
        case.binding, named_setup_reader=case.pin, effect_admission=capture
    )
    assert case.run().refusal_code is ServiceEntryRefusal.EFFECT_SCOPE_NOT_ADMITTED
    case.untouched()
    (closure,) = closures
    permit = case.pin()
    execution = authorize_named_setup(
        case.intent,
        case.plan,
        case.manifest,
        case.binding.source_tree,
        LABEL,
        channel="http",
        reader=lambda: permit,
        guarded=True,
        default_catalogs=True,
    )
    assert execution is not None
    changed = (
        closure.model_copy(update={"transport": "file"})
        if replay == "altered"
        else closure
    )

    def interrupted(*args):
        raise ValueError("unreadable")

    with monkeypatch.context() as faults:
        if replay == "interrupted":
            faults.setattr(type(execution), "matches", interrupted)
        decision = execution.admit_closure(
            changed, "stop" if replay == "refused" else "", case.plan, case.manifest
        )
    accepted = replay not in ("refused", "altered", "interrupted")
    assert (decision == "") is accepted
    alias = (
        copy(execution)
        if replay == "copy"
        else replace(execution)
        if replay == "replacement"
        else execution
    )
    assert consume_named_setup(execution, case.plan, case.manifest) is accepted
    assert consume_named_setup(alias, case.plan, case.manifest) is False
    assert alias.admit_closure(closure, "", case.plan, case.manifest)
    assert consume_named_setup(alias, case.plan, case.manifest) is False
    case.untouched()
