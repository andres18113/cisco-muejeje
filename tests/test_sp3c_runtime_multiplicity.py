"""Compare complete test-double state after executing the generated SMTP scripts.

Only the configuration and SMTP scripts run. The in-memory mailbox transfer
models a possible external effect. No test invokes or authorizes a retrieval.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from itertools import permutations

import pytest
import test_service_mail_script_harness as stub
from test_service_mail_compiler import SERVER, _payload, _pc, _plan, _sends
from test_sp3b6b_execution import execution_lab as execution_lab
from test_sp3c_mail_receipt import _KEYS, _PHASES, _change, _grant, _matches
from test_sp3c_recovery import _digest, _domain, _Operator

from packet_tracer_mcp.domain.enterprise.models.configuration_runtime import (
    decide_mutation,
)
from packet_tracer_mcp.domain.enterprise.models.service_plan import (
    ConfigureEmailClient,
    ServiceVerificationKind,
)
from packet_tracer_mcp.domain.enterprise.services.mail_receipt import (
    Mailbox,
    ReceiptScope,
    ReceiptSnapshot,
    compare_receipt,
)
from packet_tracer_mcp.infrastructure.persistence.mail_grant_store import MailGrantStore

_FAN_IN = ((1, 3), (2, 3))


def _box(device_id, account, mails):
    """Freeze every actual row before the next action changes the engine state."""
    rows = tuple(
        (item["from"], item["rcpt"], item["subject"], item["content"]) for item in mails
    )
    return Mailbox(device_id, account, len(mails), rows)


class _History:
    """A complete client cohort with two old equal copies and an unrelated account."""

    def __init__(self, pairs, *, shared=False, population=5):
        stub._needs_node()
        users = {i: f"user{i}" for i in range(1, population + 1)}
        if shared:
            users[4] = users[3]
        plan = _plan(
            _payload(
                population,
                pairs=list(dict.fromkeys(pairs)),
                email_clients=[
                    {"client_device_id": _pc(i), "username": user}
                    for i, user in users.items()
                ],
                accounts=[
                    {"username": user, "secret_ref": f"mail.{user}"}
                    for user in sorted(set(users.values()))
                ],
            )
        )
        self.clients = {
            c.host_device_id: c
            for c in plan.actions
            if isinstance(c, ConfigureEmailClient)
        }
        targets = {
            x.action_id: x.client_device_id
            for x in plan.verification_expectations
            if x.kind is ServiceVerificationKind.POP3_RETRIEVE
        }
        selected = {(a.host_device_id, targets[a.id]): a for a in _sends(plan)}
        grants = []
        self.actions = []
        self.checks = []
        for index, (left, right) in enumerate(pairs, 1):
            sender, recipient = _pc(left), _pc(right)
            grant = _grant(self.clients[sender], self.clients[recipient], index)
            grants.append(grant)
            # A new operation on an existing pair has its own one-time marker.
            action = selected[sender, recipient]
            nonce = grant.message_ref.removeprefix("msg/")
            bound = plan.with_message_nonces({action.message_ref: nonce})
            self.actions.append(next(a for a in _sends(bound) if a.id == action.id))
            self.checks.append(
                next(
                    x
                    for x in bound.verification_expectations
                    if x.kind is ServiceVerificationKind.SMTP_DELIVERED
                    and x.action_id == action.id
                )
            )
        self.server_name = self.checks[0].host_device_name
        assert {v.host_device_id for v in self.checks} == {SERVER}
        self.scope = ReceiptScope(SERVER, tuple(self.clients.values()), tuple(grants))
        self.engine = stub._MailEngine()
        server = self.engine.server
        server["smtp"].update(enabled=True, domain=stub.DOMAIN)
        server["accounts"] = {user: {"mails": []} for user in users.values()}
        server["accounts"]["user5"]["mails"].append(
            stub._mail("old-server", rcpt="user5@lab.example")
        )
        devices = {self.server_name: server}
        for c in self.clients.values():
            devices[c.host_device_name] = dict(stub._client(), mails=[])
        devices[self.clients[_pc(3)].host_device_name]["mails"] = [
            stub._mail("old-pc", rcpt="user3@lab.example") for _ in range(2)
        ]
        if shared:
            devices[self.clients[_pc(4)].host_device_name]["mails"] = [
                stub._mail("decoy", rcpt="user3@lab.example")
            ]
        self.engine.state["devices"] = devices
        self.runtime = stub._runtime(
            self.engine, {f"PT_MCP_SECRET_MAIL_USER{i}": stub.PASSWORD for i in users}
        )
        configured = [self.runtime.apply_actions([c])[0] for c in self.clients.values()]
        assert len(configured) == len(self.clients)
        assert {decide_mutation(r).cause for r in configured} == {
            "footprint_partial:email_client_password"
        }
        self.snapshots = []
        self.observe()

    @property
    def accounts(self):
        return self.engine.state["devices"][self.server_name]["accounts"]

    def pc(self, index):
        name = self.clients[_pc(index)].host_device_name
        return self.engine.state["devices"][name]

    def observe(self):
        """Take one joint view, independently of planned copies and mutations."""
        step = len(self.snapshots)
        server = self.engine.state["devices"][self.server_name]
        domain = server["smtp"]["domain"]
        boxes = [
            _box(SERVER, f"{user}@{domain}", account["mails"])
            for user, account in self.accounts.items()
        ]
        for client in self.clients.values():
            device = self.engine.state["devices"][client.host_device_name]
            boxes.append(
                _box(client.host_device_id, device["email"]["mailId"], device["mails"])
            )
        binding = self.scope.binding(_PHASES[step], _KEYS[step])
        self.snapshots.append(ReceiptSnapshot(binding, tuple(boxes)))

    def send(self, concurrent=False):
        def submit(action):
            [row] = self.runtime.apply_actions([action])
            return decide_mutation(row)

        if concurrent:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(submit, self.actions))
        else:
            results = list(map(submit, self.actions))
        self.observe()
        assert self.engine.max_active == 1
        assert not self.engine.state["forbidden_calls"]
        return results

    def transfer(self, *pcs):
        """Move whole mailbox vectors in the double, preserving all old PC mail."""
        for number in pcs:
            pc = self.pc(number)
            box = self.accounts[pc["email"]["user"]]["mails"]
            pc["mails"].extend(reversed(box))
            box.clear()

    def match(self):
        return compare_receipt(self.scope, _KEYS, tuple(self.snapshots))


@pytest.mark.parametrize(
    ("pairs", "receivers", "shared"),
    [
        *((order, (3,), False) for order in permutations(_FAN_IN)),
        (_FAN_IN, (3,), True),
        (((1, 2), (2, 1)), (1, 2), False),
        (((1, 3), (2, 4)), (3, 4), False),
    ],
)
@pytest.mark.parametrize("concurrent", [False, True])
def test_generated_sends_match_only_complete_joint_histories(
    pairs, receivers, shared, concurrent
):
    """Every generated sender must contribute exactly one matching envelope."""
    lab = _History(pairs, shared=shared)
    lab.send(concurrent)
    assert len(lab.engine.state["sends"]) == len(pairs)
    for account in lab.accounts.values():
        account["mails"].reverse()
    lab.observe()
    lab.transfer(*receivers)
    lab.observe()
    lab.pc(3)["mails"].reverse()
    lab.observe()
    result = lab.match()
    assert result.reason == "matched"
    assert result.operations == tuple(
        sorted(g.request.operation_id for g in lab.scope.grants)
    )
    assert len(lab.accounts["user5"]["mails"]) == 1
    assert not lab.engine.state["forbidden_calls"]


@pytest.mark.parametrize("fault", ["body", "equal", "other", "shared_pc"])
def test_an_unchanged_total_can_hide_a_broken_history(fault):
    """A new vector must preserve every old row and both distinct operations."""
    lab = _History(_FAN_IN, shared=True)
    lab.send()
    assert len(lab.accounts["user3"]["mails"]) == 2
    if fault == "other":
        # Both real per-message JS checks return identical counters. The
        # complete in-memory history must still expose the changed decoy.
        readings = [lab.runtime.verify(check) for check in lab.checks]
        lab.accounts["user5"]["mails"][0]["content"] = "different"
        for check, prior in zip(lab.checks, readings, strict=True):
            later = lab.runtime.verify(check)
            assert later.observed == prior.observed
            assert later.observed["matches"] == 1
            assert later.status == prior.status == stub.ActionExecutionStatus.PARTIAL
    lab.observe()
    lab.transfer(3)
    lab.observe()
    copies = lab.pc(3)["mails"]
    assert len(copies) == 4
    if fault == "body":
        copies[-1]["content"] = copies[-2]["content"]
    if fault == "equal":
        copies[-1] = copies[-2].copy()
    if fault == "shared_pc":
        decoy = lab.pc(4)["mails"]
        decoy[0], copies[-1] = copies[-1], decoy[0]
    lab.observe()
    before, after = lab.snapshots[1:3] if fault == "other" else lab.snapshots[3:]
    assert [box.total for box in before.boxes] == [box.total for box in after.boxes]
    result = lab.match()
    assert not result.operations
    assert result.reason == (
        "mismatch_before_receive" if fault == "other" else "mismatch_released"
    )


@pytest.mark.parametrize("target", [2, 3])
def test_the_sender_claim_prevents_partial_credit(target):
    """Neither a second destination nor a repeated pair releases the sender."""
    lab = _History(((1, 2), (1, target)))
    first, second = lab.send()
    assert first.sticky and second.cause == "not_attempted:refused:subject_claimed"
    assert len(lab.engine.state["sends"]) == 1
    lab.observe()
    lab.transfer(2)
    lab.observe()
    lab.observe()
    result = lab.match()
    assert result.reason == "mismatch_delivered" and not result.operations


def test_two_physical_consumers_of_one_inbox_are_ambiguous():
    """Even two exact server copies cannot select the PC for a shared account."""
    lab = _History(((1, 3), (2, 4)), shared=True)
    lab.send()
    assert len(lab.accounts["user3"]["mails"]) == 2
    assert lab.match().reason == "ambiguous_inbox"


def test_cancel_after_node_smtp_cannot_reenter_execution(execution_lab, tmp_path):
    """Lose the correlated reply after the effect and reopen the witnessed ledger."""
    lab = execution_lab
    root = tmp_path / "operator"
    _domain(root, 1)
    pin = MailGrantStore(root / "local").issue(lab.grant)
    operator = _Operator(root, _digest(1), lab.grant, pin)
    dispatch = lab.wire.dispatch_and_wait

    def interrupted(*args, **kwargs):
        dispatch(*args, **kwargs)
        raise asyncio.CancelledError

    lab.wire.dispatch_and_wait = interrupted
    with pytest.raises(asyncio.CancelledError):
        operator.submit(lab.execute)
    server = lab.engine.state["devices"][lab.f.mail_host]
    assert len(server["accounts"][lab.recv.username]["mails"]) == 1
    assert operator.reopen().has_unresolved()
    before = operator.head
    calls = len(lab.engine.scripts)
    unknown = operator.status()
    assert (unknown.dispatch, unknown.copy, unknown.delivery) == ("UNKNOWN",) * 3
    assert operator.service().execute(lab.grant.request) == unknown
    assert operator.head == before and operator.reopen().has_unresolved()
    assert len(lab.engine.scripts) == calls and len(lab.engine.state["sends"]) == 1
    assert lab.resolved == [lab.send.secret_ref]


@pytest.mark.parametrize("population", [20, 200])
def test_selected_pairs_from_service_plan_to_complete_histories(population):
    """Run one directed matching at scale and detect faults throughout the cohort."""
    pairs = ((1, 3), (2, 4), *((i, i + 1) for i in range(5, population, 2)))
    lab = _History(pairs, population=population)
    assert len(lab.clients) == population
    assert {i for pair in pairs for i in pair} == set(range(1, population + 1))
    assert all(row.sticky for row in lab.send())
    assert len(lab.engine.state["sends"]) == len(pairs) == population // 2
    lab.observe()
    lab.transfer(*(right for _, right in reversed(pairs)))
    lab.observe()
    lab.observe()
    samples = tuple(lab.snapshots)
    _matches(lab.scope, samples)
    assert len(lab.accounts["user5"]["mails"]) == 1
    assert len(lab.pc(3)["mails"]) == 3
    boxes = {b.device_id: b.messages for b in samples[4].boxes if b.device_id != SERVER}
    for index in (0, len(pairs) // 2, len(pairs) - 1):
        _, target = pairs[index]
        _, other = pairs[index - 1]
        copies = boxes[_pc(target)]
        for rows in (
            copies[:-1],
            (*copies, copies[-1]),
            (*copies[:-1], boxes[_pc(other)][-1]),
        ):
            faulty = _change(
                samples, 4, _pc(target), target, messages=rows, total=len(rows)
            )
            result = compare_receipt(lab.scope, _KEYS, faulty)
            assert result.reason == "mismatch_released" and not result.operations
