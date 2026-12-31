// Synthetic IPC for the sealed deployment. No script bytes from standard input.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
let now = 1000;
const context = vm.createContext({Date: {now: () => now}}, {codeGeneration: {strings: false, wasm: false}});
vm.runInContext(fs.readFileSync("EXTENSION/deployment/running.js", "utf8"), context);
vm.runInContext(fs.readFileSync("EXTENSION/deployment/configuration.js", "utf8"), context);
const make = context.cmClosedConfiguration;
const devices = [
    ["R1", "2811", 0], ["S1", "3560-24PS", 16], ["P1", "Printer-PT", 8],
    ["T1", "7960", 12], ["L1", "Laptop-PT", 17], ["A1", "AccessPoint-PT", 7]
].map(([name, model, type]) => ({name, model, type}));

function mock(plan) {
    const events = [], all = new Map(), created = new Map();
    for (const [i, model] of plan.devices.entries()) {
        const d = {
            host: "Stock", mode: "logout", suffix: "", boot: false, input: "",
            mac: "0200.0000." + (i + 1).toString(16).padStart(4, "0"),
            ip: "0.0.0.0", mask: "0.0.0.0", gateway: "0.0.0.0", dhcp: false,
            getObjectUuid: () => "{00000001-0000-0000-0000-"+String(i).padStart(12,"0")+"}",
            getName: () => model.name, getModel: () => model.model, getType: () => model.type,
            getHostName: () => d.host, getPower: () => true, isBooting: () => d.boot,
            getEnableSecret: () => "", getEnablePassword: () => "",
            getConsoleLine: () => ({getOwnerDevice: () => d, getCommandInput: () => ""}),
            getIpcTerminalLine: () => ({
                getOwnerDevice: () => d, getCommandInput: () => d.input,
                getMode: () => d.mode, getPrompt: () => d.suffix ? d.host + d.suffix : ""
            }),
            cable: "0200.0001." + (i + 1).toString(16).padStart(4, "0"), pc: "0200.0002.0001",
            names: model.model === "7960" ? ["Vlan1", "Switch", "PC"] : ["Bluetooth", "FastEthernet0"],
            getPortCount: () => d.names.length,
            getPortAt: index => d.getPort(d.names[index]),
            setDhcpFlag(x) { events.push("device-dhcp:" + model.name); d.dhcp=x; },
            getPort(name) {
                const p = {getOwnerDevice: () => d, getName: () => name, getMacAddress: () => {
                    const mac = name === "Switch" ? d.cable : name === "PC" ? d.pc : d.mac;
                    if (mac instanceof Error) throw mac;
                    return mac;
                }};
                p.getObjectUuid = () => "{12345678-0000-1111-2222-" +
                    String(2*i+(name==="FastEthernet0"?1:0)).padStart(12,"0") + "}";
                if (d.getModel() === "AccessPoint-PT") return p;
                return Object.assign(p, {
                    getAdminOpMode: () => 3, getAccessVlan: () => 10,
                    setDhcpClientFlag(x) { events.push("dhcp"); d.dhcp = x; },
                    setIpSubnetMask(ip, mask) { events.push("ip"); d.ip = ip; d.mask = mask; },
                    setDefaultGateway(gw) { events.push("gw"); d.gateway = gw; },
                    setDnsServerIp(dns) { events.push("dns"); d.dns = dns; },
                    isDhcpClientOn: () => d.dhcp,
                    getIpAddress: () => d.ip, getSubnetMask: () => d.mask
                });
            },
            getProcess: () => ({getOwnerDevice: () => d, getDefaultGateway: () => d.gateway,
                getServerIp: () => d.dns}),
            enterCommand(c, start) {
                events.push(c);
                assert.equal(start, /^show /.test(c) ? "enable" :
                    ["logout", "enable"].includes(d.mode) ? "global" : "");
                if (d.fail) return d.fail(c);
                if (c === "end" || /^show /.test(c)) [d.mode, d.suffix] = ["enable", "#"];
                else if (c === "exit" || start === "global") [d.mode, d.suffix] = ["global", "(config)#"];
                if (c.startsWith("hostname ")) d.host = c.split(" ")[1];
                if (c.startsWith("interface ")) {
                    d.mode = "int" + c.charAt(10);
                    d.suffix = c.includes(".") ? "(config-subif)#" : "(config-if)#";
                }
                for (const [cmd, suffix] of [
                    ["ip dhcp pool ", "dhcp-config"], ["vlan ", "config-vlan"],
                    ["dial-peer voice ", "config-dial-peer"],
                    ["router rip", "config-router"], ["telephony-service", "config-telephony"],
                    ["ephone-dn ", "config-ephone-dn"], ["ephone ", "config-ephone"]
                ]) {
                    if (c.startsWith(cmd)) [d.mode, d.suffix] = [suffix, "(" + suffix + ")#"];
                }
                return {first: 0, second: d.output || ""};
            }
        };
        created.set(model.name, d.getObjectUuid());
        all.set(model.name, d);
    }
    const ipc = {network: () => ({getDevice: name => all.get(name)})};
    const owns = (name, d) => created.has(name) && created.get(name) === d.getObjectUuid();
    return {events, all, ipc, api: make(ipc, plan, owns)};
}

