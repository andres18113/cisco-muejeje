// One CDP restart per voice switch inside the complete synthetic deployment.
// The simulated handset gains Vlan20 when its own switch restarts CDP. That
// models the seven-phone pilot. It is not evidence about Packet Tracer.
"use strict";
const assert = require("node:assert/strict");
const {deployment, plan, uplinks} = require("./closed_late_cables.js");
const targets = plan.cdp_refresh.map(x => x.name);
const own = name => uplinks.filter(u => u.name === name).map(u => u.phone);
const restart = c => c === "no cdp run" || c === "cdp run";
const uuid = n => "{00000000-3000-0000-0000-" + String(n).padStart(12, "0") + "}";
assert.equal(targets.length, 8);
assert.deepEqual([...new Set(uplinks.map(u => u.name))].sort(), [...targets].sort());

// repair: phones recover after "cdp run". change: called with the reading
// device model before the run starts. on: called for every IOS command.
function run({repair = true, change, on, delay = 0, tick, before} = {}) {
    const live = new Set(), due = new Map();
    let world;
    const result = deployment({
        before(f, r, ctx, a) {
            const ports = new Map();
            world = {f, r, ctx, a, live, ports, neighbors: new Map()};
            for (const u of uplinks) {
                const d = f.net.getDevice(u.phone), real = d.ports.push;
                // The cable alone does not bring up voice in this model.
                d.ports.push = function (...x) {
                    return x[0].getName() === "Vlan20" && !x[0].allowed ? this.length : real.apply(this, x);
                };
                const p = f.net.getDevice(u.name).getPort(u.port), port = {mode: 3, access: 10, voice: 20, up:true, protocol:true};
                ports.set(u.phone, port);
                Object.assign(p, {getAdminOpMode: () => port.mode, getAccessVlan: () => port.access,
                    getVoipVlanId: () => port.voice, isPortUp: () => port.up, isProtocolUp: () => port.protocol});
            }
            for (const name of [...targets, ...uplinks.map(u => u.phone)]) {
                const d = f.net.getDevice(name);
                d.getProcess = id => {
                    assert.equal(id, "CdpProcess");
                    const custom = world.neighbors.get(name);
                    return {getOwnerDevice: () => d, getNeighborTable: () => ({getNeighborTableCount: () =>
                        custom ? custom() : targets.includes(name) ? 2 : live.has(name) ? 1 : 0})};
                };
            }
            for (const name of targets) {
                const d = f.net.getDevice(name), enter = d.enterCommand;
                d.enterCommand = (c, mode) => {
                    const reply = enter.call(d, c, mode);
                    if (c === "cdp run" && repair) for (const phone of own(name)) due.set(phone, ctx.Date.now() + delay);
                    return on ? on(name, c, reply, world) : reply;
                };
            }
            if (change) change(world);
            if (before) before(world);
        },
        tick(f, r) {
            for (const [phone, at] of due) {
                if (world.ctx.Date.now() < at) continue;
                due.delete(phone);
                raise(world, phone);
            }
            if (tick) tick(world, r);
        }
    });
    return {...result, live, world, restarts: result.log.filter(x => x.kind === "ios" && restart(x.command))
        .map(x => x.name + "|" + x.command)};
}
function raise(world, phone) {
    const {f, live} = world, d = f.net.getDevice(phone), n = uplinks.findIndex(u => u.phone === phone);
    if (live.has(phone)) return;
    live.add(phone);
    const router = plan.verification.extensions.find(b => b.phone === phone).name;
    const gateway = plan.verification.l3.find(e => e.name === router && e.port === "FastEthernet0/0.20").address;
    d.ports.push({allowed: true, getName: () => "Vlan20", getOwnerDevice: () => d, getLink: () => null,
        getObjectUuid: () => uuid(n + 1), isDhcpClientOn: () => true,
        getIpAddress: () => gateway.slice(0, -1) + (100 + n), getSubnetMask: () => "255.255.255.0"});
}
const record = (d, key) => (d.records.find(([k]) => k === key) || [])[1];
const all = targets.flatMap(n => [n + "|no cdp run", n + "|cdp run"]);
const zero = {phones: 69, vlan20: 0, neighbors: 0, unread: 0, ports: 69, ready: true};
const plain = x => JSON.parse(JSON.stringify(x));

