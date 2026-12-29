"""Replay original native observations and the limited public configuration facts."""

import hashlib
import json
from pathlib import Path

import pytest

from packet_tracer_mcp.adapters.cli.sp3a_fixtures import sp3a_fixture
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureEmailClient,
    SendMailMessage,
    mail_message_text,
)
from packet_tracer_mcp.domain.enterprise.services.mail_census import (
    MailCensus,
    assess_delivery,
)

ROOT = Path(__file__).resolve().parents[1] / "docs/reference/server-pt/evidence/sp3b"
SHA = "afdead1ea7119684890b6906e8e8fc34285167c5"
TREE = "e0d393638a71321ec6b761658c3d5be1a2fe09ce"
KITS = {
    "01": "6bbf34ec57a00c176c082b1b0f91c51424c09d322ecd02b5287c7431c664c2a8",
    "02": "103035c7344fad3aa918db7a05c2c4a48196a338d43f32764041356591c6da5e",
}
SEALS = {
    "sp3b-loss-01": "2e0f6ce47c9f201aa9d6e13d52c9f12eb9210994be79ded897ff2680d1cd8709",
    "sp3b-neg-01": "23963307ec5636866fd50416e40d951273ab8422a00d394adc0e93d63f35c2d2",
    "sp3b-off-02": "db219d5d175b3c69bd1d6f244173be75c070baea2cb45ddfd7706a8dd7e339fb",
    "sp3b-pos-01": "8c669f1c71c0894da8f2cf0ef6e0d789741c1777489b8e35570e7c4f9d1de958",
    "sp3b-pos-02": "fb31ad9cf8035cf1ae8e5939a174a56f0c079cab67524857e3e8f80f87dcb53f",
    "sp3b-unused-02": "b32a79e1a9554e3d7896d33cb331c506fd2ba4936d91728e601bc4c756290494",
}


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _native_digest(value):
    return _digest(
        json.dumps(value, sort_keys=True, indent=2).replace("\n", "\r\n").encode()
    )


def _read(scope):
    raw = (ROOT / (scope + ".json")).read_bytes()
    assert _digest(raw) == SEALS[scope]
    bundle = json.loads(raw)
    members = {
        name: digest for digest, name in (line.split() for line in bundle["manifest"])
    }
    assert len(members) == len(bundle["manifest"])
    native = bundle["native"]
    for key, row in native.items():
        assert _native_digest(row) == members[key + ".json"], key
    proof = native["verification"]
    assert proof["scope"] == scope.upper()
    assert (
        _digest(
            json.dumps(proof["files"], sort_keys=True, separators=(",", ":")).encode()
        )
        == KITS[scope[-2:]]
    )
    for key in ["opening", "closing"]:
        row = native[key]
        assert row["source_sha"] == SHA == proof["sha"]
        assert row["source_tree"] == TREE == proof["tree"]
        assert row["attempt_id"] == _digest(scope.upper().encode())[:32]
    closing = native["closing"]
    assert closing["retired"] and not closing["release_findings"]
    assert not any(closing["exit_census"].values())
    assert 0 < closing["elapsed_seconds"] <= native["opening"]["max_seconds"]
    lab = native["lab-result"]
    assert lab["restored"] and not lab["forbidden_denied"]
    assert lab["controls_complete"] is closing["controls_complete"]
    return bundle, members


def _sample(raw):
    return MailCensus(
        **{**raw, **{k: tuple(raw[k]) for k in ("accounts", "counts", "matches")}}
    )


CASES = {
    "sp3b-pos-02": {"positive": "VERIFIED"},
    "sp3b-loss-01": {"lost": "UNKNOWN"},
    "sp3b-neg-01": {
        "wrong-credential": "INCONCLUSIVE",
        "missing-sender": "INCONCLUSIVE",
        "missing-recipient": "FAILED",
    },
    "sp3b-off-02": {"disabled-smtp": "INCONCLUSIVE"},
    "sp3b-unused-02": {"unreachable": "INCONCLUSIVE"},
}


def test_incomplete_start_is_not_a_send():
    """The first episode stopped before any bridge operation or reservation."""
    bundle, members = _read("sp3b-pos-01")
    n = bundle["native"]
    assert n["lab-result"]["untouched"] and n["lab-result"]["calls"] == 0
    assert n["lab-error"]["error"] == "PermissionError"
    assert n["closing"]["outcome"] == "INCONCLUSIVE"
    assert not any(k.startswith(("message-", "sender-", "dispatch-")) for k in members)


