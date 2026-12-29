"""Run the generated mail lab JavaScript against independent Node controls."""

import json
import os
import shutil
import subprocess

import pytest

from packet_tracer_mcp.infrastructure.execution.mail_lab.envelopes import (
    census_script,
    submission_script,
)

_SERVER = "HQ-DEFAULT-SERVER-01"
_IP = "10.68.0.2"
_CLIENTS = ("PC1", "PC2", "PC3")
_A, _B, _C = _ADDRESSES = tuple(f"user{n:02}@mail.example" for n in range(1, 4))
_LITERAL = "'//\"\\\r\n\u2028\u2029);throw Error('synthetic-private');"
_PASSWORD = "synthetic-password" + _LITERAL
_PLAN = (
    (_A, _B, "Connectivity Test.", "exact body" + _LITERAL),
    (_C, _B, "SP3 Mail 000002", "body2"),
    (_B, _C, "SP3 Mail 000003", "body3"),
    (_B, _A, "SP3 Mail 000004", "body4"),
)
_CENSUS = (671, _SERVER, _CLIENTS, _ADDRESSES, _PLAN)
_SUBMIT = (671, _SERVER, _CLIENTS[0], _PLAN[0], _PASSWORD, _IP, 2000)

_HARNESS = """
const vm=require("vm"), fault=x.fault, reports=[],events=[];
let calls=0,exact=false,clockBeforeSend=false;
const user=i=>x.addresses[i].split("@")[0];
function getMails(side,i) {
  const rows=x[side][i].map(k=>{
    const [from,rcpt,subject,content]=x.plan[k];
    return {from,rcpt,subject,content};
  });
  if(side==="local"&&i===2){
    if(fault==="missing")return null;
    if(fault==="unstable"){
      let reads=0;
      return {0:rows[0],1:rows[1],get length(){return 2+reads++;}};
    }
    if(fault==="size")return {length:"2"};
    if(fault==="overflow")return Array(101).fill(rows[0]);
    if(fault==="at_limit")return Array(100).fill(rows[0]);
    if(fault==="moved"){
      const [from,rcpt,subject,content]=x.plan[0];
      rows.push({from,rcpt,subject,content});
    }
    if(fault==="throw_read")throw Error(x.secret);
    if(fault.startsWith("local.")) rows[1][fault.slice(6)]+=" ";
  }
  if(side==="remote"&&i===1&&fault.startsWith("remote.")){
    rows[2][fault.slice(7)]+=" ";
  }
  if(fault==="non_string"&&side==="remote"&&i===1)rows[0].content=new String(rows[0].content);
  return rows;
}
const account=(i,side)=>({
  getUser:()=>fault===side+"_user"?"other":user(i),
  getMailBox:()=>({getMails:()=>getMails(side,i)}),
  getName:()=>fault==="display"?"other":user(i),
  getMailId:()=>fault==="mail_id"?"other":x.addresses[i],
  getSmtpServer:()=>fault==="smtp_ip"?"10.68.0.3":x.ip,
  getPop3Server:()=>fault==="pop_ip"?"10.68.0.3":x.ip,
});
function client(i){
  const owner=kind=>({getName:()=>fault===kind+"_owner"?"foreign":x.clients[i]});
  const tx={getOwnerDevice:()=>owner("tx"),sendMail(...args){
    ++calls;
    clockBeforeSend=events.at(-1)==="clock";
    exact=JSON.stringify(args)===JSON.stringify([...x.plan[0],x.secret,x.ip]);
    if(fault==="lost")throw Error(x.secret);
    return fault!=="returned_false";
  }};
  const email={
    getEmailUser:()=>account(i,"local"),
    getSmtpClient:()=>tx,
    getPop3Client:()=>({getOwnerDevice:()=>owner("rx")}),
  };
  return {
    getName:()=>fault==="device"?"foreign":x.clients[i],
    getProcess:name=>name==="EmailClient"?email:null,
  };
}
const services={
  EmailServer:{getEmailUser:name=>{
    const i=x.addresses.findIndex((a,j)=>user(j)===name);
    if(i<0||(i===1&&fault==="recipient_missing"))return null;
    return account(i,"remote");
  }},
  SmtpServer:{
    isEnabled:()=>fault!=="smtp_off",
    getServerDomainName:()=>fault==="domain"?"other":"mail.example",
  },
  Pop3Server:{isEnabled:()=>fault!=="pop_off"},
};
const server={
  getName:()=>fault==="server"?"foreign":x.server,
  getProcess:name=>services[name],
  getPortCount:()=>fault==="port_count"?33:2,
  getPortAt:i=>({
    getName:()=>i===1||fault==="duplicate_port"?"FastEthernet0":"Console",
    getIpAddress:()=>fault==="address"?"10.68.0.4":x.ip,
  }),
};
const ipc={
  appWindow:()=>({getProcessId:()=>fault==="pid"?672:671}),
  network:()=>({getDevice:name=>name===x.server?server:client(x.clients.indexOf(name))}),
};
const context={
  ipc,reportResult:s=>reports.push(JSON.parse(s)),
  Date:{now(){events.push("clock");return fault==="late"?2000:fault==="nan"?NaN:1999;}},
};
vm.runInNewContext(x.source,context,{timeout:1000});
console.log(JSON.stringify({reports,calls,exact,clockBeforeSend}));
"""