const hostname = {name:"R1", kind:"configure_hostname", phase:"configuration",
    id:"host", commands:["hostname Core"]};
const access = {name:"S1", kind:"configure_access_port", phase:"configuration", id:"access",
    commands:["interface FastEthernet0/1", "switchport mode access", "switchport access vlan 10", "exit"]};
const binding = {name:"R1", kind:"bind_phone_to_extension", phase:"voice",
    id:"phone", phone:"T1", phone_port:"Switch", mac_port:"Vlan1", directory_index:1, extension:"3001",
    commands:["ephone 1", "mac-address {{PHONE_MAC}}", "type 7960", "button 1:1", "exit"]};
const fixed = {name:"P1", kind:"set_endpoint_static", phase:"configuration", id:"printer",
    port:"FastEthernet0", address:"10.0.0.14", mask:"255.255.255.0",
    gateway:"10.0.0.1", dns:"10.0.0.5", commands:[]};
const dhcp = {...fixed, id:"client", kind:"set_endpoint_dhcp", name:"L1", network:"10.0.0.0", prefix:24, dns:""};
const ap = {...fixed, name:"A1", id:"ap", port:"Port 0"};
const single = a => ({profile:"full", devices, actions:[a], links:[]});
const finish = (env, a) => {
    for (let n=0; n<40; n++) {
        const before = env.events.length;
        const r = env.api.apply(a);
        assert.equal(r.verified, false);
        assert.ok(env.events.length - before <= 1);
        if (r.done) return r;
        assert.equal(r.code,"NEXT");
    }
    assert.fail("action did not finish");
};
{
    const env = mock(single(hostname));
    const d = env.all.get("R1");
    d.boot = true;
    assert.equal(env.api.apply(hostname).code, "WAIT_BOOT");
    assert.equal(env.events.length, 0);
    d.boot = false;
    assert.equal(finish(env, hostname).accepted,2);
    assert.deepEqual(env.events, ["hostname Core","end"]);
    assert.equal(env.api.observe(hostname).verified, true);
    assert.throws(()=>env.api.apply(hostname), /CONFIG_ORDER/);
}
// A line wrap in one known advisory is not permission to ignore an IOS error.
for (const gap of [" ", "\r\n", "\n  ", "\t", "\r\n% unexpected\n"]) {
    const edge = {name:"S1", kind:"configure_stp_edge_port", phase:"control", id:"edge",
        commands:["interface FastEthernet0/1", "spanning-tree portfast",
            "spanning-tree bpduguard enable", "exit"]};
    const env = mock(single(edge)), d = env.all.get("S1");
    assert.equal(env.api.apply(edge).done, false);
    d.output = "%Warning: portfast should only be enabled on ports connected to a single" +
        gap + "host.\n%Portfast has been configured on FastEthernet0/1 but will only\n" +
        "have effect when the interface is in a non-trunking mode.";
    if (gap.includes("%")) {
        assert.throws(() => env.api.apply(edge), /IOS_REJECTED/);
        assert.throws(() => env.api.apply(edge), /CONFIG_BLOCKED/);
    } else {
        assert.equal(env.api.apply(edge).done, false);
        assert.throws(() => env.api.apply(edge), /IOS_REJECTED/); // not an edge advisory on bpduguard
    }
    assert.equal(env.events.filter(x=>x === "spanning-tree portfast").length, 1);
}
for (const attack of [
    () => ({first:1,second:""}), () => [0,"--More--"], () => [0,"Username:"],
    () => [0,"[confirm]"], () => [0,"% Invalid input"], () => [0,""],
    () => { throw new Error("private terminal text"); }
]) {
    const env = mock(single(hostname));
    env.all.get("R1").fail=attack;
    assert.throws(()=>env.api.apply(hostname), /^(Error: )(IOS_|CONFIG_UNCERTAIN)/);
    assert.throws(()=>env.api.apply(hostname), /CONFIG_BLOCKED/);
    assert.equal(env.events.length,1);
}
for (const change of [d=>d.mode="intG",d=>d.input="pending",d=>d.host="Wrong",
    d=>d.boot=true,d=>d.getEnableSecret=()=>"busy"]) {
    const env = mock(single(access));
    env.api.apply(access);
    change(env.all.get("S1"));
    assert.throws(()=>env.api.apply(access));
    assert.equal(env.events.length,1);
}
{
    const env = mock(single(binding));
    assert.equal(env.api.phones(),1);
    assert.equal(finish(env,binding).accepted,6);
    assert.equal(env.events[1],"mac-address 0200.0000.0004");
    assert.equal(env.api.observe(binding).verified,false);
    const other = mock(single(binding));
    other.api.phones();
    other.api.apply(binding);
    other.all.get("T1").mac="0200.0000.0008";
    assert.throws(()=>other.api.apply(binding), /PHONE_CHANGED/);
    assert.equal(other.events.length,1);
}
{
    const env = mock(single(fixed));
    assert.equal(finish(env,fixed).accepted,4);
    assert.equal(env.api.observe(fixed).verified,true);
    env.all.get("P1").gateway="10.0.0.254";
    assert.equal(env.api.observe(fixed).code,"DRIFT");
    const lost = mock(single(fixed));
    lost.api.apply(fixed);
    lost.all.get("P1").getPort=()=>null;
    assert.throws(()=>lost.api.apply(fixed), /CONFIG_PORT/);
    assert.throws(()=>lost.api.apply(fixed), /CONFIG_BLOCKED/);
    const client=mock(single(dhcp));
    const enableClient = client.all.get("L1").setDhcpFlag;
    client.all.get("L1").setDhcpFlag = flag => { enableClient(flag); return null; };
    assert.equal(finish(client,dhcp).accepted,1);
    assert.deepEqual(client.events,["device-dhcp:L1"]);
    assert.equal(client.api.observe(dhcp).verified,false);
    const laptop=client.all.get("L1");
    Object.assign(laptop,{ip:"10.0.0.14",mask:dhcp.mask,gateway:dhcp.gateway});
    assert.equal(client.api.observe(dhcp).verified,true);
    for (const ip of ["10.0.0.0","10.0.0.255","10.0.0.1","169.254.1.2"]) {
        laptop.ip=ip;
        assert.equal(client.api.observe(dhcp).verified,false);
    }
    const bridge=mock(single(ap));
    assert.equal(finish(bridge,ap).code,"AP_NO_ADDRESS_CHANNEL");
    assert.equal(bridge.events.length,0);
    assert.equal(bridge.api.observe(ap).verified,false);
}
{
    const env=mock(single(access));
    env.all.get("S1").output="interface FastEthernet0/1\n switchport mode access\n!\n" +
        "interface FastEthernet0/2\n switchport access vlan 10\n!\nend\n";
    const row=env.api.running("S1").actions[0];
    assert.equal(row.code,"PARTIAL");
    assert.equal(row.matched,2);
    assert.equal(row.verified,false);
    assert.throws(()=>env.api.running("S1"), /IOS_READ_ORDER/);
    const truncated=mock(single(access));
    truncated.all.get("S1").output="interface FastEthernet0/1\n";
    assert.throws(()=>truncated.api.running("S1"), /IOS_TRUNCATED/);
}
{
    const target = {...access, commands:[...access.commands]};
    const changed = mock(single(target));
    target.name = "R1";
    assert.throws(()=>changed.api.running("S1"),/CONFIG_CHANGED/);
    assert.equal(changed.events.length,0);
    const dup = mock({devices, actions:[binding,{...binding,id:"second"}], links:[]});
    assert.throws(()=>dup.api.running("R1"),/PHONE_DUPLICATE/);
    assert.equal(dup.events.length,0);
}
for (const [line,role] of [["DCE V.35, clock rate 2000000","DCE"],
    ["DTE V.35 TX and RX clocks detected","DTE"],["DCE V.35",""],["DTE V.35, clock rate 5",""]]) {
    const env=mock({devices, actions:[],links:[{a:"R1",pa:"Serial1/0",type:8106}]});
    env.all.get("R1").output="Interface Serial1/0\nHardware is PowerQUICC MPC860\n"+line+"\n";
    if (role) {
        const result=env.api.serial("R1","Serial1/0");
        assert.equal(result.role,role);
        assert.equal(result.clock, role==="DCE"?2000000:null);
    } else assert.throws(()=>env.api.serial("R1","Serial1/0"));
}
{
    assert.throws(()=>mock(single({...hostname,commands:["hostname X\nend"]})), /IOS_PLAN/);
    const a={...hostname,commands:[...hostname.commands]};
    const env=mock(single(a));
    a.commands[0]="hostname B";
    assert.throws(()=>env.api.apply(a),/CONFIG_CHANGED/);
    assert.equal(env.events.length,0);
    const b=mock(single(hostname));
    assert.throws(()=>b.api.apply({...hostname}),/CONFIG_ORDER/);
    assert.equal(b.events.length,0);
}
for (const [action,alias] of [[fixed,10],[dhcp,18]]) {
    const env = mock(single(action));
    env.all.get(action.name).getType = () => alias;
    assert.equal(finish(env,action).code,"ACCEPTED");
    for (const field of ["getType","getName","getModel"]) {
        const wrong = mock(single(action));
        wrong.all.get(action.name).getType = () => alias;
        wrong.all.get(action.name)[field] = () => field === "getType" ? 28 : "foreign";
        assert.throws(() => wrong.api.apply(action), /CONFIG_DEVICE/);
        assert.equal(wrong.events.length,0);
    }
}
{
    const cold = mock(single(hostname));
    cold.all.get("R1").boot = true;
    for (let i=0; i<1200; i++) assert.equal(cold.api.apply(hostname).code, "WAIT_BOOT");
    assert.throws(() => cold.api.apply(hostname), /IOS_BOOT_TIMEOUT/);
    assert.equal(cold.events.length,0);
    const reset=mock(single(hostname));
    reset.all.get("R1").boot=true;
    reset.api.apply(hostname);
    reset.all.get("R1").boot=false;
    now--;
    assert.throws(()=>reset.api.apply(hostname), /IOS_BOOT_TIMEOUT/);
    assert.equal(reset.events.length,0);
    const partial = mock(single(binding));
    partial.all.get("T1").mac="0000.0000.0000";
    assert.throws(() => partial.api.apply(binding), /PHONE_MAC/);
    assert.equal(partial.events.length,0);
    const busy = mock(single(hostname));
    busy.all.get("R1").getIpcTerminalLine = () => ({
        getMode: () => "enable", getPrompt: () => "Stock#", getCommandInput: () => "",
        getOwnerDevice: () => busy.all.get("R1"),
        getOutput: () => "--More--\\n%LINK-3-UPDOWN: message"
    });
    assert.throws(()=>busy.api.apply(hostname), /IOS_BUSY/);
    assert.equal(busy.events.length,0);
}
// Keep name, type, model and phone MAC unchanged throughout replacement.
for (const [a, name] of [[hostname,"R1"],[fixed,"P1"],[dhcp,"L1"],[binding,"T1"]]) {
    const env = mock(single(a)), d = env.all.get(name);
    env.all.set(name, {...d, getObjectUuid: () => "replacement"});
    assert.throws(() => env.api.apply(a), /CONFIG_OWNER_CHANGED/);
    assert.throws(() => env.api.apply(a), /CONFIG_BLOCKED/);
    assert.equal(env.events.length, 0);
}
for (const [a,name,getter] of [[fixed,"P1","getPort"], [dhcp,"L1","getPort"], [binding,"T1","getPort"],
    [hostname,"R1","getConsoleLine"],[hostname,"R1","getIpcTerminalLine"]]) {
    const env = mock(single(a)), d = env.all.get(name), original = d[getter];
    d[getter] = (...args) => ({...original.apply(d,args),
        getOwnerDevice: () => ({...d, getObjectUuid: () => "replacement"})});
    assert.throws(() => env.api.apply(a), /CONFIG_OWNER_CHANGED/);
    assert.equal(env.events.length, 0);
}
{
    const env = mock(single(binding));
    env.api.phones();
    env.api.apply(binding);
    env.all.get("T1").getObjectUuid = () => "replacement";
    assert.throws(() => env.api.apply(binding), /CONFIG_OWNER_CHANGED/);
    assert.equal(env.events.length, 1);
}
{
    const env = mock(single(dhcp)), d = env.all.get("L1"), set = d.setDhcpFlag;
    d.setDhcpFlag = flag => {
        set(flag);
        d.getObjectUuid = () => "changed-after-dispatch";
    };
    assert.throws(() => env.api.apply(dhcp), /CONFIG_OWNER_CHANGED/);
    assert.throws(() => env.api.apply(dhcp), /CONFIG_BLOCKED/);
    assert.deepEqual(env.events, ["device-dhcp:L1"]);
}
for (const profile of ["hardware", "routing-core", undefined]) {
    assert.throws(()=>mock({...single(dhcp),profile}), /ENDPOINT_TARGET/);
}
assert.throws(()=>mock(single({...dhcp,name:"P1"})), /ENDPOINT_TARGET/);
assert.throws(()=>mock(single({...dhcp,port:"Bluetooth"})), /ENDPOINT_TARGET/);
assert.throws(()=>mock({...single(dhcp),actions:[dhcp,{...dhcp,id:"duplicate"}]}), /ENDPOINT_TARGET/);
for (const fault of ["no-setter","no-getter","already-on","ambiguous","extra","renamed",
        "no-address","rejected","thrown","unchanged","replaced","wrong-owner"]) {
    const env=mock(single(dhcp)), d=env.all.get("L1");
    const get=d.getPort, set=d.setDhcpFlag;
    if (fault==="no-setter") delete d.setDhcpFlag;
    if (fault==="already-on") d.dhcp=true;
    if (fault==="ambiguous") d.getPortAt=()=>get("FastEthernet0");
    if (fault==="extra") d.getPortCount=()=>3;
    if (fault==="renamed") d.getPortAt=i=>get(i?"FastEthernet0":"Wireless0");
    d.getPort=name=>{
        const p=get(name);
        if (fault==="no-getter") delete p.isDhcpClientOn;
        if (fault==="no-address") delete p.getIpAddress;
        if (fault==="replaced" && d.dhcp) p.getObjectUuid=()=>"{12345678-aaaa-bbbb-cccc-000000000001}";
        if (fault==="wrong-owner" && d.dhcp) p.getOwnerDevice=()=>env.all.get("S1");
        return p;
    };
    const after=["rejected","thrown","unchanged","replaced","wrong-owner"].includes(fault);
    if (after) d.setDhcpFlag=flag=>{
        set(flag);
        if (fault==="rejected") return false;
        if (fault==="thrown") throw Error("private");
        if (fault==="unchanged") d.dhcp=false;
    };
    assert.throws(()=>env.api.apply(dhcp),fault==="already-on"?/DHCP_MODE_PRESET/:
        fault==="unchanged"?/DHCP_MODE_UNCONFIRMED/:/ENDPOINT_|CONFIG_/,fault);
    assert.throws(()=>env.api.apply(dhcp),/CONFIG_BLOCKED/);
    assert.deepEqual(env.events,after?["device-dhcp:L1"]:[],fault);
    assert.equal(env.api.status().accepted,0);
}
{
    const plan=single(dhcp), env=mock(plan);
    assert.throws(()=>make(env.ipc,plan).apply(dhcp),/CONFIG_READ_ONLY/);
    assert.deepEqual(env.events,[]);
}
{
    const plan = single(hostname), env = mock(plan);
    const reopened = make(env.ipc, plan);
    assert.equal(reopened.observe(hostname).code, "DRIFT");
    assert.throws(() => reopened.apply(hostname), /CONFIG_READ_ONLY/);
    assert.equal(env.events.length, 0);
}
// CME gets the first usable native MAC, which must be on Vlan1. The cable
// port keeps its own MAC. Neither can stand in for the other.
const twin = {...binding, id:"phone2", phone:"T2", directory_index:2, extension:"3002",
    commands:["ephone 2", "mac-address {{PHONE_MAC}}", "type 7960", "button 1:2", "exit"]};
