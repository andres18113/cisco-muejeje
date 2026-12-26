"""Generated Q0/Q1/Q3 qualification probes and their strict shape parsers.

Every script is one line, has no `//` comment and serializes every datum with
`json.dumps`, because Packet Tracer evaluates it with `new Function()` and a
pasted copy loses its newlines. Every script reports through `reportResult`
from inside its own `try`, so an engine exception becomes a typed reading
instead of a modal dialog.

Scope of what is written: all run state lives under the run-namespaced bag
`this.__mcpE6Q[<run_id>]`. No probe writes a production global
(`__mcpE6Claims`, `__mcpE6Inert`, `__mcpE6HttpClients`), and the Q1 probes
touch only the owned fixture devices they are handed.

Ownership of that bag is a fact established inside the engine, never inferred
from the run key's name. The claim writes only when the key is absent, and it
stamps `owner` with this invocation's nonce; every later write under the key,
and the release of the key itself, proves `owner` in the same evaluation that
would mutate. A pre-existing key is therefore rejected without writing
anything, so the refusal that follows has nothing to undo, and a lost claim
acknowledgement can never make the finalizer adopt or delete a foreign key.

Vendor surface, checked against Cisco's local reference
(`help/default/IpcAPI`, labelled 8.1.0) unless marked otherwise:

- `Device::getPort(string)`, `HostPort::setIpSubnetMask(ip, ip)` and the
  `ipChanged(ip, ip, ip, ip)` event; `registerEvent(name, obj, cb)` with
  `src.className/objectUuid/eventName` (`scriptModules_scriptEngine.htm`).
  The M-UNREG trigger re-addresses the owned PC's port instead of typing a
  terminal command: it needs no terminal-dispatch seam, and no pager or busy
  prompt can swallow it;
- `HttpServer::setEnable/isEnabled/setPageContents/getPage`,
  `HttpsServer::setHttpsEnable/isHttpsEnabled` (plus the inherited members).
  Cisco documents `setPageContents` as setting the contents of a page, not as
  creating one: the Q1 record at `0850de3` measured `File not exist` for two
  newly named pages. The page probes therefore only ever write `index.html`,
  a page both handles must first read back non-empty on the owned server;
- `Port::isPortUp/isProtocolUp/getLink/getLightStatus` and
  `HostPort::getIpAddress/getSubnetMask` for endpoint readiness.
  `getLightStatus` is documented with its enumeration (`eOffLight = 0`,
  `eAmberLight = 1`, `eGreenLight = 2`, `eBlink = 3`), so the raw value is
  recorded with its `typeof` and interpreted only through that table. It is
  auxiliary evidence: a light never stands in for a per-VLAN forwarding row or
  for IP reachability. No `Port` member exposes a per-VLAN spanning-tree
  state; that observation exists on the registered `show spanning-tree` query
  instead, which is a different channel with its own freshness and identity
  contract;
- `HttpServer::getPortNumber()` beside the enable flags, so a listener's port
  is read back rather than assumed;
- `DnsClient::getServerIp()`;
- `_ScriptModule.unregisterIpcEventByID(...)` is NOT documented: it is the
  maintained extension's existing usage (`EXTENSION/script-engine/main.js`).
  Its return value is recorded by type only and never interpreted.

A parser accepts a payload only when every key its step promises is present
with its exact type. A missing key is not a false or a zero: the reading is
then unobserved, and the rules decide nothing from it.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any

from ...application.ports.service_qualification import DispatchOutcome
from ...domain.enterprise.models.execution import DispatchFact, ResultFact
from ...domain.enterprise.services.service_qualification_evidence import (
    ProbeReading,
    QueueReceipt,
)
from .dhcp_lease_reader import LeaseReaderContext, decode_scan

DispatchAndWait = Callable[[str, float], DispatchOutcome]
Send = Callable[[str], bool]

#: The fixed, bounded loop that widens the window between a contender's check
#: and its claim. It exists only to make an interleaving observable if one can
#: happen; it proves nothing when none does.
ATOMICITY_SPIN = 50000
#: The observed event source: the owned PC's port, re-addressed within
#: TEST-NET-1 so that each trigger is a real change and routes nowhere.
TRIGGER_PORT = "FastEthernet0"
TRIGGER_MASK = "255.255.255.0"
TRIGGER_ADDRESSES = ("192.0.2.201", "192.0.2.202")
OBSERVED_EVENT = "ipChanged"
_MAX_CAUSE = 200
#: The one page the Q1 page probes write: it exists on a fresh Server-PT, and
#: Cisco documents no call that creates a page.
INDEX_PAGE = "index.html"
#: The bound on page text one cell returns. A longer page is reported as
#: truncated, and a truncated page can never prove "unchanged".
PAGE_CONTENT_LIMIT = 4096

_BOOL = (bool,)
_INT = (int,)
_STR = (str,)
_LIST = (list,)
_DICT = (dict,)
_OPTIONAL_BOOL = (bool, type(None))

_SPECS: dict[str, dict[str, tuple[type, ...]]] = {
    "eng_write": {
        "receiver_is_global": _BOOL,
        "run_bag_preexisting": _BOOL,
        "written": _BOOL,
        "owned": _BOOL,
    },
    "eng_read": {
        "receiver_is_global": _BOOL,
        "owned": _BOOL,
        "found": _BOOL,
        "nonce_matches": _BOOL,
        "released": _BOOL,
    },
    "atom_collect": {
        "present": _BOOL,
        "log": _LIST,
        "claim": _STR,
        "terminal_steps": _INT,
        "released": _BOOL,
    },
    "unreg_register": {
        "found": _BOOL,
        "event": _STR,
        "registered1": _BOOL,
        "register1_error": _STR,
        "trigger_x": _INT,
        "trigger_error": _STR,
        "cb1_calls": _INT,
    },
    "unreg_evidence": {
        "cb1_calls": _INT,
        "cb1_events": _LIST,
        "registered2": _BOOL,
        "register2_error": _STR,
        "cb2_calls": _INT,
    },
    "unreg_release": {
        "release1": _DICT,
        "cb2_calls_before_inert": _INT,
        "cb2_inert": _BOOL,
        "registered3": _BOOL,
        "register3_error": _STR,
        "cb1_calls_before_y": _INT,
        "cb2_calls_before_y": _INT,
        "cb3_calls_before_y": _INT,
        "trigger_y": _INT,
        "trigger_error": _STR,
    },
    "unreg_after": {
        "cb1_calls": _INT,
        "cb1_events_after_y": _INT,
        "cb2_calls": _INT,
        "cb2_events_after_inert": _INT,
        "cb3_calls": _INT,
        "cb3_events_after_y": _INT,
        "release2": _DICT,
        "release3": _DICT,
        "dropped": _BOOL,
    },
    "bag_release": {
        "had_run_bag": _BOOL,
        "owned": _BOOL,
        "keys": _LIST,
        "observers_marked_inert": _INT,
        "deleted": _BOOL,
        "present_after": _BOOL,
    },
    "page_write": {
        "http_found": _BOOL,
        "https_found": _BOOL,
        "reference_equal": _BOOL,
        "before": _DICT,
        "written": _BOOL,
        "write_error": _STR,
        "listener_blocked": _BOOL,
    },
    "page_read": {"cells": _DICT},
    "readiness": {"listeners": _DICT, "ports": _DICT},
    "port_readiness": {"ports": _DICT},
    "marker_page": {
        "error": _STR,
        "index_written": _DICT,
        "readback": _DICT,
        "http_enabled": _OPTIONAL_BOOL,
        "https_enabled": _OPTIONAL_BOOL,
        "https_process_enabled": _OPTIONAL_BOOL,
    },
    "dns_disable": {"before": _OPTIONAL_BOOL, "after": _OPTIONAL_BOOL},
    "http_disable": {
        "error": _STR,
        "http_enabled": _OPTIONAL_BOOL,
        "https_enabled": _OPTIONAL_BOOL,
        "https_process_enabled": _OPTIONAL_BOOL,
    },
    "https_disable": {
        "error": _STR,
        "http_enabled": _OPTIONAL_BOOL,
        "https_enabled": _OPTIONAL_BOOL,
        "https_process_enabled": _OPTIONAL_BOOL,
    },
    "client_resolvers": {"clients": _DICT},
    "dhcp_server_baseline": {
        "device": _STR,
        "found": _BOOL,
        "process_found": _BOOL,
        "interface": _STR,
        "enabled": _OPTIONAL_BOOL,
        "enabled_type": _STR,
        "pool_count": _INT,
        "pools": _LIST,
        "truncated": _BOOL,
        "error": _STR,
    },
    "dhcp_native_start_probe": {
        "device": _STR,
        "interface": _STR,
        "pool": _STR,
        "found": _BOOL,
        "attempted": _BOOL,
        "call_error": _STR,
        "pre_start": _STR,
        "post_start": _STR,
    },
    "dhcp_native_max_probe": {
        "device": _STR,
        "interface": _STR,
        "pool": _STR,
        "found": _BOOL,
        "attempted": _BOOL,
        "call_error": _STR,
        "pre_max": _INT,
        "post_max": _INT,
    },
    "dhcp_server_policy": {
        "device": _STR,
        "found": _BOOL,
        "process_found": _BOOL,
        "interface": _STR,
        "enabled": _OPTIONAL_BOOL,
        "enabled_type": _STR,
        "pool_count": _INT,
        "pools": _LIST,
        "truncated": _BOOL,
        "excluded_count": _INT,
        "exclusions": _LIST,
        "error": _STR,
    },
    "dhcp_native_gateway_probe": {
        "device": _STR,
        "interface": _STR,
        "pool": _STR,
        "field": _STR,
        "found": _BOOL,
        "attempted": _BOOL,
        "call_error": _STR,
        "pre_value": _STR,
        "post_value": _STR,
    },
    "dhcp_native_dns_probe": {
        "device": _STR,
        "interface": _STR,
        "pool": _STR,
        "field": _STR,
        "found": _BOOL,
        "attempted": _BOOL,
        "call_error": _STR,
        "pre_value": _STR,
        "post_value": _STR,
    },
    "dhcp_native_exclusion_probe": {
        "device": _STR,
        "interface": _STR,
        "found": _BOOL,
        "attempted": _BOOL,
        "call_error": _STR,
        "pre_count": _INT,
        "post_count": _INT,
    },
    "dhcp_native_enable_probe": {
        "device": _STR,
        "interface": _STR,
        "found": _BOOL,
        "policy_match": _BOOL,
        "clients_clear": _BOOL,
        "attempted": _BOOL,
        "call_error": _STR,
        "pre_enabled": _OPTIONAL_BOOL,
        "post_enabled": _OPTIONAL_BOOL,
    },
    "dhcp_native_client_mode_probe": {
        "server": _STR,
        "server_interface": _STR,
        "client": _STR,
        "client_interface": _STR,
        "policy_match": _BOOL,
        "inactive_clients_clear": _BOOL,
        "client_found": _BOOL,
        "attempted": _BOOL,
        "call_error": _STR,
        "pre_mode": _OPTIONAL_BOOL,
        "post_mode": _OPTIONAL_BOOL,
    },
    "dhcp_clients": {"clients": _LIST},
    "client_bindings": {"clients": _LIST},
    "dhcp_table": {
        "found": _BOOL,
        "process_found": _BOOL,
        "pool_found": _BOOL,
        "pool_name": _STR,
        "rows": _LIST,
        "termination": _STR,
        "error": _STR,
    },
    "dhcp_lease_calibration": {
        "device": _STR,
        "interface": _STR,
        "found": _BOOL,
        "process_found": _BOOL,
        "pools": _LIST,
        "error": _STR,
    },
    "dhcp_lease_tail": {
        "device": _STR,
        "interface": _STR,
        "found": _BOOL,
        "process_found": _BOOL,
        "pools": _LIST,
        "error": _STR,
    },
    "dhcp_events_register": {
        "owned": _BOOL,
        "registered": _INT,
        "errors": _LIST,
        "made_inert": _INT,
    },
    "dhcp_events_collect": {
        "owned": _BOOL,
        "events": _LIST,
        "releases": _LIST,
        "dropped": _BOOL,
    },
}

#: Bounded error text from inside the engine. It is defined once per script.
_ERR = (
    "var __er=function(x){var s='';try{s=String(x&&x.message?x.message:x);}"
    "catch(y){s='error';}return (s||'error').substring(0,200);};"
)
_NATIVE_POOL_GUARD = (
    "var __q=null;try{if(__p&&__p.isEnable()===false&&__p.getPoolCount()===1){"
    "var __candidate=__p.getPool('serverPool');"
    "if(__candidate&&String(__candidate.getDhcpPoolName())==='serverPool'){"
    "__q=__candidate;}}}catch(__z){}"
)
_OWN = "var __has=function(o,k){return Object.prototype.hasOwnProperty.call(o,k);};"


def _wrap(step: str, body: str) -> str:
    """Guard one probe body so an exception still reports a typed error."""
    return (
        "try{" + _ERR + _OWN + body + "}catch(__e){reportResult(JSON.stringify("
        "{step:" + json.dumps(step) + ",probe_error:String(__e).substring(0,200)"
        "}));}"
    )


def _type_error(payload: Mapping[str, Any], spec: Mapping[str, tuple]) -> str:
    for key, types in spec.items():
        if key not in payload:
            return f"missing:{key}"
        value = payload[key]
        if isinstance(value, bool) and bool not in types:
            return f"type:{key}"
        if not isinstance(value, types):
            return f"type:{key}"
    return ""


def parse_probe_reading(step: str, outcome: DispatchOutcome) -> ProbeReading:
    """Turn one dispatch outcome into a reading that the rules may trust."""
    if outcome.result is not ResultFact.CORRELATED:
        return ProbeReading(
            step,
            outcome.dispatch,
            outcome.result,
            False,
            cause=(outcome.detail or outcome.result.value)[:_MAX_CAUSE],
        )
    body = outcome.body
    if body is None or body.startswith(("PT_ERROR", "ERROR")):
        return ProbeReading(
            step,
            outcome.dispatch,
            ResultFact.ENGINE_ERROR,
            False,
            cause=("engine_error:" + str(body or ""))[:_MAX_CAUSE],
        )
    try:
        payload = json.loads(body)
    except (TypeError, ValueError):
        payload = None
    if not isinstance(payload, dict):
        return ProbeReading(
            step, outcome.dispatch, ResultFact.MALFORMED, False, cause="not_an_object"
        )
    if payload.get("probe_error"):
        return ProbeReading(
            step,
            outcome.dispatch,
            ResultFact.ENGINE_ERROR,
            False,
            cause=("probe_error:" + str(payload["probe_error"]))[:_MAX_CAUSE],
        )
    shape = _type_error(payload, _SPECS[step])
    if shape:
        return ProbeReading(
            step, outcome.dispatch, ResultFact.MALFORMED, False, cause="shape:" + shape
        )
    return ProbeReading(step, outcome.dispatch, ResultFact.CORRELATED, True, payload)


class PacketTracerDhcpCensusProbes:
    """Read DHCP census data through a caller's fixed transport."""

    def __init__(
        self,
        *,
        dispatch_and_wait: DispatchAndWait,
        timeout_seconds: float = 10.0,
        lease_reader_context: LeaseReaderContext | None = None,
    ) -> None:
        """Bind read-only probes and their lease reader provenance."""
        self._dispatch_and_wait = dispatch_and_wait
        self._timeout = timeout_seconds
        self._lease_reader_context = lease_reader_context

    def _read(
        self, step: str, script: str, timeout_seconds: float | None = None
    ) -> ProbeReading:
        timeout = self._timeout
        if timeout_seconds is not None:
            timeout = max(0.0, min(timeout, float(timeout_seconds)))
        return parse_probe_reading(
            step, self._dispatch_and_wait(_wrap(step, script), timeout)
        )

    def read_dhcp_clients(self, clients: Sequence[tuple[str, str]]) -> ProbeReading:
        """Read exact client ports, preserving raw mode/MAC/address/lease text."""
        return self._read(
            "dhcp_clients",
            f"var __n={json.dumps([list(item) for item in clients])},__rows=[];"
            "for(var __i=0;__i<__n.length;__i++){var __name=__n[__i][0],"
            "__if=__n[__i][1],__d=null,__p=null,__mode=null,__mt='absent',"
            "__mac='',__ip='',__mask='',__lease='',__error='';try{"
            "__d=ipc.network().getDevice(__name);if(__d){for(var __j=0;"
            "__j<__d.getPortCount();__j++){var __c=__d.getPortAt(__j);"
            "if(__c&&String(__c.getName())===__if){__p=__c;break;}}}"
            "if(__p){var __mv=__p.isDhcpClientOn();__mt=typeof __mv;"
            "if(__mt==='boolean'){__mode=__mv;}__mac=String(__p.getMacAddress())"
            ".substring(0,64);__ip=String(__p.getIpAddress()).substring(0,64);"
            "__mask=String(__p.getSubnetMask()).substring(0,64);"
            "var __cp=__d.getProcess('DhcpClient');var __data=__cp&&"
            "__cp.getDataOfPort(__if);if(__data){__lease=String("
            "__data.getLeaseTimeStr()).substring(0,64);}}}catch(__x){"
            "__error=__er(__x);}__rows.push({device:__name,interface:__if,"
            "found:!!__d,port_found:!!__p,mode:__mode,mode_type:__mt,mac:__mac,"
            "ipv4:__ip,netmask:__mask,lease_time:__lease,error:__error});}"
            "reportResult(JSON.stringify({clients:__rows}));",
        )

    def read_client_bindings(self, clients: Sequence[str]) -> ProbeReading:
        """Read each client's port address and configured gateway and resolver.

        The resolver comes from `DnsClient.getServerIp`, the getter measured
        at 0850de3. The gateway getter is documented only on the `HostIp`
        process, whose `getProcess('HostIp')` threw on PC-PT at 6e5e527; the
        reference makes the `Process` suffix optional, so both documented
        names are tried. Every getter runs in its own guard and reports its
        own error, so one failing process never hides another's answer. An
        absent process or getter is reported, never substituted. Read-only.
        """
        return self._read(
            "client_bindings",
            f"var __n={json.dumps([str(item) for item in clients])},__rows=[];"
            "var __names=['HostIp','HostIpProcess'];"
            "for(var __i=0;__i<__n.length;__i++){var __name=__n[__i],__d=null,"
            "__p=null,__ip='',__mask='',__dns='',__dnsApi=false,__dnsError='',"
            "__error='',__gws=[];try{__d=ipc.network().getDevice(__name);"
            "if(__d){for(var __j=0;__j<__d.getPortCount();__j++){"
            "var __c=__d.getPortAt(__j);if(__c&&String(__c.getName())==="
            "'FastEthernet0'){__p=__c;break;}}if(__p){__ip=String("
            "__p.getIpAddress()).substring(0,64);__mask=String("
            "__p.getSubnetMask()).substring(0,64);}}}catch(__x){"
            "__error=__er(__x);}if(__d){for(var __g=0;__g<__names.length;__g++){"
            "var __row={process:__names[__g],found:false,api:false,value:'',"
            "error:''};try{var __h=__d.getProcess(__names[__g]);__row.found=!!__h;"
            "__row.api=!!(__h&&typeof __h.getDefaultGateway==='function');"
            "if(__row.api){__row.value=String(__h.getDefaultGateway())"
            ".substring(0,64);}}catch(__x){__row.error=__er(__x);}"
            "__gws.push(__row);}try{var __k=__d.getProcess('DnsClient');"
            "__dnsApi=!!(__k&&typeof __k.getServerIp==='function');if(__dnsApi){"
            "__dns=String(__k.getServerIp()).substring(0,64);}}catch(__x){"
            "__dnsError=__er(__x);}}__rows.push({device:__name,found:!!__d,"
            "port_found:!!__p,ipv4:__ip,netmask:__mask,gateway_reads:__gws,"
            "dns_api:__dnsApi,dns_server:__dns,dns_error:__dnsError,"
            "error:__error});}"
            "reportResult(JSON.stringify({clients:__rows}));",
        )

    def read_dhcp_server_policy(self, server: str, interface: str) -> ProbeReading:
        """Read every physical pool and bounded global DHCP exclusion."""
        return self._read(
            "dhcp_server_policy",
            f"var __dn={json.dumps(server)},__if={json.dumps(interface)};"
            "var __d=ipc.network().getDevice(__dn);"
            "var __m=__d?__d.getProcess('DhcpServerMain'):null;"
            "var __p=__m&&__m.getDhcpServerProcessByPortName(__if);"
            "var __enabled=null,__etype='absent',__count=0,__pools=[],"
            "__tr=false,__excluded=0,__xs=[],__error='';if(__p){try{"
            "var __ev=__p.isEnable();__etype=typeof __ev;"
            "if(__etype==='boolean'){__enabled=__ev;}"
            "var __n=__p.getPoolCount();if(typeof __n!=='number'||!isFinite(__n)||"
            "__n<0||Math.floor(__n)!==__n){throw new Error('pool_count');}"
            "__count=__n;__tr=__n>16;for(var __i=0;__i<Math.min(__n,16);__i++){"
            "var __q=__p.getPoolAt(__i);if(!__q){throw new Error('pool_row');}"
            "__pools.push({name:String(__q.getDhcpPoolName()).substring(0,64),"
            "network:String(__q.getNetworkAddress()).substring(0,64),"
            "mask:String(__q.getSubnetMask()).substring(0,64),"
            "gateway:String(__q.getDefaultRouter()).substring(0,64),"
            "dns:String(__q.getDnsServerIp()).substring(0,64),"
            "start:String(__q.getStartIp()).substring(0,64),"
            "end:String(__q.getEndIp()).substring(0,64),max:__q.getMaxUsers()});}"
            "var __k=__p.getExcludedAddressCount();"
            "if(typeof __k!=='number'||!isFinite(__k)||__k<0||"
            "Math.floor(__k)!==__k||__k>16){throw new Error('excluded_count');}"
            "__excluded=__k;for(var __j=0;__j<__k;__j++){"
            "var __x=__p.getExcludedAddressAt(__j);"
            "if(!__x){throw new Error('excluded_row');}"
            "__xs.push({start:String(__x.first).substring(0,64),"
            "end:String(__x.second).substring(0,64)});}}"
            "catch(__z){__error=__er(__z);}}"
            "reportResult(JSON.stringify({device:__dn,found:!!__d,"
            "process_found:!!__p,interface:__if,enabled:__enabled,"
            "enabled_type:__etype,pool_count:__count,pools:__pools,"
            "truncated:__tr,excluded_count:__excluded,exclusions:__xs,"
            "error:__error}));",
        )

    #: The largest explicit index window one calibration may request per pool.
    #: It bounds the native loop before the script exists; it is not a claim
    #: about how many leases a pool holds.
    LEASE_CALIBRATION_MAX_WINDOW = 258
    #: One known row, one possible new row and the two indices that end a table.
    LEASE_TAIL_MAX_COUNT = 4

    @staticmethod
    def _lease_window_script(
        server: str, interface: str, requested: list[list], *, tail: bool = False
    ) -> str:
        """Read each `[pool, window]`, or each `[pool, window, first]` of a tail."""
        loop = (
            "__e.first=__req[__i][2];for(var __j=__e.first;__j<__e.first+__w;__j++)"
            if tail
            else "for(var __j=0;__j<__w;__j++)"
        )
        return (
            f"var __dn={json.dumps(server)};var __if={json.dumps(interface)};"
            f"var __req={json.dumps(requested)};var __d=ipc.network().getDevice(__dn);"
            "var __m=__d?__d.getProcess('DhcpServerMain'):null;"
            "var __p=__m&&__m.getDhcpServerProcessByPortName(__if);var __out=[];"
            "var __fields=['ipAddress','macAddress','leaseTime','port'];"
            "for(var __i=0;__i<__req.length;__i++){var __n=__req[__i][0],"
            "__w=__req[__i][1],__q=null,__qe='';try{__q=__p?__p.getPool(__n):null;}"
            "catch(__x){__qe=__er(__x);}var __e={requested:__n,found:!!__q,name:'',"
            "max:null,max_type:'absent',window:__w,entries:[],error:__qe};if(__q){"
            "try{__e.name=String(__q.getDhcpPoolName()).substring(0,64);}catch(__x){}"
            "try{var __mx=__q.getMaxUsers();__e.max_type=typeof __mx;if(typeof __mx"
            "==='number'&&isFinite(__mx)){__e.max=__mx;}}catch(__x){"
            "__e.max_type='throw';}" + loop + "{var __it={index:__j,"
            # Only the index call can report `throw`; a returned row whose
            # fields fail to read is `field_throw`, never a table end.
            "return_kind:'',error:'',row:null},__r=null,__rd=false;"
            "try{__r=__q.getLeaseAt(__j);__rd=true;}catch(__x){"
            "__it.return_kind='throw';__it.error=__er(__x);}if(__rd){"
            "if(__r===null){__it.return_kind='null';}else if(__r===undefined){"
            "__it.return_kind='undefined';}else{__it.return_kind=typeof __r;"
            "if(typeof __r==='object'){try{var __row={};"
            "for(var __k=0;__k<__fields.length;"
            "__k++){var __f=__fields[__k],__v=__r[__f];__row[__f+'_type']=typeof __v;"
            "__row[__f]=(__f==='leaseTime'&&typeof __v==='number'&&isFinite(__v))"
            "?__v:String(__v).substring(0,64);}__it.row=__row;}catch(__x){"
            "__it.return_kind='field_throw';__it.error=__er(__x);__it.row=null;}}}}"
            "__e.entries.push(__it);}}"
            "__out.push(__e);}reportResult(JSON.stringify({device:__dn,interface:__if,"
            "found:!!__d,process_found:!!__p,pools:__out,error:''}));"
        )

    def read_dhcp_lease_calibration(
        self,
        server: str,
        interface: str,
        pools: Sequence[tuple[str, int]],
    ) -> ProbeReading:
        """Read an explicit `getLeaseAt` index window of every named pool.

        Unlike `read_dhcp_table`, a null does not stop the scan: every index of
        the window is read, so a row after a null, a throw at one index and a
        repeated row are all observed rather than hidden by an assumed end.
        Each index keeps its return kind, exception text and, for an object,
        every documented field with its own `typeof`. `getMaxUsers` is read
        as configuration beside the rows and never as a count.
        """
        requested = []
        for name, window in pools:
            if (
                not isinstance(name, str)
                or not name
                or isinstance(window, bool)
                or not isinstance(window, int)
                or not 1 <= window <= self.LEASE_CALIBRATION_MAX_WINDOW
            ):
                raise ValueError("lease calibration window out of bounds")
            requested.append([name, window])
        if len(requested) > 64 or sum(window for _name, window in requested) > 1152:
            raise ValueError("lease calibration work out of bounds")
        reading = self._read(
            "dhcp_lease_calibration",
            self._lease_window_script(server, interface, requested),
        )
        if not reading.observed:
            return reading
        payload = dict(reading.payload)
        pools = payload.get("pools")
        if isinstance(pools, list):
            payload["pools"] = [
                decode_scan(pool, self._lease_reader_context)
                if isinstance(pool, dict)
                else pool
                for pool in pools
            ]
        return replace(reading, payload=payload)

    def read_dhcp_lease_tail(
        self,
        server: str,
        interface: str,
        tails: Sequence[tuple[str, int, int]],
    ) -> ProbeReading:
        """Read `(pool, first index, count)` at the end of every named table.

        Same reader, fields and end rules as `read_dhcp_lease_calibration`. The
        rows before `first` are not read, so this never proves a whole table.
        """
        requested = []
        for name, first, count in tails:
            if (
                not isinstance(name, str)
                or not name
                or type(first) is not int
                or type(count) is not int
                or first < 0
                or not 2 <= count <= self.LEASE_TAIL_MAX_COUNT
                or first + count > self.LEASE_CALIBRATION_MAX_WINDOW
            ):
                raise ValueError("lease tail window out of bounds")
            requested.append([name, count, first])
        if not 0 < len(requested) <= 64:
            raise ValueError("lease tail work out of bounds")
        reading = self._read(
            "dhcp_lease_tail",
            self._lease_window_script(server, interface, requested, tail=True),
        )
        if not reading.observed:
            return reading
        payload = dict(reading.payload)
        pools = payload.get("pools")
        if isinstance(pools, list):
            firsts = {name: first for name, _count, first in requested}
            payload["pools"] = [
                decode_scan(
                    pool,
                    self._lease_reader_context,
                    first=firsts.get(str(pool.get("requested")), 0),
                )
                if isinstance(pool, dict)
                else pool
                for pool in pools
            ]
        return replace(reading, payload=payload)