def _run(
    source: str, fault: str = "", *, empty: bool = False, **overrides
) -> tuple[dict, dict]:
    node = shutil.which("node")
    if node is None:
        if os.environ.get("GITHUB_ACTIONS"):
            pytest.fail("CI requires Node to exercise the mail scripts.")
        pytest.skip("Node is unavailable")
    assert not any(ch in source for ch in ("\n", "\r", "\u2028", "\u2029", "//"))
    fixture = dict(
        source=source,
        fault=fault,
        server=_SERVER,
        ip=_IP,
        clients=_CLIENTS,
        addresses=_ADDRESSES,
        plan=_PLAN,
        secret=_PASSWORD,
        remote=[[], [], []] if empty else [[3], [1, 0, 1], []],
        local=[[], [], []] if empty else [[], [0], [2, 2]],
    )
    fixture.update(overrides)
    value = subprocess.run(
        [node, "-"],
        input="const x=" + json.dumps(fixture) + ";\n" + _HARNESS,
        text=True,
        capture_output=True,
        check=True,
        timeout=10,
    )
    assert not value.stderr
    for text in ("synthetic", "exact body", "@mail.example", _IP, _SERVER):
        assert text not in value.stdout
    observation = json.loads(value.stdout)
    (reply,) = observation.pop("reports")
    return reply, observation


def test_snapshot_preserves_duplicate_indices_and_mailbox_order():
    """Keep every exact envelope occurrence, including plan position zero."""
    source = census_script(*_CENSUS)
    assert "sendMail" not in source and "password" not in source
    reply, observed = _run(source)
    assert reply == {
        "ok": True,
        "server": [[3], [1, 0, 1], []],
        "clients": [[], [0], [2, 2]],
    }
    assert observed["calls"] == 0
    at_limit, _ = _run(source, "at_limit")
    assert at_limit["clients"][2] == [2] * 100
    before, _ = _run(census_script(*_CENSUS[:4], ()), empty=True)
    assert before == {"ok": True, "server": [[], [], []], "clients": [[], [], []]}


@pytest.mark.parametrize("field", ["from", "rcpt", "subject", "content"])
@pytest.mark.parametrize("side", ["remote", "local"])
def test_scan_rejects_a_single_foreign_field(side, field):
    """Read the last row of both mailbox types, even after earlier matches."""
    reply, observed = _run(census_script(*_CENSUS), side + "." + field)
    assert reply == {"ok": False, "reason": "message"}
    assert observed["calls"] == 0


@pytest.mark.parametrize(
    "fault",
    ["missing", "unstable", "size", "overflow", "moved", "throw_read", "non_string"],
)
def test_snapshot_never_returns_partial_or_foreign_rows(fault):
    """Drop previously matched indices when any later reading becomes unsafe."""
    reply, observed = _run(census_script(*_CENSUS), fault)
    reason = "message" if fault in ("moved", "non_string") else "mailbox"
    assert reply == {"ok": False, "reason": reason}
    assert observed["calls"] == 0


def test_ambiguous_plan_is_distinct_from_a_duplicate_observation():
    """Reject two possible indices for one identical envelope."""
    reply, _ = _run(census_script(*_CENSUS[:4], (*_PLAN, _PLAN[0])))
    assert reply == {"ok": False, "reason": "plan"}


