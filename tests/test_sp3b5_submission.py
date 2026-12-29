"""Exercise the authorization and durable replay boundary, without a simulator."""

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from uuid import uuid4

import pytest

from packet_tracer_mcp.application.use_cases.mail_submission import (
    MailGrant,
    MailRequest,
    MailSubmission,
)
from packet_tracer_mcp.infrastructure.persistence.mail_operation_store import (
    MailOperationStore,
)


def _grant():
    request = MailRequest(
        "qualification/a1",
        "config1",
        str(uuid4()),
        "pc1",
        "pc2",
        "dispatch_and_observe",
    )
    return MailGrant(
        request, "a" * 64, "b" * 64, "c" * 64, "d" * 64, "PC1", "msg/" + "e" * 32
    )


@pytest.fixture
def store(tmp_path):
    """Use one private ledger for all requests in a test."""
    return MailOperationStore.create(tmp_path, "f" * 64)


def _service(store, grant, calls, **opts):
    def perform(current):
        assert current()
        calls.append("send")
        return "VERIFIED", "VERIFIED"

    return MailSubmission(
        store,
        grant,
        **{
            "authenticated_owner": lambda: grant.owner,
            "current_setup": lambda: True,
            "perform": perform,
            **opts,
        },
    )


@pytest.mark.parametrize("field", MailRequest.__dataclass_fields__)
def test_foreign_input_cannot_reserve_or_read(store, field):
    """Bind every request field before looking up evidence or attempting work."""
    calls = []
    grant = _grant()
    service = _service(store, grant, calls)
    request = grant.request
    change = replace(request, **{field: "different"})
    assert service.execute(change).dispatch == "BLOCKED" and not calls
    assert service.execute(request).delivery == "VERIFIED"
    assert service.execute(change).dispatch == "BLOCKED"
    assert calls == ["send"]


def test_read_and_duplicate_need_no_live_resources(tmp_path, store):
    """A reopened ledger can serve only the same principal and operation."""
    grant = _grant()
    r = grant.request
    calls = []
    first = _service(store, grant, calls).execute(r)

    def forbidden():
        calls.append("unexpected")
        raise RuntimeError

    after = _service(
        MailOperationStore(tmp_path, "f" * 64), grant, calls, current_setup=forbidden
    )
    assert after.status(r.deployment_id, r.operation_id) == first == after.execute(r)
    for denied in [None, "wrong", "9" * 64]:
        public = _service(
            store, grant, calls, authenticated_owner=lambda denied=denied: denied
        )
        assert (
            public.execute(r)
            == after.status("unknown", r.operation_id)
            == public.status(r.deployment_id, r.operation_id)
        )
        assert public.execute(r).dispatch == "BLOCKED"
    assert calls == ["send"]


def test_one_owner_across_simultaneous_attempts_and_changed_labels(tmp_path, store):
    """A new run label, operation ID or account cannot recycle the PC."""
    grant = _grant()
    calls = []

    def invoke(index):
        return _service(MailOperationStore(tmp_path, "f" * 64), grant, calls).execute(
            grant.request
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(invoke, range(12)))
    assert any(x.delivery == "VERIFIED" for x in outcomes)
    another = replace(
        _grant(),
        request=replace(
            grant.request,
            operation_id=str(uuid4()),
            sender_device_id="new",
            configuration_run_id="config2",
        ),
        message_ref="msg/" + "9" * 32,
    )
    assert (
        _service(store, another, calls).execute(another.request).dispatch == "BLOCKED"
    )
    assert calls == ["send"]


@pytest.mark.parametrize(
    "fault",
    [
        "setup",
        "owner",
        "after_reserve",
        "during",
        "exception",
        "lost",
        "malformed",
        "after_finish",
    ],
)
def test_revocation_and_loss_never_repeat_or_disclose(fault, store, tmp_path):
    """Any interruption after reservation permanently consumes the attempt."""
    grant = _grant()
    calls = []
    reads = []
    actor = [grant.owner]

    def current():
        reads.append(1)
        if fault == "setup":
            return False
        if fault == "owner":
            actor.clear()
        if fault == "after_reserve" and len(reads) > 1:
            return False
        return True

    def perform(check):
        if fault == "during":
            actor.clear()
            assert not check()
            return "UNKNOWN", "UNKNOWN"
        calls.append("send")
        if fault == "exception":
            raise ValueError("private-provider-value")
        if fault == "after_finish":
            actor.clear()
        if fault == "malformed":
            return "private-provider-value", "VERIFIED"
        return "UNKNOWN", "VERIFIED"

    service = _service(
        store,
        grant,
        calls,
        authenticated_owner=lambda: actor[0],
        current_setup=current,
        perform=perform,
    )
    first = service.execute(grant.request)
    assert first.delivery != "VERIFIED"
    if fault in {"setup", "owner", "after_reserve", "during"}:
        assert not calls
    if fault == "lost":
        assert first.copy == "VERIFIED" and first.delivery == "UNKNOWN"
    if fault == "after_finish":
        assert first.dispatch == "BLOCKED"
    service.execute(grant.request)
    assert len(calls) <= 1
    assert "private-provider-value" not in json.dumps(asdict(first))
    assert not any(
        b"private-provider-value" in p.read_bytes()
        for p in tmp_path.rglob("*")
        if p.is_file()
    )


@pytest.mark.parametrize("field", ["session", "record", "manifest", "message_ref"])
def test_rebinding_a_spent_operation_is_refused(store, field):
    """Another setup or session cannot inherit a successful result."""
    grant = _grant()
    calls = []
    assert _service(store, grant, calls).execute(grant.request).delivery == "VERIFIED"
    other = replace(
        grant, **{field: ("msg/" + "1" * 32 if field == "message_ref" else "9" * 64)}
    )
    assert _service(store, other, calls).execute(grant.request).dispatch == "BLOCKED"
    assert calls == ["send"]