def _configuration(scope, bundle):
    n = bundle["native"]
    six = scope == "sp3b-neg-01"
    f = sp3a_fixture(2 if six else 1, "9.0.1.0858", scope)
    public = bundle["product_projection"]
    assert public["handler"] == "pt_apply_enterprise_services"
    assert public["transport"] == "http" and public["refusal_code"] == "none"
    assert public["record_sha256"] == n["durable"]["record_sha256"]
    assert public["template_sha256"] == _digest(f.intent_json.encode())
    assert public["service_semantic_hash"] == f.service_plan.semantic_hash
    assert public["deployment_id"] == f.manifest.deployment_id
    assert all(
        r["fresh_evidence"] and r["status"] == "verified" for r in public["checks"]
    )
    assert len(public["checks"]) == len(f.clients) + 2
    for i in (0, 1):
        before = n[f"observed-{i}"]
        assert all(before[k] is True for k in ("smtp", "pop", "domain", "all_empty"))
        assert before["host"] == f.mail_host and before["expected_domain"] == f.domain
        assert all(before["clients"]) and all(before["users"])
        assert n[f"restored-{i + 1}"] == {"baseline_matches": True, "realtime": True}
    for vlan, count in ({10: 4, 50: 5} if six else {50: 3}).items():
        rows = n[f"forwarding-{vlan}"]["forwarding"]
        assert rows["admitted"] and rows["vlan_id"] == vlan
        assert len(rows["rows"]) == count
        assert all(r["state"] == "FWD" and r["matches"] == 1 for r in rows["rows"])
    assert n["closing"]["outcome"] == ("INCONCLUSIVE" if six else "VERIFIED")
    return f


def _operation(f, bundle, members, case, pc):
    plan = bundle["plan_projection"]["plan-" + case]
    client = next(
        a
        for a in f.service_plan.actions
        if isinstance(a, ConfigureEmailClient) and a.host_device_name == pc
    )
    full = {**plan, "action": {**plan["action"], "secret_ref": client.secret_ref}}
    assert _native_digest(full) == members["plan-" + case + ".json"]
    action = SendMailMessage.model_validate(full["action"])
    assert action.host_device_name == pc
    assert plan["deployment"] == f.manifest.deployment_id
    assert plan["sha"] == SHA and plan["tree"] == TREE
    assert plan["scope"] == bundle["native"]["verification"]["scope"]
    assert plan["channel"] == "http" and plan["build"] == "9.0.1.0858"
    assert all(
        dep in bundle["native"] or dep + ".json" in members
        for dep in plan["depends_on"]
    )
    assert (
        action.id == "sp3b-" + action.nonce
        and action.message_ref == "msg/" + action.nonce
    )
    assert (
        _digest(mail_message_text(action.nonce).encode())
        == plan["subject_sha256"]
        == plan["body_sha256"]
    )
    assert (action.sender_mail_id == client.mail_id) == (case != "missing-sender")
    assert (action.smtp_server == client.smtp_server) == (case != "unreachable")
    return action