@pytest.mark.parametrize(
    "fault,reason",
    [
        ("pid", "process"),
        ("server", "server"),
        ("smtp_off", "server"),
        ("pop_off", "server"),
        ("domain", "server"),
        ("duplicate_port", "server"),
        ("port_count", "server"),
        ("remote_user", "account"),
        ("recipient_missing", "account"),
        ("device", "owner"),
        ("tx_owner", "owner"),
        ("rx_owner", "owner"),
        ("local_user", "profile"),
        ("mail_id", "profile"),
        ("display", "profile"),
        ("smtp_ip", "profile"),
        ("pop_ip", "profile"),
    ],
)
def test_both_scripts_bind_the_server_and_clients(fault, reason):
    """Block a foreign process, server, account, owner or profile before sending."""
    for source in (census_script(*_CENSUS), submission_script(*_SUBMIT)):
        reply, observed = _run(source, fault)
        assert reply == {"ok": False, "reason": reason}
        assert observed["calls"] == 0


@pytest.mark.parametrize(
    "fault,reason", [("address", "server"), ("late", "deadline"), ("nan", "deadline")]
)
def test_expired_or_redirected_submission_has_no_effect(fault, reason):
    """Require the expected server address and a valid clock strictly before expiry."""
    reply, observed = _run(submission_script(*_SUBMIT), fault)
    assert reply == {"ok": False, "reason": reason}
    assert observed["calls"] == 0


@pytest.mark.parametrize("fault", ["", "returned_false", "lost"])
def test_submission_is_one_exact_call_after_the_last_clock_read(fault):
    """Record return separately from delivery and never replay a lost response."""
    source = submission_script(*_SUBMIT)
    assert source.count(".sendMail(") == 1
    reply, observed = _run(source, fault)
    assert observed == {"calls": 1, "exact": True, "clockBeforeSend": True}
    assert reply == (
        {"ok": False, "reason": "send"} if fault == "lost" else {"ok": True}
    )


def test_twenty_clients_and_all_directed_pairs_stay_associated():
    """Read both sides for each of 380 identities with the real script in Node."""
    clients = tuple(f"HQ-DEFAULT-PC-{i:02}" for i in range(1, 21))
    addresses = tuple(f"user{i:02}@mail.example" for i in range(1, 21))
    rows = []
    remote = [[] for _ in clients]
    local = [[] for _ in clients]
    for sender in addresses:
        for i, target in enumerate(addresses):
            if sender == target:
                continue
            n = len(rows)
            rows.append((sender, target, f"SP3 Mail {n + 1:06}", f"message-{n:06}"))
            (local if n % 2 else remote)[i].insert(0, n)
    plan = tuple(rows)
    assert len(plan) == 380
    reply, observed = _run(
        census_script(671, _SERVER, clients, addresses, plan),
        clients=clients,
        addresses=addresses,
        plan=plan,
        remote=remote,
        local=local,
    )
    assert observed["calls"] == 0
    assert reply == {"ok": True, "server": remote, "clients": local}


@pytest.mark.parametrize(
    "field,value",
    [
        (0, True),
        (1, ""),
        (2, ("PC1", "PC1", "PC3")),
        (2, ("PC1", _SERVER, "PC3")),
        (3, (_A, _B)),
        (3, (_A, _B, _B)),
        (3, (_A, _B, "foreign@other.example")),
        (4, ((_A, _B, "subject", False),)),
        (4, ((_A, "unknown@mail.example", "subject", "body"),)),
    ],
)
def test_invalid_census_input_cannot_create_a_partial_read(field, value):
    """Reject incomplete, foreign and ambiguous account projections."""
    args = list(_CENSUS)
    args[field] = value
    with pytest.raises(ValueError):
        census_script(*args)


@pytest.mark.parametrize(
    "field,value",
    [
        (0, 0),
        (1, ""),
        (2, _SERVER),
        (3, (_A, _B, "subject")),
        (3, (_A, "foreign@other.example", "subject", "body")),
        (4, ""),
        (5, "invalid"),
        (6, True),
        (6, 2**53),
    ],
)
def test_invalid_submission_never_embeds_a_secret_in_a_diagnostic(field, value):
    """Reject malformed action data without echoing credentials or content."""
    args = list(_SUBMIT)
    args[field] = value
    with pytest.raises(ValueError) as caught:
        submission_script(*args)
    assert "synthetic" not in str(caught.value)
