// Synthetic getters on the frozen full plan. Any native member that is not
// listed below, including consoles, commands and setters, fails the test.
"use strict";
const fs = require("node:fs"), vm = require("node:vm"), assert = require("node:assert/strict");
const plan = JSON.parse(fs.readFileSync(0, "utf8"));
const ctx = vm.createContext({CM_PLAN: plan}, {codeGeneration: {strings: false, wasm: false}});
for (const file of ["session", "configuration", "settle", "reopen-settle", "runner"]) {
    vm.runInContext(fs.readFileSync("EXTENSION/deployment/" + file + ".js", "utf8"), ctx);
}
const signals = plan.voice_signals, label = s => s.commands[0].slice(10);
const models = new Map(plan.devices.map(d => [d.name, d]));

// Each signal belongs to one planned cable to the Switch port of a distinct phone.
const phones = signals.map(s => {
    const ends = plan.links.flatMap(l => [[l.a, l.pa, l.b, l.pb], [l.b, l.pb, l.a, l.pa]])
        .filter(e => e[0] === s.name && e[1] === label(s));
    assert.equal(ends.length, 1);
    assert.equal(models.get(ends[0][2]).model, "7960");
    assert.equal(ends[0][3], "Switch");
    return ends[0][2];
});
assert.equal(new Set(phones).size, 69);