@pytest.mark.parametrize("scope", CASES)
def test_native_case_evidence(scope):
    """Reconstruct each envelope, check the exact account scope and regrade it."""
    bundle, members = _read(scope)
    n = bundle["native"]
    f = _configuration(scope, bundle)
    clients = {
        a.host_device_name: a
        for a in f.service_plan.actions
        if isinstance(a, ConfigureEmailClient)
    }
    users = tuple(clients[pc].username for pc in f.clients)
    requests = n["lab-result"]["send_attempts"]
    assert len(requests) == len(CASES[scope])
    assert sum(k.startswith("message-") for k in members) == len(requests)
    assert sum(k.startswith("sender-") for k in members) == len(requests)
    for i, (case, expected) in enumerate(CASES[scope].items()):
        pc = f.clients[i]
        action = _operation(f, bundle, members, case, pc)
        dispatch = n["dispatch-" + case]
        assert dispatch["requests"] == [requests[i]]
        assert requests[i] == dict(
            operation=action.id,
            sender_pc=pc,
            nonce=action.nonce,
            message_ref=action.message_ref,
        )
        receipt = dispatch["receipt"]
        lost = case == "lost"
        assert dispatch["withheld"] is lost
        assert receipt["status"] == ("UNKNOWN" if lost else "VERIFIED")
        assert receipt["returned"] is (None if lost else True)
        assert receipt["correlated"] is (not lost)
        summary = n["delivery-" + case]
        assert (
            summary["authentication"] == "UNKNOWN"
            and summary["client_receipt"] == "UNOBSERVABLE"
        )
        assert summary["operation"] == action.id
        count = summary["post_count"]
        times = summary["seconds_after_submission"]
        assert (
            len(times) == count
            and times == sorted(set(times))
            and times[0] > dispatch["seconds"]
        )
        samples = [_sample(n["baseline-" + case])] + [
            _sample(n[f"post-{case}-{j + 1}"]) for j in range(count)
        ]
        before = samples[0]
        assert before.empty and before.configured_sender == users[i]
        assert before.configured_server == clients[pc].smtp_server
        assert before.smtp_enabled is (case != "disabled-smtp")
        assert len({s.challenge for s in samples}) == len(samples)
        for j, s in enumerate(samples):
            assert (
                s.complete
                and s.sequence == j
                and s.binding == s.operation_binding(action)
            )
            assert s.accounts == users and s.server_name == f.mail_host
            assert s.recipient_username == action.recipient_username
            assert s.missing == before.missing
        binding = _digest(
            json.dumps(
                ["9.0.1.0858", "http", f.manifest.deployment_id, before.binding]
            ).encode()
        )
        reservation = _digest(json.dumps(dict(binding=binding)).encode())
        assert (
            members["message-" + action.nonce + ".json"]
            == members["sender-" + _digest(pc.casefold().encode()) + ".json"]
            == reservation
        )
        assert (
            assess_delivery(
                action, samples, dispatch_verified=receipt["status"] == "VERIFIED"
            )
            == summary["delivery"]
            == expected
        )
        if case in ("positive", "lost"):
            assert count == 2 and all(
                s.exact and s.counts == s.matches == (0, 1) for s in samples[1:]
            )
        elif case == "missing-recipient":
            assert (
                before.missing == action.recipient_username
                and before.missing not in users
            )
            assert count == 6 and all(
                s.counts == (0, 0, 1, 0, 0, 0) and not any(s.matches)
                for s in samples[1:]
            )
            assert n["lab-error"]["reason"] == "unexpected control result"
        else:
            assert count == 6 and all(s.empty for s in samples)
            if case == "missing-sender":
                assert (
                    before.missing == action.sender_mail_id.split("@")[0]
                    and before.missing not in users
                )
        if case == "disabled-smtp":
            for stage in ("write", "read"):
                for service in ("smtp", "pop"):
                    row = n[f"disable-{service}-{stage}"]
                    assert row["status"] == "VERIFIED"
                    assert row["observed"]["smtp"] is False
                    assert row["observed"]["pop"] is (service == "smtp")


def test_unique_across_labs():
    """A lost response never reappears as a positive send in another lab."""
    ids = [
        p["action"]["nonce"]
        for scope in CASES
        for p in _read(scope)[0]["plan_projection"].values()
    ]
    assert len(ids) == len(set(ids)) == 7


def test_only_exact_uninterrupted_intervals_can_verify():
    """Enumerate delayed, duplicate, foreign, stale and incomplete post-reads."""
    from dataclasses import replace
    from itertools import product

    scope = "sp3b-pos-02"
    bundle, members = _read(scope)
    f = _configuration(scope, bundle)
    action = _operation(f, bundle, members, "positive", f.clients[0])
    n = bundle["native"]
    baseline = _sample(n["baseline-positive"])
    observed = _sample(n["post-positive-1"])
    templates = {
        "empty": baseline,
        "exact": observed,
        "duplicate": replace(observed, counts=(0, 2), matches=(0, 2)),
        "foreign": replace(observed, counts=(1, 0), matches=(1, 0)),
        "incomplete": replace(observed, reason="shape"),
        "stale": observed,
    }
    for sequence in product(templates, repeat=4):
        samples = [baseline]
        for i, key in enumerate(sequence, 1):
            sample = replace(
                templates[key],
                sequence=i,
                challenge=baseline.challenge if key == "stale" else f"{i:032x}",
            )
            samples.append(replace(sample, binding=sample.operation_binding(action)))
        for confirmed in [True, False]:
            expected = confirmed and sequence in {
                ("empty", "empty", "exact", "exact"),
                ("empty", "exact", "exact", "exact"),
                ("exact", "exact", "exact", "exact"),
            }
            status = assess_delivery(action, samples, dispatch_verified=confirmed)
            assert (status == "VERIFIED") == expected, sequence