class PacketTracerQualificationProbes(PacketTracerDhcpCensusProbes):
    """The Q0 engine and Q1/Q3 private probes for one run.

    The instance is bound to one run identity and to the invocation's counted
    callables; it has no channel of its own and never chooses one.
    """

    def __init__(
        self,
        *,
        run_id: str,
        nonce: str,
        dispatch_and_wait: DispatchAndWait,
        send: Send,
        timeout_seconds: float = 10.0,
        lease_reader_context: LeaseReaderContext | None = None,
    ) -> None:
        """Bind the probes to one run and one fixed, counted channel."""
        super().__init__(
            dispatch_and_wait=dispatch_and_wait,
            timeout_seconds=timeout_seconds,
            lease_reader_context=lease_reader_context,
        )
        self._run = json.dumps(run_id)
        self._nonce = json.dumps(nonce)
        self._marker_root = "MCPQ-" + nonce[:16]
        self._send = send

    def _owned_bag(self) -> str:
        """Bind `__r` to this run's bag and `__own` to proven ownership.

        It creates nothing. The run key's name proves nothing either: another
        invocation can hold it, so ownership is the `owner` field the claim
        wrote, compared with this invocation's nonce in the same evaluation
        that is about to write or delete.
        """
        run, nonce = self._run, self._nonce
        return (
            "var __q=this.__mcpE6Q;var __present=!!(__q&&Object.prototype"
            f".hasOwnProperty.call(__q,{run}));var __r=__present?__q[{run}]:null;"
            f"var __own=!!(__r&&__r.owner==={nonce});"
        )

    def _observer_bag(self) -> str:
        """Bind observer state only after proving this invocation owns the bag."""
        return self._owned_bag() + "var __B=__own&&__r.unreg;"

    @staticmethod
    def _source(device: str) -> str:
        return (
            f"var __d=ipc.network().getDevice({json.dumps(device)});"
            "var __t=(__d&&typeof __d.getPort==='function')"
            f"?__d.getPort({json.dumps(TRIGGER_PORT)}):null;"
        )

    @staticmethod
    def _trigger(address: str, guard: str) -> str:
        """Re-address the source port once, reporting a failed setter."""
        return (
            f"var __te='';if({guard}){{try{{__t.setIpSubnetMask("
            f"{json.dumps(address)},{json.dumps(TRIGGER_MASK)});}}"
            "catch(__x){__te=__er(__x);}}"
        )

    @staticmethod
    def _register(entry: str, flag: str, error: str) -> str:
        event = json.dumps(OBSERVED_EVENT)
        return (
            f"var {flag}=false,{error}='';if(__t){{try{{"
            f"__t.registerEvent({event},null,{entry}.fn);{flag}=true;}}"
            f"catch(__x){{{error}=__er(__x);}}}}else{{{error}='source_port_absent';}}"
        )

    # -- M-ENG-1 -----------------------------------------------------------

    def write_bag_sentinel(self) -> ProbeReading:
        """Claim the run key, or reject a pre-existing one without writing.

        The existence check and the write are one decision in one evaluation.
        When the key already exists nothing at all is written -- not the
        sentinel, not the container -- so the collision the reading reports is
        a refusal with nothing to undo. A successful claim stamps `owner` with
        this invocation's nonce, which is what every later write and the
        release prove.
        """
        run, nonce = self._run, self._nonce
        return self._read(
            "eng_write",
            "var __g=(function(){return this;})();var __q=this.__mcpE6Q;"
            f"var __pre=!!(__q&&__has(__q,{run}));var __w=false,__own=false;"
            "if(!__pre){__q=this.__mcpE6Q=__q||{};"
            f"var __r=__q[{run}]={{owner:{nonce}}};"
            f"__r.sentinel={{nonce:{nonce}}};__w=true;__own=true;}}"
            "reportResult(JSON.stringify({step:'eng_write',"
            "receiver_is_global:this===__g,run_bag_preexisting:__pre,"
            "written:__w,owned:__own}));",
        )

    def read_and_release_bag_sentinel(self) -> ProbeReading:
        """Read the nonce in a separate evaluation; release only what this run owns.

        A value under the run key is reported whoever wrote it, because a
        foreign one is exactly what the rules need to see. Only an owned,
        nonce-matching sentinel is deleted.
        """
        nonce = self._nonce
        return self._read(
            "eng_read",
            "var __g=(function(){return this;})();"
            + self._owned_bag()
            + "var __s=__r&&__r.sentinel;"
            f"var __m=!!(__s&&__s.nonce==={nonce});var __rel=false;"
            "if(__own&&__m){delete __r.sentinel;__rel=!__has(__r,'sentinel');}"
            "reportResult(JSON.stringify({step:'eng_read',"
            "receiver_is_global:this===__g,owned:__own,found:!!__s,"
            "nonce_matches:__m,released:__rel}));",
        )

    # -- ATOM-1 ------------------------------------------------------------

    def queue_atomicity_contender(self, contender: str) -> QueueReceipt:
        """Queue one contender for the run-owned claim without waiting."""
        name = json.dumps(contender)
        script = (
            "try{"
            + self._owned_bag()
            + "if(__own){var __a=__r.atom=__r.atom||{log:[],claim:'',seq:0};"
            f"__a.log.push({{c:{name},s:'check',n:++__a.seq}});"
            "var __free=(__a.claim==='');var __w=0;"
            f"for(var __i=0;__i<{ATOMICITY_SPIN};__i++){{__w=(__w+__i)%9973;}}"
            f"__a.spin=__w;if(__free){{__a.claim={name};}}"
            f"__a.log.push({{c:{name},s:(__free?'claimed':'refused'),n:++__a.seq}});"
            "}}catch(__e){}"
        )
        accepted = bool(self._send(script))
        return QueueReceipt(
            step=f"contender_{contender}",
            accepted=accepted,
            dispatch=(
                DispatchFact.ACCEPTED if accepted else DispatchFact.ACCEPTANCE_UNKNOWN
            ),
        )

    def collect_atomicity(self) -> ProbeReading:
        """Collect the ordered contender log; release it only when complete."""
        return self._read(
            "atom_collect",
            self._owned_bag()
            + "if(!__present){reportResult(JSON.stringify({step:'atom_collect',"
            "probe_error:'run_bag_absent'}));}else if(!__own){reportResult("
            "JSON.stringify({step:'atom_collect',probe_error:'run_bag_not_owned'}));}"
            "else{var __a=__r.atom;if(!__a){reportResult(JSON.stringify("
            "{present:false,log:[],claim:'',"
            "terminal_steps:0,released:false}));}else{var __log=[],__t=0;"
            "for(var __i=0;__i<__a.log.length;__i++){var __v=__a.log[__i];"
            "if(__v.s==='claimed'||__v.s==='refused'){__t++;}"
            "if(__log.length<16){__log.push({c:String(__v.c),s:String(__v.s),"
            "n:Number(__v.n)});}}var __rel=false;"
            "if(__t===2&&__a.log.length===4){delete __r.atom;"
            "__rel=!__has(__r,'atom');}"
            "reportResult(JSON.stringify({present:true,log:__log,"
            "claim:String(__a.claim),terminal_steps:__t,released:__rel}));}}",
        )

    # -- M-UNREG-1 / M-UNREG-2 ---------------------------------------------

    def register_observer_and_trigger(self, device: str) -> ProbeReading:
        """Register cb1 on the device's port and trigger X by re-addressing it."""
        event = json.dumps(OBSERVED_EVENT)
        return self._read(
            "unreg_register",
            self._source(device) + "if(!__t){reportResult(JSON.stringify({found:false,"
            f"event:{event},registered1:false,"
            "register1_error:'source_port_absent',trigger_x:0,trigger_error:'',"
            "cb1_calls:0}));}"
            "else{" + self._owned_bag() + "if(!__own){reportResult("
            f"JSON.stringify({{found:true,event:{event},registered1:false,"
            "register1_error:'run_bag_not_owned',trigger_x:0,"
            "trigger_error:'',cb1_calls:0}));}else{"
            "var __B=__r.unreg={seq:0};"
            "__B.mk=function(e){return function(src,args){e.calls++;"
            "try{if(!e.ident&&src){e.ident={className:String(src.className||''),"
            "uuid:String(src.objectUuid||'')};}}catch(__x){}"
            "if(e.released){return;}if(e.events.length<8){var k=[];"
            "try{for(var n in args){if(k.length<8){k.push(String(n));}}}catch(__y){}"
            "e.events.push({seq:++__B.seq,className:String(src&&src.className||''),"
            "uuid:String(src&&src.objectUuid||''),"
            "eventName:String(src&&src.eventName||''),arg_keys:k});}};};"
            "var __e1=__B.cb1={calls:0,events:[],released:false,ident:null};"
            "__e1.fn=__B.mk(__e1);"
            + self._register("__e1", "__ok", "__err")
            + "var __x0=++__B.seq;"
            + self._trigger(TRIGGER_ADDRESSES[0], "__ok")
            + f"reportResult(JSON.stringify({{found:true,event:{event},"
            "registered1:__ok,register1_error:__err,trigger_x:__x0,"
            "trigger_error:__te,cb1_calls:__e1.calls}));}}",
        )

    def read_observer_and_register_zero_event(self, device: str) -> ProbeReading:
        """Read cb1's evidence and register cb2, which has seen no event."""
        return self._read(
            "unreg_evidence",
            self._observer_bag()
            + "if(!__present){reportResult(JSON.stringify({step:'unreg_evidence',"
            "probe_error:'run_bag_absent'}));}else if(!__own){reportResult("
            "JSON.stringify({step:'unreg_evidence',"
            "probe_error:'run_bag_not_owned'}));}else if(!__B||!__B.cb1){"
            "reportResult(JSON.stringify({step:'unreg_evidence',"
            "probe_error:'observer_bookkeeping_absent'}));}else{"
            + self._source(device)
            + "var __ev=[];for(var __i=0;__i<__B.cb1.events.length;__i++){"
            "var __v=__B.cb1.events[__i];__ev.push({seq:__v.seq,"
            "className:__v.className,uuid:__v.uuid,eventName:__v.eventName,"
            "arg_keys:__v.arg_keys});}"
            "var __e2=__B.cb2={calls:0,events:[],released:false,ident:null};"
            "__e2.fn=__B.mk(__e2);"
            + self._register("__e2", "__ok", "__err")
            + "reportResult(JSON.stringify({cb1_calls:__B.cb1.calls,cb1_events:__ev,"
            "registered2:__ok,register2_error:__err,cb2_calls:__e2.calls}));}",
        )

    def release_observers_and_trigger(self, device: str) -> ProbeReading:
        """Release cb1 by its observed identity, mark cb2 inert, add cb3, trigger Y."""
        event = json.dumps(OBSERVED_EVENT)
        return self._read(
            "unreg_release",
            self._observer_bag()
            + "if(!__present){reportResult(JSON.stringify({step:'unreg_release',"
            "probe_error:'run_bag_absent'}));}else if(!__own){reportResult("
            "JSON.stringify({step:'unreg_release',"
            "probe_error:'run_bag_not_owned'}));}else if(!__B||!__B.cb1||!__B.cb2){"
            "reportResult(JSON.stringify("
            "{step:'unreg_release',probe_error:'observer_bookkeeping_absent'}));}"
            "else{var __e1=__B.cb1,__e2=__B.cb2,__id=null;"
            "for(var __i=0;__i<__e1.events.length;__i++){var __v=__e1.events[__i];"
            f"if(__v.eventName==={event}&&__v.className&&__v.uuid){{__id=__v;break;}}}}"
            "var __av=(typeof _ScriptModule!=='undefined'&&!!_ScriptModule&&"
            "typeof _ScriptModule.unregisterIpcEventByID==='function');"
            "var __rel={attempted:false,available:__av,threw:'',return_type:''};"
            "if(__id&&__av){__rel.attempted=true;try{var __rv=_ScriptModule"
            f".unregisterIpcEventByID(__id.className,__id.uuid,{event},null,__e1.fn);"
            "__rel.return_type=typeof __rv;}catch(__x){__rel.threw=__er(__x);}}"
            "var __c2=__e2.calls;__e2.released=true;"
            + self._source(device)
            + "var __e3=__B.cb3={calls:0,events:[],released:false,ident:null};"
            "__e3.fn=__B.mk(__e3);"
            + self._register("__e3", "__ok3", "__err3")
            + "var __b1=__e1.calls,__b2=__e2.calls,__b3=__e3.calls;"
            "var __y=++__B.seq;__B.trigger_y=__y;__B.cb2_at_inert=__e2.events.length;"
            + self._trigger(TRIGGER_ADDRESSES[1], "__t")
            + "reportResult(JSON.stringify({release1:__rel,"
            "cb2_calls_before_inert:__c2,"
            "cb2_inert:true,registered3:__ok3,register3_error:__err3,"
            "cb1_calls_before_y:__b1,cb2_calls_before_y:__b2,cb3_calls_before_y:__b3,"
            "trigger_y:__y,trigger_error:__te}));}",
        )

    def read_post_release_and_drop(self) -> ProbeReading:
        """Read every counter after Y and drop the run's observer bookkeeping."""
        event = json.dumps(OBSERVED_EVENT)
        return self._read(
            "unreg_after",
            self._observer_bag()
            + "if(!__present){reportResult(JSON.stringify({step:'unreg_after',"
            "probe_error:'run_bag_absent'}));}else if(!__own){reportResult("
            "JSON.stringify({step:'unreg_after',"
            "probe_error:'run_bag_not_owned'}));}else if(!__B||!__B.cb1||!__B.cb2||"
            "!__B.cb3){reportResult(JSON.stringify("
            "{step:'unreg_after',probe_error:'observer_bookkeeping_absent'}));}"
            "else{var __e1=__B.cb1,__e2=__B.cb2,__e3=__B.cb3,__y=__B.trigger_y||0;"
            "var __after=function(e){var c=0;for(var i=0;i<e.events.length;i++){"
            "if(e.events[i].seq>__y){c++;}}return c;};"
            "var __av=(typeof _ScriptModule!=='undefined'&&!!_ScriptModule&&"
            "typeof _ScriptModule.unregisterIpcEventByID==='function');"
            "var __out={cb1_calls:__e1.calls,cb1_events_after_y:__after(__e1),"
            "cb2_calls:__e2.calls,cb2_events_after_inert:"
            "__e2.events.length-(__B.cb2_at_inert||0),cb3_calls:__e3.calls,"
            "cb3_events_after_y:__after(__e3)};"
            "var __release=function(e){var o={attempted:false,threw:'',"
            "return_type:''};if(e.ident&&e.ident.className&&e.ident.uuid&&__av){"
            "o.attempted=true;try{var rv=_ScriptModule.unregisterIpcEventByID("
            f"e.ident.className,e.ident.uuid,{event},null,e.fn);"
            "o.return_type=typeof rv;}catch(__x){o.threw=__er(__x);}}"
            "e.released=true;return o;};"
            "__e1.released=true;__out.release2=__release(__e2);"
            "__out.release3=__release(__e3);delete __r.unreg;"
            "__out.dropped=!__has(__r,'unreg');reportResult(JSON.stringify(__out));}",
        )

    def release_run_bag(self) -> ProbeReading:
        """Release this run's own key, and never another invocation's (finalizer).

        Ownership is proven in the same evaluation that would delete, so a
        lost claim acknowledgement cannot make this adopt a foreign key: an
        unowned key is read and reported, never marked and never deleted.
        Marking an observer inert bounds what it records; it does not detach
        it, so the coordinator keeps reporting every observer it could not
        prove released.
        """
        run = self._run
        return self._read(
            "bag_release",
            self._owned_bag() + f"var __had=!!(__q&&__has(__q,{run}));"
            "var __keys=[],__inert=0,__del=false;if(__had&&__own){"
            "for(var __k in __r){if(__keys.length<16){__keys.push(String(__k));}}"
            "var __B=__r.unreg;if(__B){var __n=['cb1','cb2','cb3'];"
            "for(var __i=0;__i<3;__i++){if(__B[__n[__i]]){"
            "__B[__n[__i]].released=true;__inert++;}}}"
            "var __D=__r.dhcp;if(__D&&__D.entries){for(var __j=0;"
            "__j<__D.entries.length;__j++){if(!__D.entries[__j].released){"
            "__D.entries[__j].released=true;__inert++;}}}"
            f"delete __q[{run}];__del=!__has(__q,{run});}}"
            "reportResult(JSON.stringify({had_run_bag:__had,owned:__own,"
            "keys:__keys,observers_marked_inert:__inert,deleted:__del,"
            f"present_after:!!(__q&&__has(__q,{run}))}}));",
        )

    # -- Q1 private probes on owned fixtures --------------------------------

    def _marker(self, label: str) -> str:
        return f"{self._marker_root}-{label}"

    def page_marker_texts(self) -> dict[str, str]:
        """Return this run's page texts and markers for the two page writes.

        The run-specific part is the CONTENT. The page itself is always the
        existing `index.html`: writing a new name is exactly what failed LIVE.
        """
        http, https = self._marker("H"), self._marker("S")
        return {
            "http_marker": http,
            "https_marker": https,
            "http_page": f"<html><body>{http}</body></html>",
            "https_page": f"<html><body>{https}</body></html>",
        }

    @staticmethod
    def _server(server: str) -> str:
        return (
            f"var __d=ipc.network().getDevice({json.dumps(server)});"
            "var __h=__d?__d.getProcess('HttpServer'):null;"
            "var __s=__d?__d.getProcess('HttpsServer'):null;"
        )

    @staticmethod
    def _cell() -> str:
        """Define `__cell(p, secure)`: one bounded, typed read of the index page.

        A throwing getter, an absent process or a null page is `read:false`
        with its cause -- unobserved, never an empty page.
        """
        page = json.dumps(INDEX_PAGE)
        return (
            "var __cell=function(p,secure){var c={read:false,error:'',length:0,"
            "content:'',truncated:false};if(!p){c.error='process_absent';return c;}"
            "try{if((secure?p.isHttpsEnabled():p.isEnabled())!==true){"
            "c.error='listener_not_enabled';return c;}"
            f"var v=p.getPage({page});if(v===null||v===undefined){{"
            "c.error='null_page';return c;}var t=String(v);c.read=true;"
            f"c.length=t.length;c.truncated=t.length>{PAGE_CONTENT_LIMIT};"
            f"c.content=t.substring(0,{PAGE_CONTENT_LIMIT});}}"
            "catch(x){c.error=__er(x);}return c;};"
        )

    def write_index_marker(self, server: str, handle: str) -> ProbeReading:
        """Bracket the index page through both handles, then write one marker.

        One evaluation reads the page through both handles and writes this
        run's marker page through `handle` only when both reads completed
        with non-empty, untruncated content. A failed or empty read is no
        evidence of a separate table, so nothing is written on it.
        """
        texts = self.page_marker_texts()
        target, page = (
            ("__h", texts["http_page"])
            if handle == "http"
            else (
                "__s",
                texts["https_page"],
            )
        )
        return self._read(
            "page_write",
            self._server(server)
            + self._cell()
            + "var __b={http:__cell(__h,false),https:__cell(__s,true)};var __w=false,__we='';"
            "var __ok=__b.http.read&&__b.https.read&&__b.http.length>0&&"
            "__b.https.length>0&&!__b.http.truncated&&!__b.https.truncated;"
            "var __blocked=false;if(__h&&__s&&__ok){"
            "try{__blocked=__h.isEnabled()!==true||__s.isHttpsEnabled()!==true;}"
            "catch(__x){__blocked=true;}if(!__blocked){try{"
            + target
            + ".setPageContents("
            f"{json.dumps(INDEX_PAGE)},{json.dumps(page)});__w=true;}}"
            "catch(__x){__we=__er(__x);}}}"
            "reportResult(JSON.stringify({http_found:!!__h,https_found:!!__s,"
            "reference_equal:(!!__h&&__h===__s),before:__b,written:__w,"
            "listener_blocked:__blocked,write_error:__we}));",
        )

    def read_index_cells(self, server: str) -> ProbeReading:
        """Read the index page through both handles, in its own evaluation."""
        return self._read(
            "page_read",
            self._server(server)
            + self._cell()
            + "reportResult(JSON.stringify({cells:{http:__cell(__h,false),"
            "https:__cell(__s,true)}}));",
        )

    @staticmethod
    def _listener_states() -> str:
        """Read each handle's enable flags and its actual listening port.

        `HttpServer::getPortNumber()` is documented as returning the port
        number of the HTTP service, so the record carries the port each handle
        reports instead of the port the caller assumed. The reader is guarded
        on its own and keeps its `typeof`: a refusal is a named absence, never
        a silent default.
        """
        return (
            "var __he=null,__se=null,__sp=null,__hp=null,__hpt='absent',"
            "__spn=null,__spt='absent';"
            "try{var value=__h?__h.isEnabled():null;__he=typeof value==='boolean'?value:null;}catch(__x){}"
            "try{var value=__s?__s.isHttpsEnabled():null;__se=typeof value==='boolean'?value:null;}catch(__x){}"
            "try{var value=__s?__s.isEnabled():null;__sp=typeof value==='boolean'?value:null;}catch(__x){}"
            "try{if(__h&&typeof __h.getPortNumber==='function'){"
            "var __hv=__h.getPortNumber();__hpt=typeof __hv;"
            "if(__hpt==='number'){__hp=__hv;}}}catch(__x){__hpt='threw';}"
            "try{if(__s&&typeof __s.getPortNumber==='function'){"
            "var __sv=__s.getPortNumber();__spt=typeof __sv;"
            "if(__spt==='number'){__spn=__sv;}}}catch(__x){__spt='threw';}"
        )

    @staticmethod
    def _ports_block(endpoints: Sequence[tuple[str, str]]) -> str:
        """Return the typed readiness read of the exact named ports.

        Documented readers only: `isPortUp`, `isProtocolUp`, `getLink` and
        `getLightStatus` on every named port, and `getIpAddress/getSubnetMask`
        where the port has them. Every reader is guarded on its own, so one
        refusal is a named cause and never a missing port. A boolean is
        reported only when the engine returned `typeof "boolean"`: the
        companion `*_type` field keeps a missing reader, a non-boolean return
        and an actual `false` apart, which `!!` would have collapsed into one
        observation. `light_status` follows the same rule with `number`, and
        its documented meaning is resolved by the domain, never here.

        A switch port's per-VLAN spanning-tree state is not in this block
        because no Port member exposes it; it is read through the registered
        `show spanning-tree` query instead, which is a different channel and a
        different evidence contract, not a missing capability.
        """
        named = json.dumps([list(item) for item in endpoints])
        return (
            f"var __ports={{}};var __n={named};"
            "for(var __i=0;__i<__n.length;__i++){"
            "var __c={device:__n[__i][0],interface:__n[__i][1],found:false,"
            "port_up:null,port_up_type:'absent',protocol_up:null,"
            "protocol_up_type:'absent',linked:null,link_type:'absent',"
            "light_status:null,light_status_type:'absent',"
            "ip:null,mask:null,error:''};"
            "try{var __dv=ipc.network().getDevice(__n[__i][0]);"
            "var __pt=__dv?__dv.getPort(__n[__i][1]):null;if(__pt){__c.found=true;"
            "try{var __pu=__pt.isPortUp();__c.port_up_type=typeof __pu;"
            "if(__c.port_up_type==='boolean'){__c.port_up=__pu;}}"
            "catch(__x){__c.port_up_type='threw';__c.error='isPortUp:'+__er(__x);}"
            "try{var __ru=__pt.isProtocolUp();__c.protocol_up_type=typeof __ru;"
            "if(__c.protocol_up_type==='boolean'){__c.protocol_up=__ru;}}"
            "catch(__x){__c.protocol_up_type='threw';"
            "__c.error=__c.error||('isProtocolUp:'+__er(__x));}"
            "try{var __lk=__pt.getLink();"
            "var __no=(__lk===null||__lk===undefined);"
            "__c.link_type=__no?'absent':(typeof __lk);__c.linked=!__no;}"
            "catch(__x){__c.link_type='threw';"
            "__c.error=__c.error||('getLink:'+__er(__x));}"
            "if(typeof __pt.getLightStatus==='function'){try{"
            "var __ls=__pt.getLightStatus();__c.light_status_type=typeof __ls;"
            "if(__c.light_status_type==='number'){__c.light_status=__ls;}}"
            "catch(__x){__c.light_status_type='threw';"
            "__c.error=__c.error||('getLightStatus:'+__er(__x));}}"
            "if(typeof __pt.getIpAddress==='function'){try{"
            "__c.ip=String(__pt.getIpAddress()).substring(0,64);"
            "__c.mask=String(__pt.getSubnetMask()).substring(0,64);}"
            "catch(__x){__c.error=__c.error||('getIpAddress:'+__er(__x));}}}}"
            "catch(__x){__c.error=__er(__x);}"
            "__ports[__n[__i][0]+'/'+__n[__i][1]]=__c;}"
        )

    def read_listener_readiness(
        self,
        server: str,
        endpoints: Sequence[tuple[str, str]],
        timeout_seconds: float | None = None,
    ) -> ProbeReading:
        """Read listener flags and the fixture links' endpoint readiness."""
        return self._read(
            "readiness",
            self._server(server)
            + self._listener_states()
            + self._ports_block(endpoints)
            + "reportResult(JSON.stringify({listeners:{http_enabled:__he,"
            "https_enabled:__se,https_process_enabled:__sp,"
            "http_port_number:__hp,http_port_number_type:__hpt,"
            "https_port_number:__spn,https_port_number_type:__spt},"
            "ports:__ports}));",
            timeout_seconds,
        )

    def read_port_readiness(
        self,
        endpoints: Sequence[tuple[str, str]],
        timeout_seconds: float | None = None,
    ) -> ProbeReading:
        """Read the exact fixture endpoints where no server process is involved."""
        return self._read(
            "port_readiness",
            self._ports_block(endpoints)
            + "reportResult(JSON.stringify({ports:__ports}));",
            timeout_seconds,
        )

    def prepare_marker_page(self, server: str, marker: str) -> ProbeReading:
        """Write the marked index through both handles and read both back.

        Both listeners stay as E6 enabled them, so the first fetch is an
        HTTP-mode positive control. The read-back is what the listener would
        serve: whether each handle's page now contains the marker.
        """
        page = json.dumps(f"<html><body>{marker}</body></html>")
        index = json.dumps(INDEX_PAGE)
        mark = json.dumps(marker)
        return self._read(
            "marker_page",
            self._server(server) + "var __err='',__iw={http:false,https:false};"
            "if(!__h||!__s){__err='process_absent';}"
            "else{try{if(__h.isEnabled()!==true||__s.isHttpsEnabled()!==true){"
            "__err='listener_not_enabled';}}catch(__x){__err=__er(__x);}}"
            "if(!__err){"
            "try{if(__h.isEnabled()!==true){__err='listener_not_enabled';}else{"
            f"__h.setPageContents({index},{page});__iw.http=true;}}}}"
            "catch(__x){__err='index_http:'+__er(__x);}"
            "try{if(__s.isHttpsEnabled()!==true){__err='listener_not_enabled';}else{"
            f"__s.setPageContents({index},{page});__iw.https=true;}}}}"
            "catch(__x){__err=__err||('index_https:'+__er(__x));}}"
            "var __mk=function(p,secure){var c={read:false,contains_marker:false,length:0,"
            "error:''};if(!p){c.error='process_absent';return c;}"
            "try{if((secure?p.isHttpsEnabled():p.isEnabled())!==true){"
            "c.error='listener_not_enabled';return c;}"
            f"var t=String(p.getPage({index}));c.read=true;c.length=t.length;"
            f"c.contains_marker=t.indexOf({mark})>=0;}}catch(__x){{c.error=__er(__x);}}"
            "return c;};"
            + self._listener_states()
            + "var __rb={http:__mk(__h,false),https:__mk(__s,true)};"
            + "reportResult(JSON.stringify({error:__err,index_written:__iw,"
            "readback:__rb,http_enabled:__he,https_enabled:__se,"
            "https_process_enabled:__sp}));",
        )

    def disable_dns(self, server: str) -> ProbeReading:
        """Stop an enabled DnsServerProcess and observe both native booleans."""
        return self._read(
            "dns_disable",
            "var d=ipc.network().getDevice(" + json.dumps(server) + ");"
            "var p=d?d.getProcess('DnsServer'):null;"
            "var b=p?p.isEnabled():null;if(b===true){p.setEnable(false);}"
            "reportResult(JSON.stringify({before:b,after:p?p.isEnabled():null}));",
        )

    def disable_http(self, server: str) -> ProbeReading:
        """Disable the HTTP listener and read both states back."""
        return self._read(
            "http_disable",
            self._server(server) + "var __err='';"
            "if(!__h){__err='process_absent';}else{try{__h.setEnable(false);}"
            "catch(__x){__err='disable_http:'+__er(__x);}}"
            + self._listener_states()
            + "reportResult(JSON.stringify({error:__err,http_enabled:__he,"
            "https_enabled:__se,https_process_enabled:__sp}));",
        )

    def disable_https(self, server: str) -> ProbeReading:
        """Disable the HTTPS listener and read both states back."""
        return self._read(
            "https_disable",
            self._server(server) + "var __err='';"
            "if(!__s){__err='process_absent';}else{try{__s.setHttpsEnable(false);}"
            "catch(__x){__err='disable_https:'+__er(__x);}}"
            + self._listener_states()
            + "reportResult(JSON.stringify({error:__err,http_enabled:__he,"
            "https_enabled:__se,https_process_enabled:__sp}));",
        )

    def read_client_resolvers(self, clients: Sequence[str]) -> ProbeReading:
        """Read `DnsClient.getServerIp()` on the named clients."""
        return self._read(
            "client_resolvers",
            f"var __o={{}};var __n={json.dumps(list(clients))};"
            "for(var __i=0;__i<__n.length;__i++){"
            "var __c={found:false,value:null,error:''};"
            "try{var __d=ipc.network().getDevice(__n[__i]);"
            "var __p=__d?__d.getProcess('DnsClient'):null;if(__p){__c.found=true;"
            "var __v=__p.getServerIp();__c.value=(__v===null||__v===undefined)"
            "?null:String(__v).substring(0,64);}}catch(__x){__c.error=__er(__x);}"
            "__o[__n[__i]]=__c;}reportResult(JSON.stringify({clients:__o}));",
        )

    # -- Q3 private probes on owned DHCP fixtures --------------------------

    def read_dhcp_server_baseline(self, server: str, interface: str) -> ProbeReading:
        """Read the exact interface binding and a bounded pool inventory.

        The subject is echoed back as `device`, so the admission rule compares
        the reading against the server it asked about instead of trusting that
        the answer came from the right device.
        """
        return self._read(
            "dhcp_server_baseline",
            f"var __dn={json.dumps(server)};var __d=ipc.network().getDevice(__dn);"
            "var __m=__d?__d.getProcess('DhcpServerMain'):null;"
            f"var __if={json.dumps(interface)};"
            "var __p=__m&&__m.getDhcpServerProcessByPortName(__if);"
            "var __enabled=null,__etype='absent',__count=0,__pools=[],"
            "__tr=false,__error='';if(__p){try{var __ev=__p.isEnable();"
            "__etype=typeof __ev;if(__etype==='boolean'){__enabled=__ev;}"
            "var __n=__p.getPoolCount();if(typeof __n!=='number'||!isFinite(__n)||"
            "__n<0||Math.floor(__n)!==__n){throw new Error('pool_count');}"
            "__count=__n;__tr=__n>16;for(var __i=0;__i<Math.min(__n,16);__i++){"
            "var __q=__p.getPoolAt(__i);if(!__q){throw new Error('pool_row');}"
            "__pools.push({name:String(__q.getDhcpPoolName()).substring(0,64),"
            "network:String(__q.getNetworkAddress()).substring(0,64),"
            "mask:String(__q.getSubnetMask()).substring(0,64),"
            "gateway:String(__q.getDefaultRouter()).substring(0,64),"
            "dns:String(__q.getDnsServerIp()).substring(0,64),"
            "start:String(__q.getStartIp()).substring(0,64),"
            "end:String(__q.getEndIp()).substring(0,64),max:__q.getMaxUsers()});}}"
            "catch(__x){__error=__er(__x);}}"
            "reportResult(JSON.stringify({device:__dn,found:!!__d,"
            "process_found:!!__p,interface:__if,enabled:__enabled,"
            "enabled_type:__etype,pool_count:__count,pools:__pools,"
            "truncated:__tr,error:__error}));",
        )

    def probe_native_pool_start(
        self, server: str, interface: str, start: str
    ) -> ProbeReading:
        """Test one documented native-pool setter on an owned fixture.

        This fixed probe runs only under a diagnostic effect grant. Its
        correlated reply describes the call and immediate readback; the
        orchestrator must also compare complete inventory before and after.
        An absent or unreadable pool is never written.
        """
        return self._read(
            "dhcp_native_start_probe",
            f"var __dn={json.dumps(server)},__if={json.dumps(interface)},"
            f"__start={json.dumps(start)},__name='serverPool';"
            "var __d=ipc.network().getDevice(__dn);"
            "var __m=__d?__d.getProcess('DhcpServerMain'):null;"
            "var __p=__m&&__m.getDhcpServerProcessByPortName(__if);"
            + _NATIVE_POOL_GUARD
            + "var __pre='',__post='',__attempted=false,__error='';"
            "if(__q){try{if(__p.getExcludedAddressCount()===0){"
            "__pre=String(__q.getStartIp()).substring(0,64);"
            "__attempted=true;__q.setStartIp(__start);}}"
            "catch(__x){__error=__er(__x);}"
            "try{__post=String(__q.getStartIp()).substring(0,64);"
            "}catch(__x){if(!__error){__error='post_read:'+__er(__x);}}}"
            "reportResult(JSON.stringify({device:__dn,interface:__if,"
            "pool:__name,found:!!__q,attempted:__attempted,call_error:__error,"
            "pre_start:__pre,post_start:__post}));",
        )

    def probe_native_pool_max(
        self, server: str, interface: str, max_users: int
    ) -> ProbeReading:
        """Test documented `setMaxUsers` on the owned native pool once."""
        if (
            isinstance(max_users, bool)
            or not isinstance(max_users, int)
            or not 1 <= max_users <= 65_536
        ):
            raise ValueError("native pool capacity is out of bounds")
        return self._read(
            "dhcp_native_max_probe",
            f"var __dn={json.dumps(server)},__if={json.dumps(interface)},"
            f"__max={json.dumps(max_users)},__name='serverPool';"
            "var __d=ipc.network().getDevice(__dn);"
            "var __m=__d?__d.getProcess('DhcpServerMain'):null;"
            "var __p=__m&&__m.getDhcpServerProcessByPortName(__if);"
            + _NATIVE_POOL_GUARD
            + "var __pre=null,__post=null,__attempted=false,__error='';"
            "if(__q){try{var __v=__q.getMaxUsers();"
            "if(typeof __v==='number'&&isFinite(__v)&&Math.floor(__v)===__v&&"
            "__p.getExcludedAddressCount()===0){"
            "__pre=__v;__attempted=true;__q.setMaxUsers(__max);}}"
            "catch(__x){__error=__er(__x);}"
            "try{var __w=__q.getMaxUsers();"
            "if(typeof __w==='number'&&isFinite(__w)&&Math.floor(__w)===__w){"
            "__post=__w;}}catch(__x){if(!__error){__error='post_read:'+__er(__x);}}}"
            "reportResult(JSON.stringify({device:__dn,interface:__if,"
            "pool:__name,found:!!__q,attempted:__attempted,call_error:__error,"
            "pre_max:__pre,post_max:__post}));",
        )

    def _native_pool_address_probe(
        self, step: str, server: str, interface: str, value: str
    ) -> ProbeReading:
        """Bracket one of two fixed documented native-pool IP setters."""
        methods = {
            "dhcp_native_gateway_probe": (
                "gateway",
                "getDefaultRouter",
                "setDefaultRouter",
            ),
            "dhcp_native_dns_probe": ("dns", "getDnsServerIp", "setDnsServerIp"),
        }
        field, getter, setter = methods[step]
        return self._read(
            step,
            f"var __dn={json.dumps(server)},__if={json.dumps(interface)},"
            f"__value={json.dumps(value)},__field={json.dumps(field)};"
            "var __d=ipc.network().getDevice(__dn);"
            "var __m=__d?__d.getProcess('DhcpServerMain'):null;"
            "var __p=__m&&__m.getDhcpServerProcessByPortName(__if);"
            + _NATIVE_POOL_GUARD
            + "var __pre='',__post='',__attempted=false,__error='';"
            f"if(__q){{try{{if(__p.getExcludedAddressCount()===0){{"
            f"__pre=String(__q.{getter}()).substring(0,64);"
            f"__attempted=true;__q.{setter}(__value);}}}}"
            "catch(__x){__error=__er(__x);}"
            f"try{{__post=String(__q.{getter}()).substring(0,64);}}"
            "catch(__x){if(!__error){__error='post_read:'+__er(__x);}}}"
            "reportResult(JSON.stringify({device:__dn,interface:__if,"
            "pool:'serverPool',field:__field,found:!!__q,"
            "attempted:__attempted,call_error:__error,"
            "pre_value:__pre,post_value:__post}));",
        )

    def probe_native_pool_gateway(
        self, server: str, interface: str, gateway: str
    ) -> ProbeReading:
        """Test documented native `setDefaultRouter` once."""
        return self._native_pool_address_probe(
            "dhcp_native_gateway_probe", server, interface, gateway
        )

    def probe_native_pool_dns(
        self, server: str, interface: str, dns_server: str
    ) -> ProbeReading:
        """Test documented native `setDnsServerIp` once."""
        return self._native_pool_address_probe(
            "dhcp_native_dns_probe", server, interface, dns_server
        )

    def probe_native_exclusion(
        self,
        server: str,
        interface: str,
        start: str,
        end: str,
        *,
        expected_prior: Sequence[Mapping[str, str]] = (),
    ) -> ProbeReading:
        """Test one documented `addExcludedAddress` interval once."""
        return self._read(
            "dhcp_native_exclusion_probe",
            f"var __dn={json.dumps(server)},__if={json.dumps(interface)},"
            f"__start={json.dumps(start)},__end={json.dumps(end)},"
            f"__expected={json.dumps([[item['start'], item['end']] for item in expected_prior])};"
            "var __d=ipc.network().getDevice(__dn);"
            "var __m=__d?__d.getProcess('DhcpServerMain'):null;"
            "var __p=__m&&__m.getDhcpServerProcessByPortName(__if);"
            + _NATIVE_POOL_GUARD
            + "var __pre=null,__post=null,__attempted=false,__error='';"
            "if(__q){try{var __n=__p.getExcludedAddressCount();"
            "if(typeof __n==='number'&&isFinite(__n)&&__n>=0&&"
            "Math.floor(__n)===__n&&__n===__expected.length){"
            "var __actual=[];for(var __i=0;__i<__n;__i++){"
            "var __x=__p.getExcludedAddressAt(__i);"
            "if(!__x){throw new Error('excluded_row');}"
            "__actual.push([String(__x.first),String(__x.second)]);}"
            "__actual.sort();__expected.sort();"
            "if(JSON.stringify(__actual)===JSON.stringify(__expected)){"
            "__pre=__n;__attempted=true;__p.addExcludedAddress(__start,__end);}}}"
            "catch(__x){__error=__er(__x);}"
            "try{var __k=__p.getExcludedAddressCount();"
            "if(typeof __k==='number'&&isFinite(__k)&&__k>=0&&"
            "Math.floor(__k)===__k){__post=__k;}}"
            "catch(__x){if(!__error){__error='post_read:'+__er(__x);}}}"
            "reportResult(JSON.stringify({device:__dn,interface:__if,"
            "found:!!__q,attempted:__attempted,call_error:__error,"
            "pre_count:__pre,post_count:__post}));",
        )

    def probe_native_server_enable(
        self,
        server: str,
        interface: str,
        expected_row: Mapping[str, object],
        expected_exclusions: Sequence[Mapping[str, str]],
        clients: Sequence[tuple[str, str]],
    ) -> ProbeReading:
        """Enable once only if the live process still has the exact policy."""
        expected_pairs = [[item["start"], item["end"]] for item in expected_exclusions]
        return self._read(
            "dhcp_native_enable_probe",
            f"var __dn={json.dumps(server)},__if={json.dumps(interface)},"
            f"__want={json.dumps(dict(expected_row))},"
            f"__wex={json.dumps(expected_pairs)},"
            f"__clients={json.dumps([list(item) for item in clients])};"
            "var __d=ipc.network().getDevice(__dn);"
            "var __m=__d?__d.getProcess('DhcpServerMain'):null;"
            "var __p=__m&&__m.getDhcpServerProcessByPortName(__if);"
            "var __pre=null,__post=null,__match=false,__clear=true,"
            "__attempted=false,__error='';"
            "try{if(__clients.length!==2){__clear=false;}"
            "for(var __j=0;__j<__clients.length&&__clear;__j++){"
            "var __cn=__clients[__j][0],__ci=__clients[__j][1];"
            "var __cd=ipc.network().getDevice(__cn),__cp=null;"
            "if(!__cd){__clear=false;break;}"
            "var __count=__cd.getPortCount();"
            "if(typeof __count!=='number'||__count<0||__count>32){"
            "__clear=false;break;}"
            "for(var __k=0;__k<__count;__k++){"
            "var __v=__cd.getPortAt(__k);"
            "if(__v&&String(__v.getName())===__ci){__cp=__v;break;}}"
            "if(!__cp||__cp.isDhcpClientOn()!==false){__clear=false;break;}"
            "var __ip=String(__cp.getIpAddress());"
            "var __mask=String(__cp.getSubnetMask());"
            "if((__ip!==''&&__ip!=='0.0.0.0')||"
            "(__mask!==''&&__mask!=='0.0.0.0')){__clear=false;break;}}}"
            "catch(__x){__clear=false;__error=__er(__x);}"
            "if(__p&&__clear){try{var __ev=__p.isEnable();"
            "if(typeof __ev==='boolean'){__pre=__ev;}"
            "if(__ev===false&&__p.getPoolCount()===1){"
            "var __q=__p.getPool('serverPool');if(__q){"
            "var __row={name:String(__q.getDhcpPoolName()),"
            "network:String(__q.getNetworkAddress()),"
            "mask:String(__q.getSubnetMask()),"
            "gateway:String(__q.getDefaultRouter()),"
            "dns:String(__q.getDnsServerIp()),"
            "start:String(__q.getStartIp()),end:String(__q.getEndIp()),"
            "max:__q.getMaxUsers()};"
            "var __n=__p.getExcludedAddressCount();"
            "if(typeof __n==='number'&&isFinite(__n)&&"
            "Math.floor(__n)===__n&&__n===__wex.length){"
            "var __xs=[];for(var __i=0;__i<__n;__i++){"
            "var __x=__p.getExcludedAddressAt(__i);"
            "if(!__x){throw new Error('excluded_row');}"
            "__xs.push([String(__x.first),String(__x.second)]);}"
            "__xs.sort();__wex.sort();"
            "__match=JSON.stringify(__row)===JSON.stringify(__want)&&"
            "JSON.stringify(__xs)===JSON.stringify(__wex);"
            "if(__match){__attempted=true;__p.setEnable(true);}}}}}"
            "catch(__x){__error=__er(__x);}"
            "try{var __postRaw=__p.isEnable();"
            "if(typeof __postRaw==='boolean'){__post=__postRaw;}}"
            "catch(__x){if(!__error){__error='post_read:'+__er(__x);}}}"
            "reportResult(JSON.stringify({device:__dn,interface:__if,found:!!__p,"
            "policy_match:__match,clients_clear:__clear,"
            "attempted:__attempted,call_error:__error,"
            "pre_enabled:__pre,post_enabled:__post}));",
        )

    def probe_native_client_mode(
        self,
        server: str,
        server_interface: str,
        client: str,
        client_interface: str,
        expected_row: Mapping[str, object],
        expected_exclusions: Sequence[Mapping[str, str]],
        inactive_clients: Sequence[tuple[str, str]],
    ) -> ProbeReading:
        """Activate one client only under the live exact enabled pool policy."""
        expected_pairs = [[item["start"], item["end"]] for item in expected_exclusions]
        return self._read(
            "dhcp_native_client_mode_probe",
            f"var __sn={json.dumps(server)},__si={json.dumps(server_interface)},"
            f"__cn={json.dumps(client)},__ci={json.dumps(client_interface)},"
            f"__want={json.dumps(dict(expected_row))},"
            f"__wex={json.dumps(expected_pairs)},"
            f"__inactive={json.dumps([list(item) for item in inactive_clients])};"
            "var __sd=ipc.network().getDevice(__sn);"
            "var __sm=__sd?__sd.getProcess('DhcpServerMain'):null;"
            "var __sp=__sm&&__sm.getDhcpServerProcessByPortName(__si);"
            "var __cd=ipc.network().getDevice(__cn),__cp=null;"
            "var __match=false,__inactiveClear=true,__pre=null,__post=null,"
            "__attempted=false,__error='';"
            "try{if(__cd){var __ports=__cd.getPortCount();"
            "if(typeof __ports==='number'&&__ports>=0&&__ports<=32){"
            "for(var __j=0;__j<__ports;__j++){var __v=__cd.getPortAt(__j);"
            "if(__v&&String(__v.getName())===__ci){__cp=__v;break;}}}}"
            "if(__cp){var __mode=__cp.isDhcpClientOn();"
            "if(typeof __mode==='boolean'){__pre=__mode;}}"
            "if(__inactive.length!==1){__inactiveClear=false;}"
            "for(var __t=0;__t<__inactive.length&&__inactiveClear;__t++){"
            "var __id=ipc.network().getDevice(__inactive[__t][0]),__ip=null;"
            "if(!__id){__inactiveClear=false;break;}"
            "var __num=__id.getPortCount();"
            "if(typeof __num!=='number'||__num<0||__num>32){"
            "__inactiveClear=false;break;}"
            "for(var __z=0;__z<__num;__z++){var __port=__id.getPortAt(__z);"
            "if(__port&&String(__port.getName())===__inactive[__t][1]){"
            "__ip=__port;break;}}"
            "if(!__ip||__ip.isDhcpClientOn()!==false){"
            "__inactiveClear=false;break;}"
            "var __addr=String(__ip.getIpAddress());"
            "var __mask=String(__ip.getSubnetMask());"
            "if((__addr!==''&&__addr!=='0.0.0.0')||"
            "(__mask!==''&&__mask!=='0.0.0.0')){"
            "__inactiveClear=false;break;}}"
            "var __ownIp=__cp?String(__cp.getIpAddress()):'';"
            "var __ownMask=__cp?String(__cp.getSubnetMask()):'';"
            "if(__sp&&__cp&&__pre===false&&__inactiveClear&&"
            "(__ownIp===''||__ownIp==='0.0.0.0')&&"
            "(__ownMask===''||__ownMask==='0.0.0.0')&&"
            "__sp.isEnable()===true&&"
            "__sp.getPoolCount()===1){var __q=__sp.getPool('serverPool');"
            "if(__q){var __row={name:String(__q.getDhcpPoolName()),"
            "network:String(__q.getNetworkAddress()),"
            "mask:String(__q.getSubnetMask()),"
            "gateway:String(__q.getDefaultRouter()),"
            "dns:String(__q.getDnsServerIp()),"
            "start:String(__q.getStartIp()),end:String(__q.getEndIp()),"
            "max:__q.getMaxUsers()};"
            "var __n=__sp.getExcludedAddressCount();"
            "if(typeof __n==='number'&&isFinite(__n)&&"
            "Math.floor(__n)===__n&&__n===__wex.length){"
            "var __xs=[];for(var __i=0;__i<__n;__i++){"
            "var __x=__sp.getExcludedAddressAt(__i);"
            "if(!__x){throw new Error('excluded_row');}"
            "__xs.push([String(__x.first),String(__x.second)]);}"
            "__xs.sort();__wex.sort();"
            "__match=JSON.stringify(__row)===JSON.stringify(__want)&&"
            "JSON.stringify(__xs)===JSON.stringify(__wex);"
            "if(__match){__attempted=true;"
            "configurePcIp(__cn,true,null,null,null,null,__ci);}}}}}"
            "catch(__x){__error=__er(__x);}"
            "if(__cp){try{var __m=__cp.isDhcpClientOn();"
            "if(typeof __m==='boolean'){__post=__m;}}"
            "catch(__x){if(!__error){__error='post_read:'+__er(__x);}}}"
            "reportResult(JSON.stringify({server:__sn,server_interface:__si,"
            "client:__cn,client_interface:__ci,policy_match:__match,"
            "inactive_clients_clear:__inactiveClear,"
            "client_found:!!__cp,attempted:__attempted,call_error:__error,"
            "pre_mode:__pre,post_mode:__post}));",
        )

    def read_dhcp_table(
        self, server: str, interface: str, pool_name: str
    ) -> ProbeReading:
        """Read at most four raw lease rows and name the observed termination."""
        return self._read(
            "dhcp_table",
            f"var __d=ipc.network().getDevice({json.dumps(server)});"
            "var __m=__d?__d.getProcess('DhcpServerMain'):null;"
            f"var __p=__m&&__m.getDhcpServerProcessByPortName({json.dumps(interface)});"
            f"var __q=__p&&__p.getPool({json.dumps(pool_name)});"
            "var __rows=[],__term='not_started',__error='';if(__q){"
            "__term='bound';for(var __i=0;__i<4;__i++){try{var __r="
            "__q.getLeaseAt(__i);if(!__r){__term='null';break;}__rows.push({"
            "ipAddress:String(__r.ipAddress).substring(0,64),macAddress:String("
            "__r.macAddress).substring(0,64),leaseTime:__r.leaseTime,port:String("
            "__r.port).substring(0,64)});}catch(__x){__term='throw';__error="
            "__er(__x);break;}}}reportResult(JSON.stringify({found:!!__d,"
            "process_found:!!__p,pool_found:!!__q,pool_name:__q?String("
            "__q.getDhcpPoolName()).substring(0,64):'',rows:__rows,"
            "termination:__term,error:__error}));",
        )

    def register_dhcp_observers(
        self, clients: Sequence[tuple[str, str]]
    ) -> ProbeReading:
        """Register two bounded event callbacks on each owned client port.

        Unreachable in the amended Q3 profile, which declares M-DHCP-3 OMITTED.
        The subscription is made on the port, while Cisco documents
        `dhcpSucceed`/`dhcpFailed` on `DhcpClientProcess`, so the event source
        identity is unqualified; the Node stub emits them as `HostPort`, which
        masks the mismatch rather than measuring it. Nothing calls this until a
        separately reviewed event change fixes source identity, correlation and
        release evidence.
        """
        return self._read(
            "dhcp_events_register",
            self._owned_bag()
            + f"var __n={json.dumps([list(item) for item in clients])},__ok=0,"
            "__errors=[],__inert=0;if(__own){var __B=__r.dhcp={seq:0,entries:[]};"
            "var __events=['dhcpSucceed','dhcpFailed'];for(var __i=0;"
            "__i<__n.length;__i++){var __d=ipc.network().getDevice(__n[__i][0]);"
            "var __p=__d?__d.getPort(__n[__i][1]):null;for(var __j=0;"
            "__j<__events.length;__j++){var __e={device:__n[__i][0],"
            "interface:__n[__i][1],event:__events[__j],calls:0,events:[],"
            "released:false,ident:null};__e.fn=(function(e){return function(src,args){"
            "e.calls++;if(e.released){return;}try{if(!e.ident&&src){e.ident={"
            "className:String(src.className||''),uuid:String(src.objectUuid||'')};}}"
            "catch(__z){}if(e.events.length<8){var __a={};try{for(var __k in args){"
            "if(Object.keys(__a).length<8){__a[String(__k).substring(0,32)]="
            "String(args[__k]).substring(0,64);}}}catch(__z){}e.events.push({"
            "seq:++__B.seq,event:e.event,args:__a});}};})(__e);__B.entries.push(__e);"
            "try{if(!__p){throw new Error('port_absent');}__p.registerEvent("
            "__e.event,null,__e.fn);__ok++;}catch(__x){__errors.push({device:"
            "__e.device,event:__e.event,error:__er(__x)});}}}if(__errors.length){"
            "for(var __x=0;__x<__B.entries.length;__x++){if(!__B.entries[__x].released){"
            "__B.entries[__x].released=true;__inert++;}}}}reportResult(JSON.stringify({"
            "owned:__own,registered:__ok,errors:__errors,made_inert:__inert}));",
        )

    def collect_dhcp_observers(self) -> ProbeReading:
        """Read bounded event rows, release by identity where possible, then drop.

        Unreachable in the amended Q3 profile for the reason recorded on
        `register_dhcp_observers`. An unregister attempt that did not throw is
        not observed detachment, so this reading cannot resolve the resources
        it releases.
        """
        return self._read(
            "dhcp_events_collect",
            self._owned_bag()
            + "var __events=[],__releases=[],__dropped=false;if(__own&&__r.dhcp){"
            "var __B=__r.dhcp;for(var __i=0;__i<__B.entries.length;__i++){"
            "var __e=__B.entries[__i];for(var __j=0;__j<__e.events.length;__j++){"
            "if(__events.length<32){__events.push({device:__e.device,interface:"
            "__e.interface,event:__e.events[__j].event,seq:__e.events[__j].seq,"
            "args:__e.events[__j].args});}}var __o={device:__e.device,event:"
            "__e.event,attempted:false,threw:'',return_type:'',inert:false};"
            "var __av=typeof _ScriptModule!=='undefined'&&_ScriptModule&&typeof "
            "_ScriptModule.unregisterIpcEventByID==='function';if(__e.ident&&"
            "__e.ident.className&&__e.ident.uuid&&__av){__o.attempted=true;try{"
            "var __rv=_ScriptModule.unregisterIpcEventByID(__e.ident.className,"
            "__e.ident.uuid,__e.event,null,__e.fn);__o.return_type=typeof __rv;}"
            "catch(__x){__o.threw=__er(__x);}}else{__o.inert=true;}__e.released=true;"
            "__releases.push(__o);}delete __r.dhcp;__dropped=!__has(__r,'dhcp');}"
            "reportResult(JSON.stringify({owned:__own,events:__events,releases:"
            "__releases,dropped:__dropped}));",
        )
