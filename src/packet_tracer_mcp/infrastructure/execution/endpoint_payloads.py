"""Endpoint addressing scripts as text; nothing here can send one.

Every value reaches the script through ``json.dumps``. The dispatcher that owns
the channel decides whether and how a script is sent.
"""

from __future__ import annotations

import json

from ...domain.enterprise.models.configuration import (
    SetEndpointDhcp,
    SetEndpointStaticAddress,
)
from ...domain.enterprise.services.native_dhcp_policy import MAX_NATIVE_INACTIVE_CLIENTS

#: The only server pool whose native client mode has a measured guard.
NATIVE_POOL_NAME = "serverPool"
_INERT_CALL = "try{}catch(__e){}"


def native_binding_is_supported(action: SetEndpointDhcp) -> bool:
    """Return whether the action names the one server binding a guard can read."""
    return bool(
        action.native_effective_pool_name == NATIVE_POOL_NAME
        and action.native_server_device_name
        and action.native_server_interface
        and len(action.native_inactive_clients) <= MAX_NATIVE_INACTIVE_CLIENTS
    )


def endpoint_call_script(action: SetEndpointStaticAddress | SetEndpointDhcp) -> str:
    """Render one addressing call that cannot leave a modal behind it."""
    if isinstance(action, SetEndpointStaticAddress):
        return "try{" + _static_address_call(action) + "}catch(__e){}"
    if not action.native_effective_pool_name:
        return "try{" + _dhcp_mode_call(action) + "}catch(__e){}"
    if not native_binding_is_supported(action):
        return _INERT_CALL
    return _guarded_dhcp_mode_call(action)


def _static_address_call(action: SetEndpointStaticAddress) -> str:
    arguments = ",".join(
        (
            json.dumps(action.device_name),
            "false",
            json.dumps(action.ipv4),
            json.dumps(action.netmask),
            json.dumps(action.gateway),
            json.dumps(action.dns_server or ""),
            json.dumps(action.interface),
        )
    )
    return "configurePcIp(" + arguments + ");"


def _dhcp_mode_call(action: SetEndpointDhcp) -> str:
    name = json.dumps(action.device_name)
    interface = json.dumps(action.interface)
    arguments = ",".join((name, "true", "null", "null", "null", "null", interface))
    return "configurePcIp(" + arguments + ");"


def _guarded_dhcp_mode_call(action: SetEndpointDhcp) -> str:
    """Call only when the same evaluation proves the authority still idle.

    The server process must be disabled with its one untouched pool, every
    named foreign client must be inactive and unaddressed, and the client
    itself must be unaddressed and out of DHCP mode.
    """
    name = json.dumps(action.device_name)
    interface = json.dumps(action.interface)
    call = _dhcp_mode_call(action)
    server = json.dumps(action.native_server_device_name)
    server_interface = json.dumps(action.native_server_interface)
    inactive = json.dumps([list(item) for item in action.native_inactive_clients])
    return (
        "var __nativeAttempted=false,__nativeError='';"
        "var __others=" + inactive + ",__inactiveClear=true;"
        "try{var __sd=ipc.network().getDevice("
        + server
        + ");var __sm=__sd&&__sd.getProcess('DhcpServerMain');"
        "var __sp=__sm&&__sm.getDhcpServerProcessByPortName("
        + server_interface
        + ");var __q=__sp&&__sp.getPool('serverPool');"
        "var __cd=ipc.network().getDevice("
        + name
        + ");var __cp=null;if(__cd){var __n=__cd.getPortCount();"
        "if(typeof __n==='number'&&__n>=0&&__n<=32){"
        "for(var __i=0;__i<__n;__i++){var __v=__cd.getPortAt(__i);"
        "if(__v&&String(__v.getName())===" + interface + "){__cp=__v;break;}}}}"
        "for(var __j=0;__j<__others.length;__j++){"
        "var __od=ipc.network().getDevice(__others[__j][0]),__op=null;"
        "if(!__od){__inactiveClear=false;break;}"
        "var __count=__od.getPortCount();"
        "if(typeof __count!=='number'||__count<0||__count>32){"
        "__inactiveClear=false;break;}"
        "for(var __k=0;__k<__count;__k++){var __p=__od.getPortAt(__k);"
        "if(__p&&String(__p.getName())===__others[__j][1]){"
        "__op=__p;break;}}"
        "if(!__op||__op.isDhcpClientOn()!==false){"
        "__inactiveClear=false;break;}"
        "var __otherIp=String(__op.getIpAddress());"
        "var __otherMask=String(__op.getSubnetMask());"
        "if((__otherIp!==''&&__otherIp!=='0.0.0.0')||"
        "(__otherMask!==''&&__otherMask!=='0.0.0.0')){"
        "__inactiveClear=false;break;}}"
        "if(__inactiveClear&&__sp&&__q&&__cp&&__sp.isEnable()===false&&"
        "__sp.getPoolCount()===1&&"
        "String(__q.getDhcpPoolName())==='serverPool'&&"
        "__sp.getExcludedAddressCount()===0&&"
        "__cp.isDhcpClientOn()===false){"
        "var __ip=String(__cp.getIpAddress());"
        "var __mask=String(__cp.getSubnetMask());"
        "if((__ip===''||__ip==='0.0.0.0')&&"
        "(__mask===''||__mask==='0.0.0.0')){"
        "__nativeAttempted=true;"
        + call
        + "}}}catch(__e){__nativeError=String(__e&&__e.message?"
        "__e.message:__e).substring(0,200);}"
    )


def native_mode_script(action: SetEndpointDhcp) -> str:
    """Bracket the guarded call between two reads and report all three."""
    if not native_binding_is_supported(action):
        return _INERT_CALL
    name = json.dumps(action.device_name)
    interface = json.dumps(action.interface)
    return (
        f"var __cn={name},__ci={interface},__pre=null,__post=null,"
        "__readError='';"
        "function __client(){var d=ipc.network().getDevice(__cn);"
        "if(!d){throw new Error('client_absent');}"
        "var n=d.getPortCount();if(typeof n!=='number'||n<0||n>32){"
        "throw new Error('client_port_count');}"
        "var p=null;for(var i=0;i<n;i++){var q=d.getPortAt(i);"
        "if(q&&String(q.getName())===__ci){p=q;break;}}"
        "if(!p){throw new Error('client_port_absent');}"
        "var mode=p.isDhcpClientOn();if(typeof mode!=='boolean'){"
        "throw new Error('client_mode_invalid');}"
        "return {mode:mode,ip:String(p.getIpAddress()),"
        "mask:String(p.getSubnetMask())};}"
        "try{__pre=__client();}catch(__e){__readError='pre_read';}"
        + endpoint_call_script(action)
        + "try{__post=__client();}catch(__e){__readError='post_read';}"
        "reportResult(JSON.stringify({device:__cn,interface:__ci,"
        "pre:__pre,post:__post,attempted:__nativeAttempted,"
        "call_error:__nativeError,read_error:__readError}));"
    )
