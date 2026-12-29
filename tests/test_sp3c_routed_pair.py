"""One authorized, ordered pair among six or nine configured mail clients."""

import hashlib
from dataclasses import replace
from itertools import permutations
from types import SimpleNamespace
from uuid import uuid4

import pytest
import test_service_mail_script_harness as stub
from test_sp3b5_authority import BUILD, write_setup
from test_sp3b6b_execution import _Transport, install_mail_engine

from packet_tracer_mcp.adapters.cli import mail_execution
from packet_tracer_mcp.adapters.cli.mail_execution import MailExecution, _plan
from packet_tracer_mcp.adapters.cli.mail_setup_authority import (
    mail_clients,
    verify_mail_grant,
    verify_mail_setup,
)
from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.application.ports.secret_resolver import SecretValue
from packet_tracer_mcp.application.use_cases.mail_setup import paired_mail_setup
from packet_tracer_mcp.domain.enterprise.models.configuration import (
    ConfigureStaticRoute,
    ConfigureSubinterface,
)
from packet_tracer_mcp.domain.enterprise.models.mail_authorization import (
    AccountGrant,
    MailRequest,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import ConfigureEmailClient

_PAIRS = {2: ("user04", "user01"), 3: ("user07", "user01")}
_DOMAINS = {2: "xfpopichohcle.com", 3: "xoeokhiegnmah.com"}


def _private(episode, number="45"):
    return sp3a_fixture(
        episode,
        BUILD,
        f"sp3c-a{episode}-{number}",
        private_routed_pair=_PAIRS[episode],
    )


def _clients(fixture):
    return {
        item.username: item
        for item in fixture.service_plan.actions
        if isinstance(item, ConfigureEmailClient)
    }


def _grant(fixture, manifest, pins):
    clients = _clients(fixture)
    sender, recipient = (clients[name] for name in fixture.private_routed_pair)
    return AccountGrant(
        MailRequest(
            manifest.deployment_id,
            pins["run_id"],
            str(uuid4()),
            sender.host_device_id,
            recipient.host_device_id,
            "dispatch_and_observe",
        ),
        "a" * 64,
        "b" * 64,
        pins["record_sha256"],
        manifest.semantic_hash,
        sender.host_device_name,
        "msg/" + "e" * 32,
        hashlib.sha256(sender.mail_id.encode()).hexdigest(),
        hashlib.sha256(recipient.mail_id.encode()).hexdigest(),
    )


@pytest.mark.parametrize("episode", [2, 3])
def test_silent_legacy_plan_and_private_profile_are_distinct(episode):
    """A run label alone never selects the GUI domain or adds a message operation."""
    scope = f"sp3c-a{episode}-45"
    original = sp3a_fixture(episode, BUILD, scope)
    private = _private(episode)
    assert private.domain == _DOMAINS[episode]
    assert original.domain.endswith(".lab.example")
    assert private.configuration_plan == original.configuration_plan
    assert private.topology == original.topology
    assert private.secret_refs == original.secret_refs
    assert len(private.clients) == 3 * episode
    assert len(private.service_plan.actions) == 2 + 6 * episode
    assert private.service_plan.semantic_hash != original.service_plan.semantic_hash
    assert original.private_routed_pair is None
    assert _private(episode, "000001").domain != private.domain


@pytest.mark.parametrize("episode", [2, 3])
def test_private_scope_is_not_an_alias_for_a_historical_a1(tmp_path_factory, episode):
    """No historical A1 profile may occupy a future routed authorization scope."""
    scope = f"sp3c-a{episode}-45"
    old = sp3a_fixture(1, BUILD, scope)
    store, _, manifest, pins = write_setup(tmp_path_factory, old, scope)
    assert not verify_mail_setup(store, old, manifest, **pins)
    first, second = _clients(old).values()
    request = MailRequest(
        manifest.deployment_id,
        pins["run_id"],
        str(uuid4()),
        first.host_device_id,
        second.host_device_id,
        "dispatch_and_observe",
    )
    with pytest.raises(ValueError):
        mail_clients(old, request)


@pytest.mark.parametrize("episode", [2, 3])
def test_unknown_scope_or_pair_never_opt_in(episode):
    """Reject substitutions before composing a private deployment."""
    scope = f"sp3c-a{episode}-45"
    pair = _PAIRS[episode]
    for suffix in ("", "0", "1234567", "\uff112", "13\n", "12-extra"):
        with pytest.raises(ValueError):
            _private(episode, suffix)
    for other in (1, 5 - episode):
        with pytest.raises(ValueError):
            sp3a_fixture(other, BUILD, scope, private_routed_pair=pair)
    with pytest.raises(ValueError):
        sp3a_fixture(episode, BUILD, scope, private_a1=True, private_routed_pair=pair)
    with pytest.raises(ValueError):
        sp3a_fixture(
            episode, BUILD, f"sp3c-a{5 - episode}-45", private_routed_pair=pair
        )


@pytest.mark.parametrize(
    ("episode", "wrong"),
    [
        (episode, wrong)
        for episode, pair in _PAIRS.items()
        for wrong in (
            True,
            list(pair),
            pair[::-1],
            _PAIRS[5 - episode],
            ("user02", "user01"),
        )
    ],
)
def test_malformed_or_substituted_pair_is_refused(episode, wrong):
    """Exercise malformed inputs and incorrect pairs at the fixture boundary."""
    with pytest.raises(ValueError):
        sp3a_fixture(episode, BUILD, f"sp3c-a{episode}-45", private_routed_pair=wrong)


@pytest.fixture(scope="module", params=[2, 3])
def routed(tmp_path_factory, request):
    """Use the regular state-only writer on a simulated, isolated deployment."""
    episode = request.param
    private = _private(episode)
    store, _, manifest, pins = write_setup(
        tmp_path_factory, private, f"sp3c-a{episode}-45"
    )
    return SimpleNamespace(
        episode=episode,
        fixture=private,
        store=store,
        manifest=manifest,
        pins=pins,
        grant=_grant(private, manifest, pins),
    )


def _admitted(lab, grant):
    return verify_mail_grant(
        grant,
        lab.store,
        lab.fixture,
        lab.manifest,
        session_digest=lab.grant.session,
        source_sha=lab.pins["source_sha"],
        source_tree=lab.pins["source_tree"],
    )


def test_only_selected_pair_can_enter_the_existing_plan(routed):
    """The two account slots follow the direction granted, independent of sort order."""
    fixture = routed.fixture
    grant = routed.grant
    assert _admitted(routed, grant)
    action, scope = _plan(fixture, grant)
    assert scope.accounts == _PAIRS[routed.episode]
    assert action.sender_mail_id == scope.accounts[0] + "@" + fixture.domain
    assert action.recipient_mail_id == "user01@" + fixture.domain
    assert action.secret_ref == fixture.secret_refs[3 * (routed.episode - 1)]
    clients = _clients(fixture)
    for first, second in permutations(clients.values(), 2):
        if (first.username, second.username) == scope.accounts:
            continue
        request = replace(
            grant.request,
            sender_device_id=first.host_device_id,
            recipient_device_id=second.host_device_id,
        )
        with pytest.raises(ValueError):
            mail_clients(fixture, request)
    for switched in (
        replace(grant, sender_account="9" * 64),
        replace(grant, recipient_account="8" * 64),
        replace(grant, request=replace(grant.request, mode="dispatch_only")),
    ):
        assert not _admitted(routed, switched)
        with pytest.raises(RuntimeError):
            _plan(fixture, switched)


def test_pure_setup_rejects_other_pairs_and_unplanned_protocols(routed):
    """Another valid path is insufficient when the granted pair or transport differs."""
    lab = routed
    record = lab.store.load(lab.manifest.deployment_id, lab.pins["run_id"])
    pair = _PAIRS[lab.episode]

    def accepts(fixture, selected=pair):
        return paired_mail_setup(
            record,
            fixture,
            lab.manifest,
            catalog_hash=record.capability_snapshot.catalog_hash,
            private_routed_pair=selected,
        )

    assert accepts(lab.fixture)
    assert not accepts(lab.fixture, None)
    assert not accepts(lab.fixture, (pair[0], "user02"))
    for kind, field, value in (
        ("smtp", "ports", [110]),
        ("smtp", "protocol", "udp"),
        ("pop3", "ports", [25]),
        ("pop3", "protocol", "udp"),
        ("pop3", "address", "192.0.2.1"),
    ):
        plan = lab.fixture.service_plan.model_copy(deep=True)
        service = next(s for s in plan.services if s.service_type.value == kind)
        setattr(service, field, value)
        assert not accepts(replace(lab.fixture, service_plan=plan))


def test_every_configuration_row_still_matters(routed, monkeypatch):
    """A stale route or unrelated PC check blocks even a digest-pinned result."""
    lab = routed
    original, path, digest = lab.store.load_evidence(
        lab.manifest.deployment_id, lab.pins["run_id"]
    )
    fixture = lab.fixture
    layers = {
        item.id
        for item in fixture.configuration_plan.actions
        if isinstance(item, (ConfigureStaticRoute, ConfigureSubinterface))
    }
    cfg = original.configuration_result
    route_indices = [
        index
        for index, row in enumerate(cfg.verification_results)
        if row.action_id in layers and row.status.value == "verified"
    ]
    assert len(route_indices) == (2 if lab.episode == 2 else 7)
    for index in route_indices:
        record = original.model_copy(deep=True)
        record.configuration_result.verification_results[index].fresh_evidence = False
        monkeypatch.setattr(
            lab.store, "load_evidence", lambda *_args, r=record: (r, path, digest)
        )
        assert not verify_mail_setup(lab.store, fixture, lab.manifest, **lab.pins)
    record = original.model_copy(deep=True)
    last = next(c for c in record.clients if c.deployed_name == fixture.clients[-1])
    assert last.client_device_id not in {
        lab.grant.request.sender_device_id,
        lab.grant.request.recipient_device_id,
    }
    [result] = last.results.values()
    result.checks[0].fresh_evidence = False
    monkeypatch.setattr(lab.store, "load_evidence", lambda *_: (record, path, digest))
    assert not verify_mail_setup(lab.store, fixture, lab.manifest, **lab.pins)


def test_private_setup_requires_the_exact_fixture_and_provenance(routed):
    """The routed profile cannot launder a changed plan, run, catalog or grant."""
    lab = routed
    for fixture in (
        replace(lab.fixture, private_routed_pair=None),
        replace(lab.fixture, private_routed_pair=_PAIRS[5 - lab.episode]),
        replace(lab.fixture, private_a1=True),
        replace(lab.fixture, domain="different.com"),
        replace(lab.fixture, secret_refs=lab.fixture.secret_refs[::-1]),
    ):
        assert not verify_mail_setup(lab.store, fixture, lab.manifest, **lab.pins)
    for key, value in (("source_tree", "4" * 40), ("record_sha256", "3" * 64)):
        assert not verify_mail_setup(
            lab.store, lab.fixture, lab.manifest, **{**lab.pins, key: value}
        )
    assert not _admitted(lab, replace(lab.grant, session="8" * 64))


@pytest.fixture
def routed_operation(tmp_path, routed, monkeypatch):
    """Instrument the real census and dispatch scripts on all configured PCs."""
    install_mail_engine(monkeypatch)
    monkeypatch.setattr(
        stub,
        "_STUB_JS",
        stub._STUB_JS.replace(
            "log.push('getMails:' + name);", "S.accounts_read.push(name);"
        ),
    )
    fixture = routed.fixture
    clients = _clients(fixture)
    engine = stub._MailEngine(accounts_read=[])
    server = engine.server
    server["smtp"].update(enabled=True, domain=fixture.domain)
    server["pop3"]["enabled"] = True
    server["accounts"] = {name: {"mails": []} for name in clients}
    server["accounts"]["user02"]["mails"] = [{"subject": "unrelated"}]
    engine.state["devices"] = {fixture.mail_host: server}
    for login, client in clients.items():
        pc = stub._client()
        pc["email"].update(
            user=login,
            name=login,
            mailId=client.mail_id,
            smtp=client.smtp_server,
            pop3=client.pop3_server,
        )
        engine.state["devices"][client.host_device_name] = pc
    wire = _Transport(engine)
    clock = stub._Clock()
    resolved = []

    def resolve(ref):
        resolved.append(ref)
        return SecretValue("offline-synthetic")

    execute = MailExecution(
        fixture,
        wire,
        SimpleNamespace(resolve=resolve),
        tmp_path,
        cutoff=80,
        clock=clock,
        wait=clock.sleep,
    )
    return SimpleNamespace(
        execute=execute,
        grant=routed.grant,
        clients=clients,
        wire=wire,
        clock=clock,
        engine=engine,
        resolved=resolved,
    )


def _observation(pin, challenge):
    from packet_tracer_mcp.application.use_cases.mail_setup import RoutedMailReadback

    return RoutedMailReadback(
        grant_digest=pin,
        challenge=challenge,
        profiles=True,
        addresses=True,
        gateways=True,
        vlan_forwarding=True,
        bidirectional_paths=True,
        ip_reachability=True,
        smtp_enabled=True,
        pop3_enabled=True,
    )


def test_routed_readback_is_mandatory_before_mail_access(routed_operation):
    """An existing unqualified host cannot begin a routed read or send."""
    lab = routed_operation
    with pytest.raises(RuntimeError):
        lab.execute(lab.grant, lambda: True)
    assert not lab.wire.events
    assert not lab.resolved
    assert not list(lab.execute.reservations.iterdir())


def test_unverified_network_facts_refuse_before_the_first_read(routed_operation):
    """Each current network fact has its own failure, including missing or stale evidence."""
    lab = routed_operation
    for key, value in (
        ("grant_digest", "0" * 64),
        ("challenge", "0" * 32),
        ("profiles", False),
        ("addresses", False),
        ("gateways", None),
        ("vlan_forwarding", False),
        ("bidirectional_paths", False),
        ("ip_reachability", 1),
        ("smtp_enabled", False),
        ("pop3_enabled", False),
    ):

        def wrong(pin, challenge, key=key, value=value):
            return replace(_observation(pin, challenge), **{key: value})

        with pytest.raises(RuntimeError):
            replace(lab.execute, routed_readback=wrong)(lab.grant, lambda: True)

    def lost(*_args):
        raise OSError("private diagnostic")

    with pytest.raises(RuntimeError) as exc:
        replace(lab.execute, routed_readback=lost)(lab.grant, lambda: True)
    assert "private diagnostic" not in str(exc.value)
    assert not lab.wire.events
    assert not lab.resolved
    assert not list(lab.execute.reservations.iterdir())


def test_routed_execution_reads_only_sender_then_recipient(routed_operation):
    """Unrelated mail stays untouched while one pair produces a two-slot trace."""
    lab = routed_operation
    sender, recipient = lab.execute.fixture.private_routed_pair
    action, scope = _plan(lab.execute.fixture, lab.grant)
    assert scope.accounts == (sender, recipient)
    checks = []

    def observe(pin, challenge):
        checks.append((pin, challenge))
        return _observation(pin, challenge)

    result = replace(lab.execute, routed_readback=observe)(lab.grant, lambda: True)
    assert checks and all(
        pin == scope.digest and len(nonce) == 32 for pin, nonce in checks
    )
    assert result.valid("dispatch_and_observe")
    assert result.dispatch == result.copy == "VERIFIED"
    assert [item.counts for item in result.samples] == [(0, 0), (0, 1), (0, 1)]
    assert lab.wire.events == ["profile", "server", "send", "server", "server"]
    assert lab.engine.state["accounts_read"] == [sender, recipient] * 4
    assert lab.resolved == [lab.clients[sender].secret_ref]
    assert len(lab.engine.state["sends"]) == 1
    accounts = lab.engine.state["devices"][scope.server_name]["accounts"]
    assert accounts["user02"]["mails"] == [{"subject": "unrelated"}]
    [message] = accounts[recipient]["mails"]
    assert message["from"] == action.sender_mail_id
    assert message["rcpt"] == action.recipient_mail_id


@pytest.mark.parametrize("failure", ["expired", "revoked", "malformed"])
def test_route_observation_never_outlives_authority(routed_operation, failure):
    """Expire, revoke or invalidate the current observation before entering the census."""
    lab = routed_operation
    active = True

    def observe(pin, challenge):
        nonlocal active
        if failure == "expired":
            lab.clock.now = lab.execute.cutoff
        if failure == "revoked":
            active = False
        if failure == "malformed":
            return True
        return _observation(pin, challenge)

    with pytest.raises(RuntimeError):
        replace(lab.execute, routed_readback=observe)(lab.grant, lambda: active)
    assert not lab.wire.events
    assert not lab.resolved
    assert not list(lab.execute.reservations.iterdir())


def test_overwide_sample_cannot_escape_the_pair(routed_operation, monkeypatch):
    """An impossible third account invalidates the result without another dispatch."""
    lab = routed_operation
    monitor = mail_execution.monitor_server_mail

    def wrong_shape(*args, **kwargs):
        result = monitor(*args, **kwargs)
        changed = replace(result.samples[-1], counts=(0, 1, 0), matches=(0, 1, 0))
        return replace(result, samples=(*result.samples[:-1], changed))

    monkeypatch.setattr(mail_execution, "monitor_server_mail", wrong_shape)
    with pytest.raises(RuntimeError):
        replace(lab.execute, routed_readback=_observation)(lab.grant, lambda: True)
    assert lab.wire.events.count("send") == 1
    assert list(lab.execute.reservations.iterdir())


def test_routed_grant_needs_its_own_exact_receipt_authority(routed, tmp_path):
    """A routed operation and both accounts must match the current OS permission."""
    from packet_tracer_mcp.application.use_cases import record_mail_receipt as receipt
    from packet_tracer_mcp.infrastructure.persistence.mail_head_witness import (
        SQLiteMailWitness,
    )
    from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
        MailReceiptStore,
    )

    root, remote = tmp_path / "ledger", tmp_path / "witness"
    root.mkdir()
    remote.mkdir()
    identity, campaign = "1" * 64, "2" * 64
    store = MailReceiptStore.create_guarded(root, identity, SQLiteMailWitness(remote))
    grant = routed.grant
    pair = routed.fixture.private_routed_pair
    base = (grant, identity, campaign, 120, True, True, True)
    original = receipt.ReceiptApproval(*base)
    approval = receipt.RoutedReceiptApproval(*base, pair)
    observed: list[bool] = []

    def current() -> bool:
        observed.append(True)
        return True

    def evaluate(candidate, permission, kind=receipt.RoutedReceiptRecorder):
        observed.clear()
        return kind(
            store,
            candidate,
            campaign,
            authorize=lambda: permission,
            current=current,
            clock=lambda: 100,
        ).current()

    assert evaluate(grant, approval)
    assert observed == [True]
    assert not evaluate(grant, approval, receipt.A1ReceiptRecorder)
    assert not evaluate(grant, original)

    def reject_pair(altered):
        assert not evaluate(grant, replace(approval, pair=altered))
        assert not observed

    for altered in (pair[::-1], ("user04", "user02"), ("user07", "user04"), None):
        reject_pair(altered)
    for label in ("sender_name", "sender_account", "recipient_account"):
        fault = replace(grant, **{label: "c" * 64})
        assert not evaluate(fault, replace(approval, grant=fault))
        assert not observed
    for label in ("sender_device_id", "recipient_device_id", "mode", "deployment_id"):
        fault = replace(grant, request=replace(grant.request, **{label: "other"}))
        assert not evaluate(fault, replace(approval, grant=fault))
        assert not observed
    other = replace(
        grant,
        request=replace(
            grant.request, deployment_id=grant.request.deployment_id[:-2] + "77"
        ),
    )
    assert not evaluate(other, replace(approval, grant=other))
    assert not observed
