"use strict";
// Whole session of the compiled radio-zone module, with synthetic IOS and radios.
const assert = require("node:assert/strict"), {fixture} = require("./closed_fixture.js");
const HEAD = "IP address       Client-ID/              Lease expiration        Type\n" +
    "                 Hardware address\n";
const lease = i => "172.18.30.1" + i + "     0200.0000.000" + i + "           --                     Automatic\n";
const uuid = (k, i) => "{abcd1234-1234-1234-" + k + "-00000000000" + i + "}";
const EPOCH = 1798000000000;
function run(mode) {
    const f = fixture(undefined, EPOCH), add = f.ws.addDevice, commands = [], tables = [], sent = [], moves = [], joined = [];
    const read = k => JSON.parse(f.files.get(f.path(k + ".json")) || "null");
    const io = f.a.files, exists = io.fileExists, contents = io.getFileContents, size = io.getFileSize;
    const watch = p => /\/watch-\d+\.txt$/.test(p), up = () => true;
    io.fileExists = p => watch(p) || exists(p);
    io.getFileContents = p => watch(p) ? f.a.session : contents(p);
    io.getFileSize = p => watch(p) ? f.a.session.length : size(p);
    let tick = 0;
    f.ipc.simulation = () => ({isSimulationMode:() => false, getCurrentSimTime:() => tick += 2000});
    const radios = [];
    function ios(d, spec) {
        const s = {host:"Factory", mode:"logout", suffix:"", vlans:[[1, "default"]], port:"", ports:{}};
        const line = () => ({getOwnerDevice:() => d, getCommandInput:() => "", getMode:() => s.mode,
            getPrompt:() => s.suffix ? s.host + s.suffix : ""});
        const find = d.getPort, state = n => s.ports[n] || (s.ports[n] = {ip:"0.0.0.0", mask:"0.0.0.0", op:1, vlan:1});
        d.getPort = name => {
            if (spec.model === "2811" && /\.\d+$/.test(name) && !s.ports[name]) return null;
            const p = find(name) || (s.ports[name] && s.ports[name].object);
            if (!p || p.ready) return p;
            return Object.assign(p, {ready:true, isPortUp:() => mode !== "down" || name !== "GigabitEthernet1/0/4",
                isProtocolUp:up, getLightStatus:() => mode === "amber" && name === "GigabitEthernet1/0/5" ? 1 : 2,
                getAdminOpMode:() => state(name).op, getMacAddress:() => "0200.0000.0009", getAccessVlan:() => mode === "drift" ? 1 : state(name).vlan,
                getIpAddress:() => state(name).ip, getSubnetMask:() => state(name).mask});
        };
        Object.assign(d, {getHostName:() => s.host, getEnablePassword:() => "", getEnableSecret:() => "",
            getConsoleLine:line, getIpcTerminalLine:line,
            getProcess:n => n === "VlanManager" ? {getOwnerDevice:() => d, getVlanCount:() => s.vlans.length,
                getVlanAt:i => ({getVlanNumber:() => s.vlans[i][0], getName:() => s.vlans[i][1], getMacTable:() => {
                    tables.push([spec.name, s.vlans[i][0]]);
                    return {entries:[[9, 1], ...joined.map(k => [k, 4])].map(([k, p]) => ({macAddress:"0200.0000.000" + k,
                        port:"GigabitEthernet1/0/" + p, isDynamic:true}))};
                }})} : null,
            enterCommand(c, start) {
                commands.push([spec.name, c, start]);
                if (start === "global") [s.mode, s.suffix] = ["global", "(config)#"];
                if (c === "show ip dhcp binding") {
                    [s.mode, s.suffix] = ["enable", "#"];
                    return {first:0, second:HEAD + joined.map(lease).join("")};
                }
                if (mode === "reject" && c.startsWith("switchport trunk")) return {first:2, second:""};
                if (c === "end") [s.mode, s.suffix] = ["enable", "#"];
                else if (c === "exit") [s.mode, s.suffix] = ["global", "(config)#"];
                else if (c.startsWith("hostname ")) s.host = c.slice(9);
                else if (c.startsWith("vlan ")) { s.vlans.push([+c.slice(5), ""]); [s.mode, s.suffix] = ["vlan", "(config-vlan)#"]; }
                else if (c.startsWith("name ")) s.vlans.at(-1)[1] = c.slice(5);
                else if (c.startsWith("interface ")) {
                    s.port = c.slice(10);
                    const sub = s.port.includes("."), label = s.port, id = uuid("5678", d.getPortCount() % 10);
                    if (sub) state(label).object = {getName:() => label, getOwnerDevice:() => d, getObjectUuid:() => id, getLink:() => null};
                    [s.mode, s.suffix] = ["int" + label[0], sub ? "(config-subif)#" : "(config-if)#"];
                } else if (c === "switchport mode access") state(s.port).op = 3;
                else if (c === "switchport mode trunk") state(s.port).op = 2;
                else if (c.startsWith("switchport access vlan ")) state(s.port).vlan = +c.slice(23);
                else if (c.startsWith("ip address ")) [, , state(s.port).ip, state(s.port).mask] = c.split(" ");
                else if (c.startsWith("ip dhcp pool ")) [s.mode, s.suffix] = ["dhcp", "(dhcp-config)#"];
                return {first:0, second:""};
            }});
    }
    f.ws.addDevice = (...args) => {
        const i = f.host.devices.length, name = add(...args), d = f.host.devices[i], spec = f.plan.devices[i];
        if (i >= 5) { ios(d, spec); return name; }
        const station = i > 0, port = d.getPort(station ? "Wireless0" : "Port 1");
        let ssid = station ? "StockStation" : "StockAccess";
        const link = {getPort:() => port, getObjectUuid:() => uuid("1234", i),
            getReceiverCount:() => joined.length, getReceiverAt:j => radios[joined[j]]};
        f.host.links.push(link);
        radios.push(link);
        Object.assign(port, {link, getType:() => station ? 13 : 9, isWirelessPort:up, isPowerOn:up,
            isPortUp:up, isProtocolUp:up, isDhcpClientOn:up, getMacAddress:() => "0200.0000.000" + i});
        if (station) Object.assign(port, {getSubnetMask:() => "255.255.255.0",
            getIpAddress:() => joined.includes(i) ? "172.18.30.1" + i : "0.0.0.0"});
        else Object.assign(d.getPort("Port 0"), {isPortUp:up, isProtocolUp:up});
        const profile = {ssid:"StockStation", networkType:7, strength:0, macAddress:"0000.0000.0000",
            isDhcpEnabled:true, get key() { throw Error("secret"); }, get authenType() { throw Error("security"); }};
        const process = {getPort:() => port, getOwnerDevice:() => d, getAuthenType:() => 0, getEncryptType:() => 0,
            getSsid:() => ssid, getNetworkType:() => station ? 7 : 3, getCurrentNetworkCount:() => 0, getRadioBand:() => 0,
            getStandardChannel:() => 0, isSsidBrdCastEnabled:up, isMacFilterEnabled:() => false, isAccessAllowed:() => false,
            getMacAddressCount:() => 0, getProfileCount:() => 1, getCurrentProfile:() => profile,
            getCurrentApMac:() => joined.includes(i) ? "0200.0000.0000" : undefined,
            setSsid:s => { sent.push([i, s]); ssid = s; }};
        Object.assign(d, {getGlobalXPhysicalWS:() => i ? 1224 : 1260, getGlobalYPhysicalWS:() => 1230,
            moveByInPhysicalWS:(x, y) => { assert.deepEqual([i, x, y, sent.length], [moves.length + 1, 0, 0, 1]);
                moves.push(i); if (mode === "complete") joined.push(i); return false; },
            getProcess:n => n === (station ? "WirelessClient" : "WirelessServer") ? process : null});
        return name;
    };
    const write = io.writePlainTextToFile;
    io.writePlainTextToFile = (path, data) => {
        if (path.endsWith("/before-save.json")) f.files.set(f.path("save-watch.txt"), f.a.session + ":" + f.a.run.savePending);
        return write(path, data);
    };
    f.files.set(f.path("permit.json"), JSON.stringify({issued:EPOCH, trial:f.trial, session:f.a.session,
        build:f.build, role:mode === "reopen" ? "reopen" : "deploy"}));
    for (let i = 0; i < 6000 && !f.a.finished; i++) {
        // An unknown device during the wait ends the session.
        if (mode === "foreign" && f.a.run && f.a.run.step === "network" && f.a.run.zone && f.host.devices.length === 8) add(8, "PC-PT", 1, 1);
        f.step();
    }
    assert.equal(f.a.finished, true);
    assert.equal(f.opens(), 0);
    const failure = read("failure"), shows = commands.filter(([, c]) => /^(show|write|copy)/.test(c));
    const end = read("zone-end"), network = read("zone-network");
    if (mode === "reopen" || mode === "reject" || mode === "foreign") {
        assert.equal(failure.code, {reopen:"PERMIT_INVALID", reject:"IOS_INCOMPLETE", foreign:"CUSTODY_INVENTORY_CHANGED"}[mode]);
        assert.deepEqual([sent, shows, moves, f.saves, network, end], [[], [], [], [], null, null]);
        assert.equal(!!read("ios-state"), mode === "reject");
        return;
    }
    assert.equal(failure, null, JSON.stringify(failure));
    assert.deepEqual([f.saves.length, read("result").role], [1, "deploy"]);
    // Each planned command reaches its own device once, in plan order.
    const planned = JSON.parse(JSON.stringify(f.plan.actions)).flatMap(a => [...a.commands, "end"].map((c, i) => [a.name, c, i ? "" : "global"]));
    assert.deepEqual(commands.slice(0, planned.length), planned);
    assert.deepEqual(commands.slice(planned.length), shows);
    assert.equal(f.host.links.filter(l => l.getConnectionType).length, 3);
    assert.deepEqual(f.host.toggles, [false, true, false, true, false, true]);
    for (const [path, text] of f.files) if (path.startsWith(f.a.dir) && /\/(zone|radio)-/.test(path))
        assert(!/Automatic|Lease exp|172\.18|0200\.0000|Stock(Station|Access)|"auth"/.test(text), path);
    if (mode === "down" || mode === "amber" || mode === "drift") {
        const reason = mode === "drift" ? "SETTINGS_DIFFERENT" : "PATH_NOT_READY";
        assert.deepEqual([network.code, end.reason, end.written, read("radio-baseline")], [reason, reason, false, null]);
        assert.deepEqual([sent, shows, moves], [[], [], []]);
        return;
    }
    assert.deepEqual([network.code, network.stp.basis, network.settings.code], ["READY", "TIME_AND_LIGHT", "MATCH"]);
    assert(network.stp.waited >= 60000);
    assert.deepEqual([sent, moves, shows], [[[0, "StockStation"]], mode === "complete" ? [1, 2, 3, 4] : [1], [["Router0", "show ip dhcp binding", "enable"]]]);
    assert.deepEqual([end.code, end.services, end.requests, end.held],
        mode === "complete" ? ["ALL_FOUR", 4, 4, null] : ["HELD", 0, 1, "RESPONSE_TIMEOUT"]);
    // Every request waits for the confirmed response of the station before it.
    for (const i of moves) {
        const v = read("zone-response-" + i), at = read("zone-request-returned-" + i).appliedAt;
        assert.deepEqual([v.ready, v.prefix, v.appliedAt], mode === "complete" ? [true, i, at] : [false, 0, at]);
        if (mode === "complete") assert(v.firstSample.end <= v.firstReady && read("radio-response-" + i).start >= v.firstReady + 500);
        else assert(v.sim - at >= 90000);
        if (i < moves.length) assert(read("zone-request-intent-" + (i + 1)).sim >= v.sim);
    }
    // Three passive tables of one switch and VLAN, inside the records of the cuts.
    assert.deepEqual(tables, Array(3).fill(["MLS3", 30]));
    for (const cut of ["early", "middle", "late"]) {
        const {code, control, rows} = read("zone-" + cut).learned;
        assert.deepEqual([code, control.port, control.agrees], ["READ", "TRUNK", true]);
        assert.deepEqual(rows.map(v => [v.port, v.agrees]), Array(4).fill(mode === "complete" ? ["AP_PORT", true] : ["NONE", null]));
    }
}
for (const mode of ["complete", "none", "down", "amber", "drift", "reject", "foreign", "reopen"]) run(mode);
console.log("Closed zone session passed");
