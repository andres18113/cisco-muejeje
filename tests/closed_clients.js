// Real client gate and runner on the frozen plan with a synthetic DHCP server.
// The server picks an address when it offers and records it when the exchange
// ends. Overlapping exchanges can therefore share one address. This reproduces
// the measured symptom only. It is not evidence of how Packet Tracer works.
"use strict";
const fs = require("node:fs"), vm = require("node:vm"), assert = require("node:assert/strict");
const plan = JSON.parse(fs.readFileSync(0, "utf8"));
const source = fs.readFileSync("EXTENSION/deployment/clients.js", "ascii");
assert.doesNotMatch(source, /enterCommand|setDhcp|setPower|setIp|createLink|setTimeout|eval\(|new Function|getMacAddress/);
const phones = new Set(plan.devices.filter(d => d.model === "7960").map(d => d.name));
const behind = new Set(plan.links.filter(e => phones.has(e.a) && e.pa === "PC").map(e => e.b));
assert.equal(behind.size, 2);
const ends = plan.actions.filter(a => /^set_endpoint_/.test(a.kind));
const steps = [...ends.filter(a => !behind.has(a.name)), ...ends.filter(a => behind.has(a.name))];
const starts = steps.filter(a => a.kind === "set_endpoint_dhcp");
// Within client networks the plan assigns only the gateways, so the pool range
// check also keeps every other planned address out of a lease.
const own = new Set(starts.map(a => a.network.slice(0, -1)));
assert.deepEqual([...new Set([...plan.actions, ...plan.verification.l3].map(a => a.address)
    .filter(ip => ip && own.has(ip.slice(0, ip.lastIndexOf(".") + 1))).map(ip => ip.split(".")[3]))], ["1"]);

function world(rate, options = {}) {
    let now = 1000000;
    const sim = () => Math.floor((now - 1000000) * rate), net = new Map(), bound = {}, exchanges = [], reads = [];
    const length = options.lease === undefined ? 1000 : options.lease;
    let cabled = null;
    function settle() {
        const t = sim();
        for (const x of exchanges) {
            if (x.dead) continue;
            const from = Math.max(x.at, options.forwarding || 0, behind.has(x.a.name) ? cabled + (options.uplink || 0) : 0);
            if (!x.offer && t >= from) {
                if (options.silent && options.silent(x.a)) {
                    if (t >= x.at + 20000 && !options.endless) { x.d.ip = "169.254.1." + x.n; x.dead = true; }
                    continue;
                }
                const used = bound[x.a.network] = bound[x.a.network] || new Set();
                let host = 20;
                while (used.has(host)) host++;
                x.offer = host;
                x.done = from + length;
            }
            if (x.offer && t >= x.done) {
                bound[x.a.network].add(x.offer);
                x.d.ip = x.a.gateway.slice(0, -1) + x.offer;
                x.dead = true;
            }
        }
    }
    for (const m of plan.devices) {
        const d = {ip: "0.0.0.0", dhcp: false, getName: () => m.name, getModel: () => m.model};
        const p = {getName: () => "FastEthernet0", getOwnerDevice: () => d, isDhcpClientOn: () => d.dhcp,
            getIpAddress: () => { settle(); return d.ip; }};
        d.getPort = name => name === "FastEthernet0" ? p : null;
        net.set(m.name, d);
    }
    const enable = a => {
        const d = net.get(a.name);
        assert.equal(d.dhcp, false);
        d.dhcp = true;
        if (behind.has(a.name) && cabled === null) cabled = sim();
        exchanges.push({a, d, at: sim(), n: exchanges.length + 2});
    };
    const ipc = {network: () => ({getDevice: n => { reads.push([n, exchanges.at(-1).a.name]); return net.get(n); }}),
        simulation: () => ({getCurrentSimTime: options.clock || sim, isSimulationMode: () => false})};
    return {ipc, net, exchanges, enable, sim, settle, reads, owns: (n, d) => net.get(n) === d,
        advance: ms => { now += ms; }, now: () => now};
}
function deploy(rate, options = {}) {
    const w = world(rate, options), records = [], applied = [];
    const ctx = vm.createContext({CM_PLAN: plan, Date: {now: w.now}}, {codeGeneration: {strings: false, wasm: false}});
    for (const file of ["session", "settle", "clients", "runner"]) {
        vm.runInContext(fs.readFileSync("EXTENSION/deployment/" + file + ".js", "ascii"), ctx);
    }
    ctx.ipc = w.ipc;
    ctx.cmClosedLease = () => { if (options.supervise) options.supervise(w); };
    ctx.cmClosedContext = () => "bound";
    ctx.cmClosedRecord = (_, key, body) => records.push([key, JSON.parse(JSON.stringify(body))]);
    ctx.cmClosedPersistence = () => ({names: () => []});
    ctx.cmClosedSettle = () => ({poll: () => ({code: "OBSERVED"})});
    ctx.cmClosedVoicePorts = () => {};
    const r = {step: "apply", position: 0, seq: 0, role: "deploy", filename: "", context: "bound", steps,
        cabled: true, physical: {owns: w.owns}, config: {
            observe: () => assert.fail("an interface reading must not hold a client"),
            apply: a => {
                applied.push(a.name);
                if (a.kind === "set_endpoint_dhcp") w.enable(a);
                return {done: true, code: "ACCEPTED"};
            }}};
    let error = null, guard = 0;
    try {
        while (r.step === "apply" && r.settled !== "settle-after") {
            assert.ok(++guard < 50000);
            if (options.tick) options.tick(w);
            w.advance(ctx.cmClosedAdvance({files: {}, panel: {count: 0, events: []}}, r));
        }
    } catch (e) {
        if (!/^[A-Z_]+$/.test(e.message)) throw e;
        error = e.message;
    }
    w.settle();
    const clients = records.filter(([k]) => /^client-/.test(k));
    return {w, records, clients, applied, error, real: w.now() - 1000000,
        ready: records.find(([k]) => k === "network-ready"),
        ips: starts.map(a => (w.net.get(a.name) || {}).ip)};
}
const duplicates = ips => ips.length - new Set(ips).size;

if (process.argv.includes("--times")) {
    for (const rate of [0.15, 0.21, 0.35, 0.5]) for (const lease of [100, 500, 1000, 2000]) {
        const d = deploy(rate, {lease, uplink: 32000}), last = d.clients.length;
        console.log(rate, lease, d.error || "ok", last, Math.round(d.real / 1000) + " s", Math.round(d.real * 1.7 / 1000) + " MiB");
    }
    process.exit(0);
}
// One real second between starts overlaps on a slow simulator, not on a fast one.
for (const [rate, overlap] of [[0.2, true], [5, false]]) {
    const w = world(rate);
    for (const a of starts) { w.enable(a); w.advance(1000); w.settle(); }
    w.advance(60000 / rate);
    w.settle();
    assert.equal(duplicates(starts.map(a => w.net.get(a.name).ip)) > 0, overlap);
}
// The gate never overlaps, at several simulator speeds and with late forwarding.
for (const [rate, lease] of [[0.21, 300], [0.35, 1000], [1, 3000]]) {
    const d = deploy(rate, {lease, forwarding: 40000, uplink: 32000});
    assert.equal(d.error, null);
    assert.equal(duplicates(d.ips), 0);
    assert.equal(d.w.exchanges.length, 107);
    assert.deepEqual(d.applied, steps.map(a => a.name));
    assert.equal(d.ready[1].code, "NETWORK_QUIET");
    assert.ok(d.clients.every(([, c], n) => c.code === "LEASED" && c.held === n + 1 &&
        c.sim_ms >= lease + 500 && c.polls >= 2 && c.verified === false));
    assert.deepEqual(d.clients.map(([k]) => k), starts.map(a => "client-" + steps.indexOf(a)));
    const at = d.w.exchanges.map(x => x.at);
    assert.ok(at[0] >= 50000 && at.every((t, n) => !n || t - at[n - 1] >= lease + 500));
    // Only the pending client is ever read, about twice each real second.
    assert.ok(d.w.reads.length && d.w.reads.every(([read, pending]) => read === pending));
    assert.ok(d.w.reads.length <= d.real / 500);
    assert.doesNotMatch(JSON.stringify([d.ready, d.clients]), /\d+\.\d+\.\d+\.\d+|FastEthernet/);
}
// A slow clock ends the first wait after six minutes, or stops before any start.
{
    const d = deploy(0.1, {lease: 0});
    assert.equal(d.ready[1].code, "TIMEOUT");
    assert.ok(d.ready[1].elapsed_ms >= 360000 && d.ready[1].elapsed_ms < 362000);
}
// A client that gave up is recorded and never started again.
{
    const d = deploy(0.5, {silent: a => a === starts[9]});
    assert.equal(d.error, null);
    assert.deepEqual(d.clients.filter(([, c]) => c.code !== "LEASED").map(([, c]) => [c.id, c.code]), [[starts[9].id, "NO_LEASE"]]);
    assert.equal(d.clients.at(-1)[1].held, 106);
    assert.equal(d.w.exchanges.length, 107);
}
// Both clients behind phones share one allowance and never stop the run.
for (const rate of [0.15, 0.21, 0.5]) {
    const d = deploy(rate, {lease: 0, silent: a => behind.has(a.name), endless: true});
    assert.equal(d.error, null);
    const late = d.clients.slice(-2).map(([, c]) => c);
    assert.deepEqual(late.map(c => [c.code, c.held]), [["PENDING", 105], ["PENDING", 105]]);
    const spent = late[0].elapsed_ms + late[1].elapsed_ms;
    assert.ok(spent <= 202000 && spent >= Math.min(200000, 40000 / rate) - 1000, String(spent));
    assert.equal(d.w.exchanges.length, 107);
}
const pick = (n, change) => ({tick: w => { const x = w.exchanges[n]; if (x && x.dead) change(x, w); }});
for (const [options, code, n] of [
    [{silent: () => true}, "CLIENT_PATH", 1],
    [{silent: a => a === starts[9], endless: true}, "CLIENT_UNSETTLED", 10],
    [{lease: 5000}, "CLIENT_BUDGET", null],
    [{clock: () => 5}, "CLIENT_CLOCK_SLOW", 0],
    [{clock: () => null}, "CLIENT_CLOCK", 0],
    [{clock: () => { throw Error("private"); }}, "CLIENT_IPC", 0],
    [{tick: w => { const x = w.exchanges[5]; if (x) x.d.dhcp = false; }}, "CLIENT_MODE", 6],
    [pick(5, (x, w) => { x.d.ip = w.exchanges[0].d.ip; }), "CLIENT_LEASE_DUPLICATE", 6],
    [pick(5, x => { x.d.ip = x.a.gateway.slice(0, -1) + "1"; }), "CLIENT_LEASE_INVALID", 6],
    [pick(5, x => { x.d.ip = "10.9.9.9"; }), "CLIENT_LEASE_INVALID", 6],
    [{tick: w => { const x = w.exchanges[5]; if (x) w.net.set(x.a.name, {...x.d, getModel: () => "Other"}); }}, "CLIENT_OWNER_CHANGED", 6],
    [{tick: w => { const x = w.exchanges[5]; if (x) w.net.delete(x.a.name); }}, "CLIENT_OWNER_CHANGED", 6],
    [{supervise: w => { if (w.exchanges.length === 3) throw Error("SUPERVISION_LOST"); }}, "SUPERVISION_LOST", 3]
]) {
    const d = deploy(0.5, options);
    assert.equal(d.error, code);
    if (n !== null) assert.equal(d.w.exchanges.length, n, code);
    assert.ok(d.real <= 902000);
}
// An address that keeps changing never counts as two matching readings.
{
    const d = deploy(0.5, pick(5, (x, w) => { x.d.ip = x.a.gateway.slice(0, -1) + (100 + Math.floor(w.now() / 500) % 2); }));
    assert.equal(d.error, "CLIENT_UNSETTLED");
}
// Supervision lost during a completed reading must leave no record of it.
{
    let lost = false, wrapped = false;
    const d = deploy(0.5, {tick: w => {
        if (wrapped) return;
        wrapped = true;
        const read = w.ipc.simulation;
        w.ipc.simulation = () => { if (w.sim() >= 50000) lost = true; return read(); };
    }, supervise: () => { if (lost) throw Error("SUPERVISION_LOST"); }});
    assert.equal(d.error, "SUPERVISION_LOST");
    assert.equal(d.ready, undefined);
}
console.log("client start checks passed");
