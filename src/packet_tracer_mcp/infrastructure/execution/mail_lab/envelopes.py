"""Generate the bounded server and client observations for the public mail lab."""

from __future__ import annotations

import json
from ipaddress import IPv4Address

Envelope = tuple[str, str, str, str]

# Keep all operator data inside the invocation. The two responses expose only
# fixed failure categories or indices into the caller's immutable message plan.
_START = """
(function(c){
var reason="process",result;
try{result=(function(){
 if(ipc.appWindow().getProcessId()!==c.pid)return;
 function bounded(n,limit){
  return typeof n==="number"&&n>=0&&n<=limit&&Math.floor(n)===n;
 }
 reason="server";
 var net=ipc.network(),sv=net.getDevice(c.server);
 if(!sv||String(sv.getName())!==c.server)return;
 var es=sv.getProcess("EmailServer"),smtp=sv.getProcess("SmtpServer"),pop=sv.getProcess("Pop3Server");
 if(!es||smtp.isEnabled()!==true||pop.isEnabled()!==true||
    String(smtp.getServerDomainName())!==c.domain)return;
 var count=sv.getPortCount(),port=null;
 if(!bounded(count,32))return;
 for(var k=0;k<count;k++){
  var candidate=sv.getPortAt(k);
  if(candidate&&String(candidate.getName())==="FastEthernet0"){
   if(port)return;
   port=candidate;
  }
 }
 if(!port)return;
 var ip=port.getIpAddress();
 if(typeof ip!=="string"||ip==="0.0.0.0")return;
 var octets=ip.split(".");
 if(octets.length!==4)return;
 for(var b=0;b<4;b++){
  var n=Number(octets[b]);
  if(!bounded(n,255)||String(n)!==octets[b])return;
 }
 function account(address){
  reason="account";
  var user=address.split("@")[0],a=es.getEmailUser(user);
  if(a&&String(a.getUser())===user)return a;
 }
 function profile(name,address){
  reason="owner";
  var pc=net.getDevice(name);
  if(!pc||String(pc.getName())!==name)return;
  var app=pc.getProcess("EmailClient"),tx=app.getSmtpClient(),rx=app.getPop3Client();
  if(String(tx.getOwnerDevice().getName())!==name||
     String(rx.getOwnerDevice().getName())!==name)return;
  reason="profile";
  var u=app.getEmailUser(),user=address.split("@")[0];
  if(String(u.getUser())!==user||String(u.getName())!==user||
     String(u.getMailId())!==address||String(u.getSmtpServer())!==ip||
     String(u.getPop3Server())!==ip)return;
  return {user:u,tx:tx};
 }
"""
_END = """
})();}catch(ignored){}
reportResult(JSON.stringify(result||{ok:false,reason:reason}));
})
"""

_CENSUS = """
 reason="plan";
 var index={},has=Object.prototype.hasOwnProperty;
 for(var j=0;j<c.planned.length;j++){
  var key=JSON.stringify(c.planned[j]);
  if(has.call(index,key))return;
  index[key]=j;
 }
 function box(user,address){
  reason="mailbox";
  var ms=user.getMailBox().getMails();
  if(!ms)return;
  var size=ms.length,rows=[];
  if(!bounded(size,100))return;
  reason="message";
  for(var i=0;i<size;i++){
   var m=ms[i];
   if(!m)return;
   var from=m.from,to=m.rcpt,subject=m.subject,body=m.content;
   if(typeof from!=="string"||to!==address||
      typeof subject!=="string"||typeof body!=="string")return;
   var key=JSON.stringify([from,to,subject,body]);
   if(!has.call(index,key))return;
   rows.push(index[key]);
  }
  reason="mailbox";
  if(ms.length===size)return rows;
 }
 var server=[],clients=[];
 for(var i=0;i<c.clients.length;i++){
  var address=c.addresses[i],a=account(address);
  if(!a)return;
  var local=profile(c.clients[i],address);
  if(!local)return;
  var remoteRows=box(a,address);
  if(!remoteRows)return;
  var localRows=box(local.user,address);
  if(!localRows)return;
  server.push(remoteRows);clients.push(localRows);
 }
 return {ok:true,server:server,clients:clients};
"""

_SUBMIT = """
 if(ip!==c.ip)return;
 var m=c.envelope;
 if(!account(m[0])||!account(m[1]))return;
 var sender=profile(c.client,m[0]);
 if(!sender)return;
 reason="deadline";
 var now=Date.now();
 if(typeof now!=="number"||!isFinite(now)||now<=0||now>=c.expires)return;
 reason="send";
 sender.tx.sendMail(m[0],m[1],m[2],m[3],c.password,c.ip);
 return {ok:true};
"""


def _script(action: str, **payload: object) -> str:
    data = json.dumps(
        payload, ensure_ascii=True, allow_nan=False, separators=(",", ":")
    )
    # Also keep a slash pair in a literal out of pasted executeCode() source.
    return (
        (_START + action + _END).replace("\n", " ")
        + "("
        + data.replace("/", r"\u002f")
        + ");"
    )


def _domain(pid: int, server: str, addresses: tuple[str, ...]) -> str:
    if not (
        type(pid) is int
        and 0 < pid < 2**31
        and type(server) is str
        and server
        and addresses
        and all(
            type(a) is str and a.count("@") == 1 and all(a.split("@"))
            for a in addresses
        )
    ):
        raise ValueError("Invalid mail lab identity.")
    domains = {address.split("@")[1] for address in addresses}
    if len(domains) != 1:
        raise ValueError("Ambiguous mail lab domain.")
    return domains.pop()


def _envelope(row: Envelope) -> bool:
    return (
        type(row) is tuple
        and len(row) == 4
        and all(type(value) is str for value in row)
    )


def census_script(
    pid: int,
    server: str,
    clients: tuple[str, ...],
    addresses: tuple[str, ...],
    planned: tuple[Envelope, ...],
) -> str:
    """Read every mailbox in client order and return only exact plan indices.

    Repeated observations remain repeated indices. A foreign message, movement
    to the wrong account, ambiguous plan or incomplete scan fails the entire read.
    """
    domain = _domain(pid, server, addresses)
    known = set(addresses)
    if not (
        all(type(client) is str and client and client != server for client in clients)
        and len(set(clients)) == len(clients) == len(addresses) == len(known)
        and all(
            _envelope(row) and row[0] in known and row[1] in known for row in planned
        )
    ):
        raise ValueError("Invalid mail census binding.")
    return _script(
        _CENSUS,
        pid=pid,
        server=server,
        domain=domain,
        clients=clients,
        addresses=addresses,
        planned=planned,
    )


def submission_script(
    pid: int,
    server: str,
    client: str,
    envelope: Envelope,
    password: str,
    server_ip: str,
    expires_ms: int,
) -> str:
    """Build one guarded submission. Success records only that the call returned.

    The caller reserves the action before dispatch and never repeats a possible
    effect. Neither the password nor a native exception belongs in the response.
    """
    if not (
        type(client) is str
        and client
        and client != server
        and _envelope(envelope)
        and type(password) is str
        and password
        and type(server_ip) is str
        and type(expires_ms) is int
        and 0 <= expires_ms < 2**53
    ):
        raise ValueError("Invalid mail submission binding.")
    try:
        IPv4Address(server_ip)
    except ValueError:
        raise ValueError("Invalid mail server address.") from None
    return _script(
        _SUBMIT,
        pid=pid,
        server=server,
        domain=_domain(pid, server, envelope[:2]),
        client=client,
        envelope=envelope,
        password=password,
        ip=server_ip,
        expires=expires_ms,
    )
