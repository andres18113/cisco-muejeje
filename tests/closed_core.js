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
        getStartupFile() { return ["hostname " + s.host, "!", "end"]; },
        enterCommand(c, start) {
            log.push([d.getName(), c, start]);
            if (o.reply) { const r = o.reply(c, log); if (r) return r; }
            if (start === "global") [s.mode, s.suffix] = ["global", "(config)#"];
            if (start === "enable") [s.mode, s.suffix] = ["enable", "#"];
            let out = "";
            if (c === "write memory") return {first:0,second:"Building configuration...\n[OK]"};
            if (c === "show ip interface brief") {
                const rows = Object.entries(status).map(([port, st]) => port + " " + st.ip + " YES manual up up");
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
    return drive(f, "deploy", log);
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
        assert.equal(r.log.length, 126);
        assert.equal(r.log.filter(x => x[1] === "show ip interface brief").length, 3);
        assert.equal(r.log.filter(x => x[1] === "write memory").length, 3);
        assert.equal(r.result.count, 71);
        assert.equal(r.get("startup-0.json").result.code, "STARTUP_LINES");
        assert.equal(r.get("interfaces-0.json").result.up, 5);
        assert.equal(r.result.verified, false);
        for (let i = 0; i < 6; i++) {
            const row = r.get("serial-" + i + ".json");
            assert.deepEqual(row.result, {code: "LINE_UP", verified: false, up: true, protocol: true, clock: 2000000});
        }
    }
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
    assert.equal(r.failure.code, "PERSISTENCE_DEVICE");
    assert.equal(r.get("observed-0.json").result.code, "DRIFT");
    assert.equal(r.get("observed-3.json").result.code, "DRIFT");
    assert.equal(r.get("observed-18.json").result.code, "UNOBSERVABLE");
    assert.equal(r.get("serial-0.json").result.code, "LINE_UP");
    assert.ok(log.length === 3 && log.every(x => x[1] === "show ip interface brief"));
}
console.log("routing-core terminal checks passed");