const pair = {profile:"full", devices:[...devices, {name:"T2", model:"7960", type:12}],
    actions:[binding, twin], links:[]};
for (const change of [{mac_port:undefined}, {mac_port:null}, {mac_port:"Switch"}, {mac_port:"PC"},
    {mac_port:"Vlan20"}, {mac_port:["Vlan1"]}, {phone_port:"Vlan1"}]) {
    assert.throws(() => mock({...pair, actions:[{...binding, ...change}]}), /PHONE_PLAN/);
}
{
    const env = mock(pair);
    assert.throws(() => env.api.apply(binding), /PHONE_PREFLIGHT/);
    assert.equal(env.events.length, 0);
}
{
    const env = mock(pair), d = env.all.get("T1"), get = d.getPort, reads = {};
    d.getPortCount = () => assert.fail("Vlan1 is at index 0");
    d.getPort = name => {
        const p = get(name), mac = p.getMacAddress;
        p.getMacAddress = () => { reads[name] = (reads[name] || 0) + 1; return mac(); };
        return p;
    };
    assert.equal(env.api.phones(), 2);
    for (const a of pair.actions) finish(env, a);
    assert.deepEqual(env.events.filter(c => c.startsWith("mac-address")),
        ["mac-address 0200.0000.0004", "mac-address 0200.0000.0007"]);
    assert.ok(env.api.linked("T1") && env.api.linked("T2"));
    assert.deepEqual(reads, {Vlan1:14, Switch:3});
}
// An earlier port without a usable MAC is passed over, as V5 did.
for (const pc of ["0000.0000.0000", "00-00-00-00-00-00", "", null]) {
    const env = mock(pair);
    Object.assign(env.all.get("T2"), {names:["PC", "Vlan1", "Switch"], pc});
    assert.equal(env.api.phones(), 2);
    for (const a of pair.actions) finish(env, a);
    assert.ok(env.events.includes("mac-address 0200.0000.0007"));
}
for (const [change, code] of [
    [{mac:"0000.0000.0000"}, /PHONE_MAC_SOURCE/], [{mac:"0200.0001"}, /PHONE_MAC_SOURCE/],
    [{mac:null}, /PHONE_MAC_SOURCE/], [{mac:"0300.0000.0001"}, /PHONE_MAC$/],
    [{mac:"ffff.ffff.ffff"}, /PHONE_MAC$/], [{mac:"02-00:00.00.00.08"}, /PHONE_MAC$/],
    [{mac:{toString:() => "0200.0000.0008"}}, /PHONE_MAC$/], [{mac:Error("private")}, /CONFIG_UNCERTAIN/],
    [{cable:""}, /PHONE_MAC$/], [{cable:"0000.0000.0000"}, /PHONE_MAC$/],
    [{cable:"02-00-00-00-00-07"}, /PHONE_MAC_SOURCE/],
    [{names:["Switch", "Vlan1", "PC"]}, /PHONE_MAC_SOURCE/],
    [{names:["PC", "Vlan1", "Switch"]}, /PHONE_MAC_SOURCE/],
    [{names:["PC", "Vlan1", "Switch"], pc:"0200.0000.0007"}, /PHONE_MAC_SOURCE/],
    [{names:["Switch", "PC"]}, /PHONE_MAC_SOURCE/],
    [{names:["Vlan1"], mac:""}, /PHONE_MAC_SOURCE/],
    [{mac:"0200.0000.0004"}, /PHONE_DUPLICATE/], [{mac:"0200.0001.0004"}, /PHONE_DUPLICATE/],
    [{cable:"0200.0001.0004"}, /PHONE_DUPLICATE/], [{cable:"0200.0000.0004"}, /PHONE_DUPLICATE/]
]) {
    const env = mock(pair);
    Object.assign(env.all.get("T2"), change);
    assert.throws(() => env.api.phones(), code, JSON.stringify(change));
    assert.throws(() => env.api.apply(binding), /CONFIG_BLOCKED/);
    assert.equal(env.events.length, 0);
}
// An odd port count stops the search before a second port is read.
for (const count of [33, 0, 1.5, "3", null]) {
    const env = mock(pair), d = env.all.get("T2"), at = d.getPortAt, seen = [];
    Object.assign(d, {mac:"", getPortCount:() => count, getPortAt:i => { seen.push(i); return at(i); }});
    assert.throws(() => env.api.phones(), /PHONE_MAC_SOURCE/);
    assert.deepEqual(seen, [0]);
}
for (const field of ["mac", "cable"]) {
    const early = mock(pair);
    early.api.phones();
    early.all.get("T1")[field] = "0200.0000.00f1";
    assert.throws(() => early.api.apply(binding), /PHONE_CHANGED/);
    assert.equal(early.events.length, 0);
    const late = mock(pair);
    late.api.phones();
    for (const a of pair.actions) finish(late, a);
    late.all.get("T2")[field] = "0200.0000.00f1";
    assert.equal(late.api.linked("T1"), true);
    assert.throws(() => late.api.linked("T2"), /PHONE_CHANGED/);
}
if (process.argv.includes("--persistence")) {
    vm.runInContext(fs.readFileSync("EXTENSION/deployment/persistence.js","utf8"),context);
    const plan = JSON.parse(fs.readFileSync(0,"utf8"));
    require("./closed_persistence.js")(context,mock,finish,plan);
} else if (process.argv.includes("--compiled")) {
    const plan=JSON.parse(fs.readFileSync(0,"utf8"));
    const peers = plan.actions.filter(a => a.kind === "remote_dial_peer");
    if (peers.length) {
        assert.equal(peers.length, 6);
        const sample={profile:"full",devices:plan.devices,links:[],voice_signals:[]};
        for (const index of peers.keys()) {
            for (const change of [
                a => a.name = "Router9",
                a => a.id += "/foreign",
                a => a.commands[0] = "dial-peer voice 501 voip",
                a => a.commands[1] = "destination-pattern ....",
                a => a.commands[2] = "session target ipv4:192.0.2.11",
                a => a.commands[3] = "end"
            ]) {
                const actions = peers.map(a => ({...a, commands:[...a.commands]}));
                change(actions[index]);
                assert.throws(() => mock({...sample, actions}), /DIAL_PLAN|CONFIG_PLAN/);
            }
        }
        assert.throws(() => mock({...sample, actions:peers.slice(0,5)}), /DIAL_PLAN/);
        assert.throws(() => mock({...sample, actions:peers.slice().reverse()}), /DIAL_PLAN/);
        assert.throws(() => mock({...sample, actions:peers, profile:"routing-core"}), /DIAL_PLAN/);
        for (const mode of ["config", "global"]) {
            const conflict = mock({...sample,actions:peers});
            const target = conflict.all.get(peers[0].name);
            target.fail = () => { target.mode=mode; target.suffix="(config-dial-peer)#"; return [0,""]; };
            assert.throws(()=>conflict.api.apply(peers[0]), /IOS_MODE/);
            assert.deepEqual(conflict.events,[peers[0].commands[0]]);
        }
        // A wrong prompt after entering peer mode forbids the remaining commands.
        const incomplete=mock({...sample, actions:peers});
        const host=incomplete.all.get(peers[0].name);
        host.fail=()=>{host.mode="global"; host.suffix="(config)#"; return [0,""];};
        assert.throws(()=>incomplete.api.apply(peers[0]),/IOS_PROMPT/);
        assert.throws(()=>incomplete.api.apply(peers[0]),/CONFIG_BLOCKED/);
        assert.deepEqual(incomplete.events,[peers[0].commands[0]]);
    }
    const env=mock(plan);
    const bindings=plan.actions.filter(a=>a.kind==="bind_phone_to_extension");
    assert.equal(env.api.phones(),bindings.length);
    const actions=env.api.steps();
    assert.equal(actions.length,plan.actions.length+plan.voice_signals.length);
    const statuses={};
    for (const a of actions) {
        const r=finish(env,a);
        statuses[r.code]=(statuses[r.code]||0)+1;
        assert.equal(r.accepted,a.commands.length ? a.commands.length+1 :
            a.kind==="set_endpoint_dhcp" ? 1 :
            a.kind==="set_endpoint_static" && a.port !=="Port 0" ? (a.dns ? 4:3) : 0);
    }
    if (plan.voice_signals.length) {
        const idx=actions.findIndex(a=>a.kind==="voice_signal");
        assert.equal(actions[idx-1].phase,"voice");
        const after=actions.slice(idx+plan.voice_signals.length);
        assert.ok(after.length>2 && [0,1].every(i=>after[i].kind==="set_endpoint_dhcp"));
        assert.ok(after.slice(2).every(a=>a.phase==="control"));
    }
    const requests=env.events.filter(e=>e.startsWith("device-dhcp:")).map(e=>e.slice(12));
    const planned=plan.actions.filter(a=>a.kind==="set_endpoint_dhcp");
    const through=plan.links.filter(e=>/-PHONE-/.test(e.a) && e.pa==="PC").map(e=>e.b);
    assert.equal(through.length,plan.profile==="full"?2:0);
    const names=planned.map(a=>a.name);
    assert.deepEqual(requests,[...names.filter(n=>!through.includes(n)),...names.filter(n=>through.includes(n))]);
    assert.equal(new Set(requests).size,plan.profile==="full"?107:0);
    for (const [model,n] of [["PC-PT",104],["Laptop-PT",3]]) {
        assert.equal(requests.filter(name=>env.all.get(name).getModel()===model).length,
            plan.profile==="full"?n:0);
    }
    assert.equal(env.events.filter(e=>e==="dhcp").length,plan.profile==="full"?8:0);
    // The 69 emitted MACs are the Vlan1 ones, in plan order and all different.
    const emitted=env.events.filter(e=>e.startsWith("mac-address "));
    assert.deepEqual(emitted,bindings.map(a=>"mac-address "+env.all.get(a.phone).mac));
    assert.equal(new Set(emitted).size,plan.profile==="full"?69:0);
    assert.equal(env.events.length,env.api.status().accepted);
    console.log(JSON.stringify({steps:actions.length,calls:env.events.length,statuses}));
} else console.log("closed configuration checks passed");
