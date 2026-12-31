// Complete synthetic deployment of the frozen full plan up to the first write.
// Real physical, configuration, settle and runner modules. The simulated phone
// takes its voice VLAN only from the switch port state at the time of cabling.
// That models the hypothesis under test. It is not evidence about Packet Tracer.
"use strict";
const fs = require("node:fs"), vm = require("node:vm"), assert = require("node:assert/strict");
const {simulation} = require("./closed_physical.js");
const plan = JSON.parse(fs.readFileSync(0, "utf8"));
const model = new Map(plan.devices.map(d => [d.name, d.model]));
const uplinks = plan.links.map((e, i) => ({...e, i})).filter(e => e.pa === "Switch" || e.pb === "Switch")
    .map(e => e.pa === "Switch" ? {i: e.i, phone: e.a, name: e.b, port: e.pb} : {i: e.i, phone: e.b, name: e.a, port: e.pa});
const through = plan.links.filter(e => e.pa === "PC").map(e => ({phone: e.a, client: e.b}));
assert.equal(uplinks.length, 69);
assert.equal(new Set(uplinks.map(u => u.phone)).size, 69);
assert.ok(uplinks.every(u => model.get(u.phone) === "7960"));
assert.equal(through.length, 2);

function deployment(options = {}) {
    let now = 1000000, seq = 0, commands = 0;
    const ctx = vm.createContext({CM_PLAN: plan, Date: {now: () => now}},
        {codeGeneration: {strings: false, wasm: false}});
    for (const file of ["session", "running", "configuration", "settle", "clients", "discovery", "runner"]) {
        vm.runInContext(fs.readFileSync("EXTENSION/deployment/" + file + ".js", "ascii"), ctx);
    }
    const reads = {Vlan1: 0, Switch: 0, PC: 0};
    const f = simulation(plan), log = [], records = [], cabled = new Map(), voice = new Set();
    for (const d of plan.devices) f.api.create(d);
    for (const m of plan.modules) {
        f.api.install(m);
        f.net.getDevice(m.name).finish();
        f.api.complete(m);
    }
    const phoneOf = new Map(through.map(t => [t.client, t.phone]));
    for (const [n, d] of f.devices.entries()) {
        const ios = {host: "Stock", mode: "logout", suffix: "", scope: "", noise: ""};
        const kind = d.getModel();
        d.setPower = () => assert.fail("power change");
        Object.assign(d, {
            getHostName: () => ios.host, getEnablePassword: () => "", getEnableSecret: () => "",
            getConsoleLine: () => ({getOwnerDevice: () => d, getCommandInput: () => ""}),
            getIpcTerminalLine: () => ({getOwnerDevice: () => d, getCommandInput: () => "",
                getMode: () => ios.mode, getPrompt: () => ios.suffix ? ios.host + ios.suffix : "",
                ...(ios.suffix ? {getOutput: () => ios.host + ios.suffix + ios.noise} : {})}),
            enterCommand(c) {
                commands++;
                log.push({kind: "ios", name: d.getName(), command: c});
                ios.noise = "";
                if (c === "end") [ios.mode, ios.suffix] = ["enable", "#"];
                else if (c === "exit") [ios.mode, ios.suffix] = ["global", "(config)#"];
                else if (ios.mode === "logout" || ios.mode === "enable") [ios.mode, ios.suffix] = ["global", "(config)#"];
                if (c.startsWith("hostname ")) ios.host = c.slice(9);
                if (c.startsWith("interface ")) {
                    ios.scope = c.slice(10);
                    [ios.mode, ios.suffix] = ["int" + c[10], c.includes(".") ? "(config-subif)#" : "(config-if)#"];
                }
                if (c === "switchport voice vlan 20") voice.add(d.getName() + "|" + ios.scope);
                for (const [cmd, s] of [["ip dhcp pool ", "dhcp-config"], ["vlan ", "config-vlan"],
                    ["dial-peer voice ", "config-dial-peer"], ["router rip", "config-router"], ["telephony-service", "config-telephony"],
                    ["ephone-dn ", "config-ephone-dn"], ["ephone ", "config-ephone"]]) {
                    if (c.startsWith(cmd)) [ios.mode, ios.suffix] = [s, "(" + s + ")#"];
                }
                return {first: 0, second: ""};
            },
            setDhcpFlag(on) {
                assert.equal(on, true);
                const up = phoneOf.get(d.getName());
                log.push({kind: "dhcp", name: d.getName(), path: !up || cabled.has(up)});
                d.dhcp = true;
            }
        });
        d.noise = text => { if (ios.suffix) ios.noise = text; };
        for (const p of d.ports) {
            const label = p.getName();
            const order = kind === "7960" ? ["Vlan1", "Switch", "PC"].indexOf(label) : 0;
            const mac = "0200.000" + order + "." + (n + 1).toString(16).padStart(4, "0");
            p.getMacAddress = () => {
                if (kind === "7960") reads[label]++;
                if (options.mac && kind === "7960") return options.mac(cabled.has(d.getName()), mac, d.getName(), label);
                return mac;
            };
            if (kind === "AccessPoint-PT") continue;
            Object.assign(p, {isDhcpClientOn: () => d.dhcp === true, getSubnetMask: () => "255.255.255.0",
                setDhcpClientFlag() {}, setIpSubnetMask() {}, setDefaultGateway() {}, setDnsServerIp() {},
                getIpAddress: () => d.dhcp && label === "FastEthernet0" ? d.lease : "0.0.0.0"});
        }
    }
    const hosts = {};
    const lease = gateway => gateway.slice(0, -1) + (hosts[gateway] = (hosts[gateway] || 20) + 1);
    for (const a of plan.actions) if (a.kind === "set_endpoint_dhcp") f.net.getDevice(a.name).lease = lease(a.gateway);
    const gateways = new Map(plan.verification.extensions.map(b => [b.phone, plan.verification.l3.find(
        e => e.name === b.name && e.port === "FastEthernet0/0.20").address]));
    const create = f.ws.createLink;
    f.ws.createLink = (a, pa, b, pb, type) => {
        const u = uplinks.find(e => e.phone === (pa === "Switch" ? a : b));
        log.push({kind: "link", phone: u ? u.phone : null, a, b});
        if (u && options.link) return options.link(() => create(a, pa, b, pb, type));
        const ok = create(a, pa, b, pb, type);
        if (u) {
            cabled.set(u.phone, voice.has(u.name + "|" + u.port));
            f.net.getDevice(u.name).noise("\r\n%LINK-5-CHANGED: Interface " + u.port + ", changed state to up\r\n");
            if (cabled.get(u.phone)) {
                const d = f.net.getDevice(u.phone), ip = lease(gateways.get(u.phone));
                d.ports.push({getName: () => "Vlan20", getOwnerDevice: () => d, getLink: () => null,
                    getObjectUuid: () => "{00000000-2000-0000-0000-" + String(u.i + 1).padStart(12, "0") + "}",
                    isDhcpClientOn: () => true, getIpAddress: () => ip, getSubnetMask: () => "255.255.255.0"});
            }
        }
        return ok;
    };
    ctx.ipc = {...f.ipc, simulation: () => ({isSimulationMode: () => false,
        getCurrentSimTime: () => Math.floor(now / 5)})};
    ctx.cmClosedLease = () => {};
    ctx.cmClosedContext = () => "bound";
    ctx.cmClosedRecord = (_, label, body) => {
        records.push([label, body]);
        if (/^settle/.test(label)) log.push({kind: label, code: body.code, last: body.last});
        if (/^client-/.test(label)) log.push({kind: "client", code: body.code});
        if (/^attempt/.test(label)) log.push({kind: "attempt", step: body.step, index: body.index});
    };
    ctx.cmClosedPersistence = () => ({names: () => []});
    const a = {files: {}, panel: {count: 0, events: []}};
    const r = {step: "links", position: 0, seq: 0, role: "deploy", filename: "", context: "bound", physical: f.api};
    if (options.before) options.before(f, r, ctx, a);
    let error = null;
    try {
        while (r.step !== "persist") {
            assert.ok(++seq < 20000);
            if (options.tick) options.tick(f, r);
            now += ctx.cmClosedAdvance(a, r);
        }
    } catch (e) {
        if (!/^[A-Z_0-9]+$/.test(e.message)) throw e;
        error = e.message;
        // A stopped step is never dispatched again.
        const links = log.filter(x => x.kind === "link").length;
        assert.throws(() => ctx.cmClosedAdvance(a, r));
        assert.equal(log.filter(x => x.kind === "link").length, links);
    }
    return {f, r, a, log, records, error, commands, cabled, reads};
}
if (require.main !== module) {
    module.exports = {deployment, plan, uplinks};
    return;
}
{
    const {f, r, a, log, records, error, commands, cabled, reads} = deployment();
    assert.equal(error, null);
    // Same cables, each once, and exactly the original IOS commands in order.
    const links = log.filter(x => x.kind === "link");
    assert.equal(links.length, 219);
    assert.equal(f.links.length, 219);
    assert.equal(f.api.custody(), true);
    const attempts = log.filter(x => x.kind === "attempt");
    const steps = name => attempts.filter(x => x.step === name).map(x => x.index);
    assert.deepEqual(steps("cables"), uplinks.map(u => u.i));
    assert.deepEqual([...steps("links"), ...steps("cables")].sort((x, y) => x - y), plan.links.map((_, i) => i));
    const cut = plan.actions.findIndex(x => x.phase === "control");
    const expected = [...plan.actions.slice(0, cut), ...plan.voice_signals, ...plan.actions.slice(cut)]
        .filter(x => x.commands.length).flatMap(x => [...x.commands, "end"].map(c => x.name + "|" + c));
    const macs = log.filter(x => x.kind === "ios").map(x => x.name + "|" +
        x.command.replace(/^mac-address .*/, "mac-address {{PHONE_MAC}}"));
    assert.deepEqual(macs, expected);
    assert.equal(commands, expected.length);
    // Bound the native reads: 14 of Vlan1 and 3 of Switch for each phone.
    assert.deepEqual(reads, {Vlan1: 69 * 14, Switch: 69 * 3, PC: 0});
    // Every phone sends its own Vlan1 MAC, while its one cable is on Switch.
    const sent = log.filter(x => /^mac-address /.test(x.command || "")).map(x => x.command.slice(12));
    const wanted = plan.actions.filter(x => x.kind === "bind_phone_to_extension").map(x =>
        f.net.getDevice(x.phone).getPort("Vlan1").getMacAddress());
    assert.deepEqual(sent, wanted);
    assert.equal(new Set(sent).size, 69);
    for (const u of uplinks) {
        const linked = f.net.getDevice(u.phone).ports.filter(p => p.getLink()).map(p => p.getName());
        assert.equal(linked.filter(n => n !== "PC").join(), "Switch");
    }
    // Data access, bootstrap, wired window, signals, cables, held clients, window, control.
    const at = test => log.findIndex(test), last = test => log.findLastIndex(test);
    const isPhone = x => x.kind === "link" && x.phone;
    const signal = x => x.kind === "ios" && x.command === "switchport voice vlan 20";
    const behind = x => x.kind === "dhcp" && through.some(t => t.client === x.name);
    const order = [last(x => x.kind === "link" && !x.phone), at(x => x.kind === "ios"),
        last(x => x.kind === "dhcp" && !behind(x)), last(x => /^mac-address/.test(x.command || "")),
        at(x => x.kind === "settle-wired"), at(signal), last(signal), at(isPhone), last(isPhone),
        at(behind), last(behind), last(x => x.kind === "client"), at(x => x.kind === "settle-before"),
        at(x => /^spanning-tree/.test(x.command || "")), at(x => x.kind === "settle-after")];
    assert.ok(order.every((n, i) => n >= 0 && (!i || n > order[i - 1])), String(order));
    assert.equal(log.filter(x => x.kind === "dhcp").length, 107);
    assert.ok(log.filter(x => x.kind === "dhcp").every(x => x.path));
    // Every start, the two behind phones included, settles before the next.
    const turns = log.filter(x => x.kind === "dhcp" || x.kind === "client");
    assert.equal(turns.length, 214);
    assert.ok(turns.every((x, n) => n % 2 ? x.code === "LEASED" : x.kind === "dhcp"));
    assert.ok([...cabled.values()].every(Boolean));
    const windows = Object.fromEntries(log.filter(x => /^settle/.test(x.kind)).map(x => [x.kind, x]));
    assert.deepEqual(Object.values(windows).map(w => w.code), ["OBSERVED", "OBSERVED", "OBSERVED"]);
    assert.deepEqual([windows["settle-wired"].last.wired_ipv4, windows["settle-wired"].last.svi], [105, 0]);
    assert.deepEqual([windows["settle-before"].last.wired_ipv4, windows["settle-before"].last.svi], [107, 69]);
    assert.equal(a.panel.count, 219 + 884);
    assert.equal(records.filter(([k]) => /^action-/.test(k)).length, 884);
    assert.equal(r.step, "persist");
}
// Each pre-command boot poll marks its own attempt. No command changes.
{
    const slow = {Router4: 2, Switch5: 3, MLS3: 1}, normal = deployment();
    const cold = polls => ({before: f => {
        for (const [name, n] of Object.entries(polls)) {
            let left = n;
            f.net.getDevice(name).isBooting = () => left-- > 0;
        }
    }});
    const d = deployment(cold(slow));
    assert.equal(d.error, null);
    const ios = x => x.log.filter(e => e.kind === "ios");
    assert.equal(JSON.stringify(ios(d)), JSON.stringify(ios(normal)));
    const marks = d.records.filter(([k]) => /^boot-wait-/.test(k));
    assert.equal(marks.length, 6);
    assert.ok(!normal.records.some(([k]) => /^boot-wait-/.test(k)));
    const attempts = new Map(d.records.filter(([k]) => /^attempt-/.test(k)));
    assert.equal(attempts.size, normal.records.filter(([k]) => /^attempt-/.test(k)).length + 6);
    for (const [key, body] of marks) {
        const attempt = attempts.get(key.replace("boot-wait", "attempt"));
        assert.deepEqual([attempt.step, body.code], ["apply", "WAIT_BOOT"]);
        assert.deepEqual(Object.keys(body), ["index", "code"]);
        assert.equal(body.index, attempt.index);
        assert.ok(d.r.steps[body.index].name in slow);
        // The marker directly follows its attempt, so nothing was sent.
        const at = d.records.findIndex(([k]) => k === key);
        assert.equal(d.records[at - 1][0], key.replace("boot-wait", "attempt"));
    }
    const stuck = deployment(cold({Router4: Infinity}));
    assert.equal(stuck.error, "WAIT_EXPIRED");
    assert.ok(!ios(stuck).some(e => e.name === "Router4"));
    // About 150 seconds of polls, all marked.
    assert.ok(stuck.records.filter(([k]) => /^boot-wait-/.test(k)).length < 380);
}
// No phone ever gains a voice interface. Both late windows end after four
// samples with their own status. Every cable, client and command stays the same.
{
    const hide = f => uplinks.forEach(u => {
        const ports = f.net.getDevice(u.phone).ports, n = ports.findIndex(p => p.getName() === "Vlan20");
        if (n >= 0) ports.splice(n, 1);
    });
    const normal = deployment(), quiet = deployment({tick: hide});
    assert.equal(quiet.error, null);
    const windows = quiet.log.filter(x => /^settle/.test(x.kind));
    assert.deepEqual(windows.map(x => [x.kind, x.code]), [["settle-wired", "OBSERVED"],
        ["settle-before", "VOICE_MISSING"], ["settle-after", "TIMEOUT"]]);
    const effects = d => JSON.stringify(d.log.filter(x => !/^settle/.test(x.kind)));
    assert.equal(effects(quiet), effects(normal));
    const labels = d => d.records.map(([k]) => k);
    assert.deepEqual(labels(quiet), labels(normal));
    for (const [key, body] of quiet.records.filter(([k]) => /^settle-(before|after)$/.test(k))) {
        if (key === "settle-after") { assert.ok(body.elapsed_ms >= 120000); continue; }
        assert.equal(body.missing.map(x => x.sample).join(), "1,2,3,4", key);
        assert.ok(body.elapsed_ms >= 30000 && body.elapsed_ms < 32000, key);
    }
    assert.equal(quiet.a.panel.count, normal.a.panel.count);
    // Losing supervision on the closing sample leaves no window record.
    for (const key of ["settle-before", "settle-after"]) {
        const lost = deployment({tick: hide, before: (_, r, ctx) => {
            const make = ctx.cmClosedSettle;
            let ended = false;
            ctx.cmClosedSettle = (...args) => {
                const w = make(...args), wanted = args[key === "settle-before" ? 5 : 6] === true;
                return {poll: t => { const v = w.poll(t); ended = wanted && v !== null; return v; }};
            };
            ctx.cmClosedLease = () => { if (ended) throw Error("SUPERVISION_LOST"); };
        }});
        assert.equal(lost.error, "SUPERVISION_LOST");
        assert.ok(!labels(lost).includes(key));
        assert.equal(labels(lost).includes("settle-before"), key === "settle-after");
    }
}
const none = d => assert.equal(d.log.filter(x => x.kind === "ios" || x.kind === "dhcp").length, 0);
// No usable Vlan1 on just the last of the 69 phones still stops all commands.
{
    const final = uplinks[68].phone, first = uplinks[0].phone;
    const at = (name, fake, code) => {
        const d = deployment({mac: (_, value, phone, label) =>
            phone === final && label === name ? fake : value, ...code.options});
        assert.equal(d.error, code.error, name + fake);
        none(d);
        assert.equal(d.log.filter(x => x.phone).length, 0);
    };
    const macs = {};
    deployment({mac: (_, value, phone, label) => { macs[phone + label] = value; return value; }});
    at("Vlan1", "0000.0000.0000", {error: "PHONE_MAC_SOURCE"});
    at("Vlan1", "", {error: "PHONE_MAC_SOURCE"});
    at("Vlan1", "0300.0000.0001", {error: "PHONE_MAC"});
    at("Vlan1", macs[final + "Switch"], {error: "PHONE_MAC_SOURCE"});
    at("Vlan1", macs[first + "Vlan1"], {error: "PHONE_DUPLICATE"});
    at("Vlan1", macs[first + "Switch"], {error: "PHONE_DUPLICATE"});
    at("Switch", macs[first + "Vlan1"], {error: "PHONE_DUPLICATE"});
    at("", "", {error: "PHONE_MAC_SOURCE", options: {before: f => f.net.getDevice(final).ports.reverse()}});
}
// One changed port after the cable stops at that phone, the last one included.
for (const label of ["Vlan1", "Switch"]) for (const n of [0, 68]) {
    const d = deployment({mac: (up, value, phone, port) =>
        up && phone === uplinks[n].phone && port === label ? value.replace("0200", "0600") : value});
    assert.equal(d.error, "PHONE_CHANGED");
    assert.equal(d.log.filter(x => x.phone).length, n + 1);
    assert.ok(!d.log.some(x => /^spanning-tree/.test(x.command || "")));
}
// No MAC before cabling: stop with every device intact and zero commands.
for (const [mac, code] of [[() => "", "PHONE_MAC"], [() => undefined, "PHONE_MAC"],
    [() => "0000.0000.0000", "PHONE_MAC"], [() => "02-00:00.00.00.08", "PHONE_MAC"], [() => "0200.0000.00aa", "PHONE_MAC_SOURCE"],
    [() => { throw Error("private"); }, "CONFIG_UNCERTAIN"]]) {
    const d = deployment({mac: (up, value) => up ? value : mac()});
    assert.equal(d.error, code);
    none(d);
    assert.equal(d.log.filter(x => x.phone).length, 0);
}
// The router must not bind a number to a replacement address seen after the first read.
{
    const seen = new Set();
    const d = deployment({mac: (_, value, name, label) => {
        if (seen.has(name + label)) return value.replace("0200", "0600");
        seen.add(name + label);
        return value;
    }});
    assert.equal(d.error, "PHONE_CHANGED");
    assert.ok(!d.log.some(x => /^mac-address /.test(x.command || "")));
    assert.equal(d.log.filter(x => x.phone).length, 0);
}
// The MAC changes when the first phone powers up: no second cable, no control.
{
    const d = deployment({mac: (up, value) => up ? value.replace("0200", "0600") : value});
    assert.equal(d.error, "PHONE_CHANGED");
    assert.equal(d.log.filter(x => x.phone).length, 1);
    assert.ok(!d.log.some(x => /^spanning-tree/.test(x.command || "")));
}
// An uncertain cable result is not repeated and nothing follows it.
for (const link of [() => false, make => { make(); return false; }, () => true]) {
    const d = deployment({link});
    assert.match(d.error, /^(LINK_UNCONFIRMED|LINK_READBACK_MISMATCH)$/);
    assert.equal(d.log.filter(x => x.phone).length, 1);
}
// A phone already cabled, or an early cable lost before the phones, stops the run.
{
    const u = uplinks[0], e = plan.links[u.i];
    const d = deployment({before: f => f.ws.createLink(e.a, e.pa, e.b, e.pb, e.type)});
    assert.equal(d.error, "EXTRA_LINK");
    none(d);
    let done = false;
    const lost = deployment({tick: (f, r) => {
        if (!done && r.step === "apply" && r.position === 600) { done = true; f.links.pop(); }
    }});
    assert.equal(lost.error, "CUSTODY_CHANGED");
    assert.equal(lost.log.filter(x => x.phone).length, 0);
}
{
    let done = false;
    const d = deployment({tick: (f, r) => {
        if (!done && r.step === "cables" && r.position === 150) { done = true; f.links.shift(); }
    }});
    assert.equal(d.error, "MISSING_LINKS");
    assert.ok(!d.log.some(x => /^spanning-tree/.test(x.command || "")));
}
console.log("late phone cable checks passed");
