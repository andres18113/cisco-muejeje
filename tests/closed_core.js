// End-to-end routing-core fixture. IOS modes and output are synthetic.
"use strict";
const fs = require("node:fs"), assert = require("node:assert/strict");
const {fixture} = require("./closed_fixture.js");
const source = fs.readFileSync(process.argv[2], "ascii");
const make = () => fixture(source);
const SYSLOG = "\n%LINK-5-CHANGED: Interface X, changed state to up\n" +
    "%LINEPROTO-5-UPDOWN: Line protocol on Interface X, changed state to up\n";

function decorate(d, o, log) {
    const s = {host: "Router", mode: "logout", suffix: "", pager: false, port: null};
    const status = {};
    const line = () => ({getOwnerDevice: () => d, getCommandInput: () => "",
        getMode: () => s.mode, getPrompt: () => s.suffix ? s.host + s.suffix : ""});
    function dress(p) {
        const st = status[p.getName()] = {ip: "0.0.0.0", mask: "0.0.0.0"};
        return Object.assign(p, {getIpAddress: () => st.ip, getSubnetMask: () => st.mask,
            isPortUp: () => o.up !== false, isProtocolUp: () => o.up !== false, getClockRate: () => 2000000});
    }
    const plain = d.getPort;
    d.getPort = name => {
        const p = plain(name);
        return p && !status[name] ? dress(p) : p;
    };
    Object.assign(d, {getHostName: () => s.host, getEnablePassword: () => "", getEnableSecret: () => "",
        getConsoleLine: line, getIpcTerminalLine: line, state: s,
        getStartupFile() { throw Error("unexpected vector access"); },
        enterCommand(c, start) {
            log.push([d.getName(), c, start]);
            if (o.reply) { const r = o.reply(c, log); if (r) return r; }
            if (start === "global") [s.mode, s.suffix] = ["global", "(config)#"];
            if (start === "enable") [s.mode, s.suffix] = ["enable", "#"];
            let out = "";
            if (c === "write memory") return {first:0,second:"Building configuration...\n[OK]"};
            if (c === "show startup-config") {
                const out = o.startup ? o.startup(s.host) : "hostname "+s.host+"\n!\nend";
                return {first:0,second:out};
            }
            if (c === "show ip route rip") {
                const [network, peer] = {Router4:[8,2], Router0:[4,1], Router3:[0,10]}[s.host];
                return {first:0, second:"R   10.0.0." + network + "/30 [120/1] via 10.0.0." +
                    peer + ", 00:00:08, Serial1/0"};
            }
            if (c === "show ip interface brief") {
                const rows = o.restored ? o.restored.map(r => r.port + " " + r.address + " YES manual up up") :
                    Object.entries(status).map(([port, st]) => port + " " + st.ip + " YES manual up up");
                return {first:0, second:rows.join("\n")};
            }
            if (c === "end") { [s.mode, s.suffix] = ["enable", "#"]; if (o.syslog) out = "\n%SYS-5-CONFIG_I: Configured from console by console\n"; }
            else if (c === "exit") [s.mode, s.suffix] = ["global", "(config)#"];
            else if (c.startsWith("hostname ")) s.host = c.slice(9);
            else if (c.startsWith("interface ")) {
                s.port = c.slice(10);
                const sub = s.port.includes(".");
                if (sub && !plain(s.port)) {
                    const id = "{00000000-2000-0000-0000-" + String(log.length).padStart(12, "0") + "}";
                    const p = {getName: () => c.slice(10), getOwnerDevice: () => d, getLink: () => null, getObjectUuid: () => id};
                    d.ports.push(p);
                    if (o.syslog) out = SYSLOG;
                }
                d.getPort(s.port);
                s.mode = sub ? o.sub || "intF" : s.port[0] === "S" ? o.serial || "intS" : "intF";
                s.suffix = sub ? "(config-subif)#" : "(config-if)#";
            } else if (c === "router rip") [s.mode, s.suffix] = [o.rip || "router", "(config-router)#"];
            else if (c.startsWith("ip address ")) [, , status[s.port].ip, status[s.port].mask] = c.split(" ");
            else if (c === "no shutdown" && o.syslog) out = SYSLOG;
            else if (c.startsWith("show controllers")) { s.pager = true; out = "Interface Serial1/0\nDCE V.35, clock rate 2000000\n --More-- "; }
            return {first: 0, second: out};
        }});
}
function drive(f, role, log) {
    // Keep the supervisor lease current for a run longer than one time slot.
    const io = f.a.files, exists = io.fileExists, read = io.getFileContents, size = io.getFileSize;
    const watch = p => /\/watch-\d+\.txt$/.test(p);
    io.fileExists = p => watch(p) || exists(p);
    io.getFileContents = p => watch(p) ? f.a.session : read(p);
    io.getFileSize = p => watch(p) ? f.a.session.length : size(p);
    f.files.set(f.path("permit.json"), JSON.stringify({issued: 12345000, trial: f.trial, session: f.a.session, build: f.build, role}));
    for (let i = 0; i < 3000 && !f.a.finished; i++) f.step();
    assert.equal(f.a.finished, true);
    const get = n => f.files.has(f.path(n)) ? JSON.parse(f.files.get(f.path(n))) : null;
    return {f, log, get, failure: get("failure.json"), result: get("result.json")};
}
function run(o) {
    const f = make(), log = [], add = f.ws.addDevice;
    f.ws.addDevice = (...args) => {
        const name = add(...args);
        decorate(f.host.devices[f.host.devices.length - 1], o || {}, log);
        return name;
    };
    if (o && o.recordConflict) {
        const io = f.a.files, exists = io.fileExists;
        io.fileExists = p => p === f.path(o.recordConflict) || exists(p);
    }
    if (o && o.diagnosticFailure) {
        const io = f.a.files, write = io.writePlainTextToFile;
        io.writePlainTextToFile = (path, text) => {
            if (path === f.path("failure.json") && o.diagnosticFailure === "formatter") {
                f.a.run.memory.evidence = () => { throw Error("private format error"); };
            }
            if (path === f.path("persistence-state.json") && o.diagnosticFailure === "storage") {
                throw Error("private storage error");
            }
            return write(path,text);
        };
    }
    return drive(f, "deploy", log);
}
for (const stage of ["apply", "persist"]) {
    const f=make(), log=[], add=f.ws.addDevice, step=f.step;
    f.ws.addDevice=(...args)=>{
        const name=add(...args);
        decorate(f.host.devices.at(-1),{},log);
        return name;
    };
    f.step=()=>{
        if (f.a.run && f.a.run.step===stage) {
            // Keep model, type, hostname, console and workspace unchanged.
            for (const d of f.host.devices) {
                d.getObjectUuid=()=>"{99999999-aaaa-bbbb-cccc-000000000000}";
            }
        }
        step();
    };
    const r=drive(f,"deploy",log);
    // The persist preflight also checks availability through the bound sequencer.
    assert.equal(r.failure.code,"CONFIG_OWNER_CHANGED");
    assert.equal(log.length,stage==="apply"?0:120);
    assert.equal(f.saves.length,0);
}
const variants = [
    ["expected names", {}], ["syslog in every reply", {syslog: true}],
    ["subinterface subintF", {sub: "subintF"}], ["subinterface subif", {sub: "subif"}],
    ["serial intSerial", {serial: "intSerial"}], ["rip config-router", {rip: "config-router"}],
    ["REFUSE subinterface intG", {sub: "intG"}], ["REFUSE serial intG", {serial: "intG"}],
    ["REFUSE subinterface enable", {sub: "enable"}], ["REFUSE rip intF", {rip: "intF"}]
];
for (const [name, o] of variants) {
    const r = run(o);
    if (name.startsWith("REFUSE")) {
        assert.equal(r.failure.code, "IOS_MODE", name);
        const s = r.get("ios-state.json");
        assert.equal(s.last.mode, o.sub || o.serial || o.rip);
        assert.equal(s.blocked, true);
        assert.ok(r.f.saves[0].endsWith("/partial.pkt"));
    } else {
        assert.equal(r.failure, null, name + " " + JSON.stringify(r.failure));
        assert.equal(r.get("persistence-state.json"), null);
        assert.equal(r.log.length, 132);
        assert.equal(r.log.filter(x => x[1] === "show ip interface brief").length, 3);
        assert.equal(r.log.filter(x => x[1] === "write memory").length, 3);
        assert.equal(r.result.count, 74);
        const routers = ["Router4", "Router0", "Router3"];
        assert.deepEqual(r.log.slice(-6), ["show ip route rip","show startup-config"].flatMap(
            c=>routers.map(n=>[n,c,"enable"])));
        routers.forEach((router, i) => {
            const record = r.get("rip-" + i + ".json");
            assert.equal(record.name, router);
            assert.equal(record.result.code, "RIP_ROUTE");
            assert.equal(record.result.paths.length, 1);
            assert.equal(record.result.forwardingVerified, false);
            assert.equal(record.result.verified, false);
        });
        assert.equal(r.get("startup-0.json").result.code, "STARTUP_LINES");
        assert.equal(r.get("interfaces-0.json").result.up, 5);
        assert.equal(r.result.verified, false);
        for (let i = 0; i < 6; i++) {
            const row = r.get("serial-" + i + ".json");
            assert.deepEqual(row.result, {code: "LINE_UP", verified: false, up: true, protocol: true, clock: 2000000});
        }
    }
}
for (const reply of [
    {first: 0, second: "--More-- private-value"},
    {first: 1, second: "private-value"},
    {first: 0, second: "% private-value"}
]) {
    const r = run({reply: c => c === "show ip interface brief" ? reply : null});
    assert.equal(r.failure, null);
    assert.equal(r.result.verified, false);
    assert.equal(r.result.count, 74);
    assert.equal(r.log.filter(x => x[1] === "write memory").length, 3);
    assert.equal(r.log.filter(x => x[1].startsWith("show ")).length, 1);
    assert.ok(r.f.a.panel.events.slice(0, 3).every(e => e.outcome === "UNOBSERVABLE"));
    assert.equal(r.f.saves.length, 1);
    const keys = [...r.f.files.keys()];
    assert.ok(keys.indexOf(r.f.path("serial-5.json")) < keys.indexOf(r.f.path("startup-0.json")));
    assert.ok(keys.indexOf(r.f.path("rip-2.json")) < keys.indexOf(r.f.path("startup-0.json")));
    for (let i = 0; i < 3; ++i) {
        assert.equal(r.get("startup-" + i + ".json").result.reason, "TERMINAL_BLOCKED");
        assert.equal(r.get("rip-" + i + ".json").result.reason, "TERMINAL_BLOCKED");
        assert.deepEqual(r.get("interfaces-" + i + ".json").result, {
            code: "UNOBSERVABLE", verified: false, reason: i ? "TERMINAL_BLOCKED" : "TERMINAL_REPLY"
        });
    }
    assert.doesNotMatch(JSON.stringify([...r.f.files.values()]), /private-value/);
}
{   // A line that stays down is evidence after a bounded wait, not a failed run.
    const r = run({up: false});
    assert.equal(r.failure, null);
    assert.equal(r.get("serial-5.json").result.code, "LINE_DOWN");
}
for (const [reply, code, reason] of [
    [{first: 2, second: "% Invalid input detected"}, "IOS_INCOMPLETE", null],
    [{first: 0, second: "% 10.0.0.0 overlaps with Serial1/0"}, "IOS_REJECTED", "overlaps"],
    [{first: 0, second: "% Something private"}, "IOS_REJECTED", "%"]
]) {
    const r = run({reply: c => c.startsWith("ip address") ? reply : null});
    assert.equal(r.failure.code, code);
    const s = r.get("ios-state.json");
    assert.equal(s.last.status, reply.first);
    assert.equal(s.last.reason, reason);
    assert.equal(s.step, 1);
    assert.doesNotMatch(JSON.stringify(s), /private|detected|10\.0/);
    assert.equal(r.log.length, 8); // no replay
}
{   // A restored copy has no creation receipts. The nine fixed EXEC reads
    // are the only commands allowed, and none can repeat or save.
    const f = make(), log = [], open = f.app.fileOpen;
    f.files.set(f.base + "/copy.pkt", "project");
    f.app.fileOpen = p => {
        open(p);
        for (const d of f.host.devices) {
            const restored = f.plan.verification.l3.filter(row => row.name === d.getName());
            decorate(d, {restored}, log);
            d.state.host = d.getName();
        }
        for (const e of f.plan.links) f.ws.createLink(e.a, e.pa, e.b, e.pb, e.type);
    };
    const r = drive(f, "reopen", log);
    assert.equal(r.failure, null);
    assert.equal(r.result.count, 41);
    assert.equal(r.result.verified, false);
    assert.equal(f.saves.length, 0);
    assert.deepEqual(log, ["show ip interface brief", "show ip route rip", "show startup-config"].flatMap(
        c => ["Router4", "Router0", "Router3"].map(n => [n, c, "enable"])));
    for (let i=0; i<3; ++i) assert.equal(r.get("rip-"+i+".json").result.code, "RIP_ROUTE");
}
{   // Missing saved hostname is an explicit failure on reopening.
    // The controller must read the observed rows, not only the result.
    const f = make(), log = [], open = f.app.fileOpen;
    f.files.set(f.base + "/copy.pkt", "project");
    f.app.fileOpen = p => {
        open(p);
        f.host.devices.forEach(d => decorate(d, {}, log));
        for (const e of f.plan.links) f.ws.createLink(e.a, e.pa, e.b, e.pb, e.type);
    };
    const r = drive(f, "reopen", log);
    assert.equal(r.failure.code, "TELEMETRY_INCOMPLETE");
    assert.equal(r.get("observed-0.json").result.code, "DRIFT");
    assert.equal(r.get("observed-3.json").result.code, "DRIFT");
    assert.equal(r.get("observed-18.json").result.code, "UNOBSERVABLE");
    assert.equal(r.get("serial-0.json").result.code, "LINE_UP");
    assert.equal(log.length, 0); // Failed router identity precedes every terminal read.
}
for (const diagnosticFailure of [null, "formatter", "storage"]) {
    // An uncertain second save is final, even when the optional diagnostic fails.
    let writes = 0;
    const text = "Building configuration...\r\n[OK]\r\n%private-value\r\n[confirm]";
    const r = run({diagnosticFailure, reply(c) {
        if (c === "write memory" && ++writes === 2) return {first:0, second:text};
    }});
    for (let i = 0; i < 3; i++) r.f.step();
    assert.equal(writes, 2);
    assert.equal(r.failure.code, "WRITE_UNCERTAIN");
    assert.equal(r.failure.position, 1);
    assert.equal(r.result, null);
    assert.equal(r.get("persist-0.json").result.code, "WRITE_ACCEPTED");
    assert.equal(r.get("persist-1.json"), null);
    assert.equal(r.get("persist-2.json"), null);
    assert.equal(r.f.saves.length, 1);
    assert.ok(r.f.saves[0].endsWith("/partial.pkt"));
    const state = r.get("persistence-state.json");
    if (diagnosticFailure) assert.equal(state,null);
    else assert.deepEqual(state, {operation:"WRITE",stage:"RESPONSE",form:"OBJECT",
        status:0,chars:text.length,lines:4,cr:true,lf:true,ok:true,building:true,percent:true,
        interactive:true,controls:false,echo:false,prompt:false});
    assert.doesNotMatch(JSON.stringify([...r.f.files.values()]), /private-/);
}
for (const diagnosticFailure of [null, "formatter", "storage"]) {
    // Late startup failure keeps the project and all earlier receipts.
    let reads = 0;
    const sample = "hostname Other\n description private-value\n!\nend";
    const r = run({diagnosticFailure, startup(host) {
        return ++reads === 2 ? sample : "hostname "+host+"\nend";
    }});
    for (let i = 0; i < 3; i++) r.f.step();
    assert.equal(reads,2);
    assert.equal(r.log.filter(x=>x[1]==="write memory").length,3);
    assert.equal(r.failure.code,"IOS_HOST_CHANGED");
    assert.equal(r.result,null);
    assert.equal(r.f.saves.length,1);
    assert.ok(r.f.saves[0].endsWith("/result.pkt"));
    assert.equal(r.get("startup-0.json").result.code,"STARTUP_LINES");
    assert.equal(r.get("startup-1.json"),null);
    assert.equal(r.get("startup-2.json"),null);
    assert.equal(r.get("persist-2.json").result.code,"WRITE_ACCEPTED");
    const state=r.get("persistence-state.json");
    if (diagnosticFailure) assert.equal(state,null);
    else assert.deepEqual(state,{operation:"STARTUP",stage:"EXEC",chars:sample.length,
        lines:4,echo:false,prompt:false,hostname:false,end:false,header:"HOSTNAME",headerWidth:14});
    assert.doesNotMatch(JSON.stringify([...r.f.files.values()]),/private-/);
}
for (const label of ["persist-1", "startup-1"]) {
    // The native operation succeeded. A later journal failure must not
    // report that success as a failed operation or advance the controller.
    const r=run({recordConflict:label+".json"});
    for (let i=0; i<3; i++) r.f.step();
    assert.equal(r.failure.code,"RECORD_UNCERTAIN");
    assert.equal(r.get("persistence-state.json"),null);
    assert.equal(r.log.filter(x=>x[1]==="write memory").length,label==="persist-1"?2:3);
    assert.equal(r.get("persist-0.json").result.code,"WRITE_ACCEPTED");
    assert.equal(r.get("startup-2.json"),null);
    assert.equal(r.f.saves.length,label==="persist-1"?0:1);
}
{
    let reads = 0;
    const r = run({startup(host) {
        ++reads;
        if (reads===1) return "hostname "+host+"\r\n!\r\nend\r\n";
        return "hostname "+host+"\n--More-- private-value";
    }});
    assert.equal(reads,2);
    assert.equal(r.failure,null);
    assert.equal(r.result.verified,false);
    assert.equal(r.log.filter(x=>x[1]==="write memory").length,3);
    for (let i=0; i<3; i++) assert.equal(r.get("interfaces-"+i+".json").result.up,5);
    assert.equal(r.get("startup-0.json").result.code,"STARTUP_LINES");
    const result=r.get("startup-1.json").result;
    assert.equal(result.code,"UNOBSERVABLE");
    assert.equal(result.verified,false);
    assert.equal(result.reason,"IOS_INCOMPLETE");
    assert.equal(result.shape.stage,"EXEC");
    assert.doesNotMatch(JSON.stringify(result),/private-value|Router/);
    assert.equal(r.get("startup-2.json").result.reason,"TERMINAL_BLOCKED");
    assert.equal(r.get("persistence-state.json"),null);
}
console.log("routing-core terminal checks passed");