// Full deployments are CPU intensive on shared CI runners. Keep the same
// assertions and one 30 s subprocess budget per independent fault family.
const group = process.argv[2] || "all";
const selected = name => group === "all" || group === name;
const groups = ["positive", "ports", "neighbors", "dispatch", "custody", "order"];
assert(group === "all" || groups.includes(group), "unknown discovery group");
const normal = selected("positive") || selected("order") ? run() : null;
const baseline = selected("positive") || selected("ports") || selected("neighbors") ?
    run({change: w => w.neighbors.set(uplinks[0].phone, () => null)}) : null;
// Any contradiction or unreadable value withholds all eight. Control goes on.
const last = uplinks[68], head = uplinks[0];
const port = (key, value) => w => { w.ports.get(last.phone)[key] = value; };
const count = (phone, fn) => w => w.neighbors.set(phone, fn);
const ports = [
    ...["up", "protocol"].flatMap(k => [false, null].map(v => [k+" "+v, {ports:68}, port(k,v)])),
    ["one Vlan20 anywhere", {vlan20: 1, neighbors: 1}, null, w => raise(w, last.phone)],
    ["Vlan20 without a neighbour", {vlan20: 1}, count(last.phone, () => 0), w => raise(w, last.phone)],
    ["phone neighbour", {neighbors: 1}, count(last.phone, () => 1)],
    ["first phone neighbour", {neighbors: 1}, count(head.phone, () => 3)],
    ["voice VLAN", {ports: 68}, port("voice", 1)], ["data VLAN", {ports: 68}, port("access", 30)],
    ["trunk mode", {ports: 68}, port("mode", 2)], ["unreadable VLAN", {ports: 68}, port("voice", undefined)],
];
const neighbors = [
    ["missing process", {unread: 1}, w => { w.f.net.getDevice(last.phone).getProcess = () => null; }],
    ["foreign process", {unread: 1}, w => { w.f.net.getDevice(last.phone).getProcess =
        w.f.net.getDevice(head.phone).getProcess; }],
    ["getter throws", {unread: 1}, count(last.phone, () => { throw Error("private"); })],
    ...[null, undefined, "0", -1, 0.5, 2000, false].map(v =>
        ["count " + v, {unread: 1}, count(last.phone, () => v)])
];
const gates = (selected("ports") ? ports : []).concat(selected("neighbors") ? neighbors : []);
for (const [label, wrong, change, late] of gates) {
    let done = false;
    const d = run({change, tick: late && ((w, r) => {
        if (!done && r.step === "apply" && r.settling && r.resume) { done = true; late(w); }
    })});
    assert.equal(d.error, null, label);
    assert.deepEqual(d.restarts, [], label);
    assert.deepEqual(plain(record(d, "discovery-gate")),
        {code: "WITHHELD", verified: false, before: {...zero, ...wrong, ready: false}}, label);
    assert.ok(!d.records.some(([k]) => /^discovery-\d/.test(k)), label);
    assert.equal(d.a.panel.count, baseline.a.panel.count, label);
    assert.ok(d.log.some(x => /^spanning-tree/.test(x.command || "")), label);
    if (!late) assert.equal(record(d, "settle-after").code, "TIMEOUT", label);
}
if (selected("positive")) {
    // All eight, once each, in place, with every other effect unchanged.
    {
        assert.equal(normal.error, null);
        assert.deepEqual(normal.restarts, all);
        const {log} = normal, first = log.findIndex(x => x.command === "no cdp run");
        const last = log.findLastIndex(x => x.command === "cdp run");
        const before = log.findIndex(x => x.kind === "settle-before"), stp = log.findIndex(x => /^spanning-tree/.test(x.command || ""));
        assert.ok(before >= 0 && before < first && last < stp);
        // Nothing but the restart itself happens between the window and control.
        assert.deepEqual(log.slice(before + 1, stp).filter(x => x.kind !== "attempt").map(x => x.name + "|" + x.command),
            targets.flatMap(n => ["no cdp run", "cdp run", "end"].map(c => n + "|" + c)));
        assert.deepEqual(log.slice(before + 1, stp).filter(x => x.step === "discovery").map(x => x.index),
            targets.flatMap((_, i) => [i, i, i]));
        assert.deepEqual(plain(record(normal, "discovery-gate")), {code: "READY", verified: false, before: zero});
        targets.forEach((name, i) => {
            const n = own(name).length;
            assert.deepEqual(plain(record(normal, "discovery-" + i)), {name, code: "ACCEPTED", accepted: 3, verified: false,
                before: {phones: n, vlan20: 0, neighbors: 0, unread: 0, ports: n, ready: true, total: 2}});
        });
        assert.equal(record(normal, "settle-before").code, "VOICE_MISSING");
        assert.equal(record(normal, "settle-after").code, "OBSERVED");
        assert.equal(record(normal, "settle-after").stable.matched, 176);
        assert.equal(record(normal, "voice-ports").matched, 69);
        assert.doesNotMatch(JSON.stringify(normal.records.filter(([k]) => /^discovery/.test(k))), /0200[.:]/);
        assert.equal(normal.a.panel.count, baseline.a.panel.count + 8);
        const status = normal.r.config.status(), plainStatus = baseline.r.config.status();
        assert.deepEqual([status.accepted, status.submitted, status.index, status.step, status.blocked],
            [plainStatus.accepted + 24, status.accepted, plainStatus.index, 0, false]);
        // Same effects apart from the 24 added commands.
        const effects = d => d.log.filter(x => /^(ios|link|dhcp)$/.test(x.kind));
        const start = effects(normal).findIndex(x => x.command === "no cdp run"), rest = effects(normal);
        rest.splice(start, 24);
        assert.deepEqual(plain(rest), plain(effects(baseline)));
        assert.deepEqual(normal.reads, baseline.reads);
    }
    // The last window waits for a slow recovery instead of ending after 30 s.
    {
        const slow = run({delay: 200000}), none = run({repair: false});
        assert.equal(slow.error, null);
        assert.equal(record(slow, "settle-after").code, "OBSERVED");
        assert.ok(record(slow, "settle-after").elapsed_ms > 32000);
        assert.equal(none.error, null);
        assert.deepEqual(none.restarts, all);
        assert.equal(record(none, "settle-after").code, "TIMEOUT");
        assert.ok(record(none, "settle-after").elapsed_ms >= 120000);
        assert.ok(record(none, "settle-after").elapsed_ms < 312000);
    }
    // A switch whose phones recover by themselves after the gate is skipped alone.
    for (const at of [0, 3, 7]) {
        const d = run({tick: (w, r) => {
            if (r.step === "discovery" && r.position === at && !r.restart) raise(w, own(targets[at])[0]);
        }});
        assert.equal(d.error, null);
        assert.deepEqual(d.restarts, all.filter(x => !x.startsWith(targets[at] + "|")));
        const row = record(d, "discovery-" + at);
        assert.deepEqual([row.code, row.accepted, row.before.vlan20, row.before.ready], ["WITHHELD", 0, 1, false]);
        assert.equal(d.a.panel.count, normal.a.panel.count);
    }
    // An unavailable total on the switch itself is recorded and never decides.
    {
        const d = run({change: count(targets[2], () => { throw Error("private"); })});
        assert.deepEqual(d.restarts, all);
        assert.equal(record(d, "discovery-2").before.total, null);
    }
}
if (selected("dispatch")) {
    // A refused or uncertain reply stops at that command. Nothing follows it.
    for (const name of [targets[0], targets[4], targets[7]]) for (const command of ["no cdp run", "cdp run"]) {
        for (const [reply, code] of [[{first: 2, second: ""}, "IOS_INCOMPLETE"],
            [{first: 0, second: "% Invalid input detected"}, "IOS_REJECTED"], [null, "IOS_INCOMPLETE"]]) {
            const d = run({on: (n, c, ok) => n === name && c === command ? reply : ok});
            assert.equal(d.error, code);
            assert.deepEqual(d.restarts, all.slice(0, all.indexOf(name + "|" + command) + 1));
            assert.equal(d.log.filter(x => x.kind === "ios").at(-1).command, command);
            assert.equal(d.r.step, "discovery");
            assert.ok(!record(d, "discovery-" + targets.indexOf(name)));
        }
    }
}
if (selected("custody")) {
    // Lost supervision, document, inventory or identity stops before a command.
    const losses = [
        ["lease", w => { w.ctx.cmClosedLease = () => { throw Error("SUPERVISION_LOST"); }; }, "SUPERVISION_LOST"],
        ["document", w => { w.ctx.cmClosedContext = () => "other"; }, "LOST_WORKSPACE"]
    ];
    for (const [label, act, code] of losses) for (const at of [0, 1, 2, 3, 23]) {
        let n = 0;
        const d = run({before: w => {
            const write = w.ctx.cmClosedRecord;
            w.ctx.cmClosedRecord = (a, key, body) => {
                write(a, key, body);
                if (/^attempt/.test(key) && body.step === "discovery" && n++ === at) act(w);
            };
        }});
        assert.equal(d.error, code, label);
        const sent = d.log.slice(d.log.findIndex(x => x.kind === "settle-before")).filter(x => x.kind === "ios");
        assert.equal(sent.length, at, label);
    }
    {
        const lost = change => {
            let done = false;
            return run({tick: (w, r) => {
                if (!done && r.step === "discovery" && r.position === 1) { done = true; change(w); }
            }});
        };
        const phone = own(targets[1])[0];
        let d = lost(w => { w.f.net.getDevice(phone).getObjectUuid = () => uuid(999); });
        assert.match(d.error, /CHANGED|OWNER/);
        assert.equal(d.restarts.length, 2);
        d = lost(w => { w.f.net.getDevice(targets[1]).getObjectUuid = () => uuid(998); });
        assert.match(d.error, /CHANGED|OWNER/);
        assert.equal(d.restarts.length, 2);
        d = lost(w => { w.f.net.getDevice(targets[1]).isBooting = () => true; });
        // Skipped while it boots. The existing control step then waits and expires.
        assert.equal(d.error, "WAIT_EXPIRED");
        assert.deepEqual(d.restarts, all.filter(x => !x.startsWith(targets[1] + "|")));
        assert.equal(record(d, "discovery-1").before.ports, 0);
        d = run({on: (name, c, reply, w) => {
            if (name === targets[1] && c === "no cdp run") w.f.net.getDevice(name).isBooting = () => true;
            return reply;
        }});
        assert.equal(d.error, "IOS_REBOOTED");
        assert.deepEqual(d.restarts, all.slice(0, 3));
        let done = false;
        d = run({tick: (w, r) => {
            if (!done && r.settling && r.resume) { done = true; w.f.links.pop(); }
        }});
        assert.match(d.error, /CUSTODY|INVENTORY|LINK/);
        assert.deepEqual(d.restarts, []);
    }
}
if (selected("order")) {
    // The sequencer itself refuses other rows, repeats, order changes and readers.
    {
        const d = run({tick: (w, r) => {
            if (r.step !== "discovery" || w.seen) return;
            w.seen = true;
            const make = owns => w.ctx.cmClosedConfiguration(w.ctx.ipc, plan, owns);
            const rows = plan.cdp_refresh;
            assert.throws(() => make(null).restart(rows[0]), /CONFIG_READ_ONLY/);
            assert.throws(() => make(w.f.api.owns).restart(rows[0]), /CONFIG_ORDER/);
            assert.throws(() => make(w.f.api.owns).restart({...rows[0]}), /CONFIG_CHANGED/);
        }});
        assert.equal(d.error, null);
        for (const pick of [1, 0]) {
            const e = run({tick: (w, r) => {
                // Replay the first row, or send a control action in mid-restart.
                if (r.step !== "discovery" || r.config.status().step !== (pick ? 0 : 1) || r.position !== pick) return;
                assert.throws(() => pick ? r.config.restart(plan.cdp_refresh[0]) :
                    r.config.apply(r.steps[r.resume]), /CONFIG_ORDER/);
            }});
            assert.equal(e.error, "CONFIG_BLOCKED");
        }
        // Even an unused row is refused before the voice signals and after control starts.
        for (const at of [r => r.position === 5, r => r.settled === "settle-before" && r.position === r.steps.length - 1]) {
            let tried = false;
            const e = run({change: count(head.phone, () => null), tick: (w, r) => {
                if (tried || r.step !== "apply" || !at(r) || r.config.status().step) return;
                tried = true;
                assert.throws(() => r.config.restart(plan.cdp_refresh[0]), /CONFIG_ORDER/);
            }});
            assert.equal(tried, true);
            assert.equal(e.error, "CONFIG_BLOCKED");
            assert.deepEqual(e.restarts, []);
        }
        const make = rows => normal.world.ctx.cmClosedConfiguration(normal.world.ctx.ipc, {...plan, cdp_refresh: rows}, null);
        const rows = plan.cdp_refresh;
        make(rows);
        for (const wrong of [rows.slice(1), [...rows, rows[0]], [{...rows[0], commands: ["no cdp run"]}, ...rows.slice(1)],
            [{...rows[0], commands: ["no cdp run", "cdp run", "exit"]}, ...rows.slice(1)],
            [{...rows[0], name: "Switch4"}, ...rows.slice(1)], [{...rows[0], name: "Router3"}, ...rows.slice(1)], []]) {
            assert.throws(() => make(wrong), /CDP_SCOPE/);
        }
    }
}
console.log("CDP restart checks passed", group);