function strict(name, members) {
    return new Proxy(members, {
        get(target, key) {
            if (key in target) return target[key];
            // Existence tests by typeof are allowed. Nothing here is callable.
            if (/^(getAdminOpMode|getAccessVlan|getVoipVlanId|isPortUp|isProtocolUp)$/.test(key)) return undefined;
            assert.fail("unexpected native member " + name + "." + String(key));
        },
        set() { assert.fail("native write"); }
    });
}
function simulation(port = {}, device = {}) {
    const state = {reads: 0};
    const net = new Map([...new Set(signals.map(s => s.name))].map(name => {
        const d = strict(name, {
            getName: () => name, getModel: () => models.get(name).model,
            getType: () => models.get(name).type, getPower: () => true, isBooting: () => false,
            getPort: p => strict(p, {
                getName: () => p, getOwnerDevice: () => d, getAdminOpMode: () => 3,
                getAccessVlan: () => 10, getVoipVlanId: () => 20,
                isPortUp: () => true, isProtocolUp: () => true, ...port}),
            ...device});
        return [name, d];
    }));
    return {state, net, ipc: {network: () => ({getDevice: n => { state.reads++; return net.get(n); }})}};
}
function run(sim, role = "deploy", change = {}) {
    const log = [], r = {role, filename: role === "deploy" ? "" : "copy.pkt", context: "bound"};
    ctx.cmClosedLease = change.lease || (() => {});
    ctx.cmClosedContext = change.context || (name => {
        assert.equal(name, r.filename);
        return "bound";
    });
    ctx.cmClosedRecord = (_, key, body) => log.push([key, JSON.parse(JSON.stringify(body))]);
    const owns = role === "deploy" ? change.owns || ((name, d) => sim.net.get(name) === d) : null;
    const reader = ctx.cmClosedConfiguration(sim.ipc, plan, owns);
    let error = null;
    try { ctx.cmClosedVoicePorts({}, r, reader); }
    catch (e) { error = e.message; }
    return {log, error, status: reader.status()};
}
for (const role of ["deploy", "reopen"]) {
    const sim = simulation(), {log, error, status} = run(sim, role);
    assert.equal(error, null);
    assert.equal(log.length, 1);
    const [key, out] = log[0];
    assert.equal(key, "voice-ports");
    assert.deepEqual({...out, rows: 0}, {code: "VOICE_PORTS", verified: false, expected: 69,
        matched: 69, drift: 0, unobserved: 0, rows: 0});
    assert.deepEqual(out.rows, signals.map(s => ({id: s.id, code: "MATCH",
        mode: 3, access: 10, voice: 20, up: true, protocol: true})));
    assert.equal(sim.state.reads, 69);
    assert.deepEqual([status.submitted, status.accepted, status.queries, status.blocked], [0, 0, 0, false]);
    assert.ok(JSON.stringify(out).length < 65536);
}
// Values and getters may disagree or fail. Only fixed codes and scalars remain.
const boom = () => { throw Error("private-value"); };
for (const [port, code, field, value] of [
    [{getVoipVlanId: () => 1}, "DRIFT", "voice", 1],
    [{getVoipVlanId: () => -1}, "DRIFT", "voice", -1],
    [{getAccessVlan: () => 1}, "DRIFT", "access", 1],
    [{getAdminOpMode: () => 2}, "DRIFT", "mode", 2],
    [{getVoipVlanId: undefined}, "UNOBSERVABLE", "voice", null],
    [{getVoipVlanId: boom}, "UNOBSERVABLE", "voice", null],
    [{getVoipVlanId: () => "private-value"}, "UNOBSERVABLE", "voice", null],
    [{getVoipVlanId: () => ({x: "private-value"})}, "UNOBSERVABLE", "voice", null],
    [{getVoipVlanId: () => NaN}, "UNOBSERVABLE", "voice", null],
    [{getVoipVlanId: () => 20.5}, "UNOBSERVABLE", "voice", null],
    [{getVoipVlanId: () => 1e9}, "UNOBSERVABLE", "voice", null],
    [{isPortUp: boom}, "MATCH", "up", null],
    [{isProtocolUp: () => 1}, "MATCH", "protocol", null],
    [{isProtocolUp: () => false}, "MATCH", "protocol", false]
]) {
    const {log, error, status} = run(simulation(port));
    assert.equal(error, null);
    assert.equal(status.blocked, false);
    const out = log[0][1];
    assert.ok(out.rows.every(row => row.code === code && row[field] === value));
    assert.equal(out[{MATCH: "matched", DRIFT: "drift", UNOBSERVABLE: "unobserved"}[code]], 69);
    assert.doesNotMatch(JSON.stringify(out), /private/);
}
{
    const {log, error} = run(simulation({}, {isBooting: () => true}));
    assert.equal(error, null);
    assert.equal(log[0][1].unobserved, 69);
    assert.deepEqual(log[0][1].rows[0], {id: signals[0].id, code: "WAIT_BOOT",
        mode: null, access: null, voice: null, up: null, protocol: null});
}
// Lost identity, supervision or document records nothing.
for (const [port, device, change, code] of [
    [{}, {getModel: () => "Other"}, {}, "CONFIG_DEVICE"],
    [{}, {getType: () => 99}, {}, "CONFIG_DEVICE"],
    [{}, {getName: () => "Other"}, {}, "CONFIG_DEVICE"],
    [{}, {getPort: () => null}, {}, "CONFIG_PORT"],
    [{getName: () => "Other"}, {}, {}, "CONFIG_PORT"],
    [{getOwnerDevice: () => ({getName: () => "Other"})}, {}, {}, "CONFIG_PORT"],
    [{}, {}, {owns: () => false}, "CONFIG_OWNER_CHANGED"],
    [{}, {}, {lease: () => { throw Error("SUPERVISION_LOST"); }}, "SUPERVISION_LOST"],
    [{}, {}, {context: () => "other"}, "LOST_WORKSPACE"]
]) {
    const {log, error} = run(simulation(port, device), "deploy", change);
    assert.equal(error, code);
    assert.deepEqual(log, []);
}
// On a reopened copy it follows the last action reading and precedes diagnosis.
{
    const sim = simulation(), log = [];
    ctx.ipc = sim.ipc;
    ctx.cmClosedContext = () => "bound";
    ctx.cmClosedRecord = (_, key) => log.push(key);
    ctx.cmClosedPersistence = () => { log.push("(persistence)"); return {}; };
    ctx.cmClosedInspection = () => { log.push("(inspection)"); return {}; };
    const r = {role: "reopen", step: "observe", position: plan.actions.length, filename: "copy.pkt", context: "bound"};
    ctx.cmClosedAdvance({files: {}, panel: {count: 0, events: []}}, r);
    assert.deepEqual(log, ["voice-ports", "(persistence)", "(inspection)"]);
    assert.equal(r.step, "diagnose");
    // The deploy session already holds its reading and does not repeat it.
    log.length = 0;
    ctx.cmClosedAdvance({files: {}, panel: {count: 0, events: []}}, {role: "deploy", step: "observe",
        position: plan.actions.length, filename: "result.pkt", context: "bound", memory: {}, physical: {owns: () => true}});
    assert.deepEqual(log, ["(inspection)"]);
}
{
    ctx.CM_PLAN = {...plan, profile: "routing-core"};
    ctx.cmClosedVoicePorts({}, {}, null);
    ctx.CM_PLAN = plan;
}
console.log("voice port checks passed");
