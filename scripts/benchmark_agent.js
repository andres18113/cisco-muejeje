"use strict";

// Run the actual bundle against a simulated PT scheduler and logical workspace.
// All simulated I/O stays in RAM, including acknowledgments and human choices.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { performance } = require("node:perf_hooks");

const source = fs.readFileSync(process.argv[2], "utf8");
const [sequences, samples, seed] = process.argv.slice(3).map(Number);

function generator(start) {
    let state = start;
    return () => {
        state = (Math.imul(1664525, state) + 1013904223) >>> 0;
        return state / 4294967296;
    };
}

let nextId = 0;
function uuid() {
    const id = "{12345678-1234-5678-90ab-" + String(++nextId).padStart(12, "0") + "}";
    return () => id;
}

function device(name, index) {
    return {
        getObjectUuid: uuid(), getName: () => name, setName: n => { name = n; },
        getModel: () => "2911", getType: () => 0,
        getSerialNumber: () => "lab-" + index, getXCoordinate: () => 100 + index * 40, getYCoordinate: () => 80,
        getPortCount: () => 2,
        getPortAt: n => ({getName: () => "GigabitEthernet0/" + n})
    };
}

const files = new Map();
const directories = new Set();
const devices = [];
let now = 1800000000000;
let callback, root, current, reply, meta, session;
let sequence = 0, operation = 0, effects = 0;
let reject = false, dropped = 0;
const fileApi = {
    directoryExists: key => directories.has(key),
    makeDirectory(key) { directories.add(key); return true; },
    fileExists: key => files.has(key),
    getFileContents: key => files.get(key),
    getFileSize: key => Buffer.byteLength(files.get(key)),
    writePlainTextToFile(key, bytes) {
        if (key.endsWith("/engine.json")) meta = JSON.parse(bytes);
        if (dropped && key === reply) { dropped--; return false; }
        files.set(key, bytes);
        return true;
    },
    getFilesInDirectory(key) {
        const prefix = key + "/";
        return [...files.keys()].filter(k => k.startsWith(prefix)).map(k => k.slice(prefix.length));
    }
};
const net = {
    getDeviceAt: n => devices[n],
    getDeviceCount: () => devices.length,
    getLinkCount: () => 0,
    getDevice: name => devices.find(d => d.getName() === name) || null
};
const workspace = {
    addDevice() {
        const claim = JSON.parse(files.get(current.replace("/in/", "/mark/")));
        assert.equal(claim.op, JSON.parse(files.get(current)).op);
        effects++;
        devices.push(device("Router0", devices.length));
        return "Router0";
    }
};
const active = {getLogicalWorkspace: () => workspace};
const file = {getWorkspace: () => active, isActivityFile: () => false,
    getSavedFilename: () => "", getMainNetwork: () => net};
for (const item of [file, net, active, workspace]) item.getObjectUuid = uuid();
const app = {
    getActiveFile: () => file, getSessionId: () => "bench",
    getVersion: () => "9.0.1.0858",
    getUserFolder: () => "C:/Users/Offline/Cisco Packet Tracer 9.0.1",
    getActiveWorkspace: () => active,
    showMessageBox: () => reject ? 0x10000 : 0x4000
};
const engine = vm.createContext({
    Math: Object.assign(Object.create(Math), {random: generator(seed)}),
    Date: {now: () => now},
    setTimeout(fn) { callback = fn; return 1; },
    clearTimeout() { callback = null; },
    ipc: {
        network: () => net,
        appWindow: () => app,
        systemFileManager: () => fileApi,
        hardwareFactory: () => ({devices: () => ({getDescriptor: () => device("model", 0)})})
    },
    _ScriptModule: {getScriptCode: () => source}
});
vm.runInContext(source, engine);

function tick() {
    assert.equal(typeof callback, "function");
    now += 100;
    const run = callback;
    callback = null;
    run();
}

function publish(name, args, expired = false) {
    const op = (++operation).toString(16).padStart(32, "0");
    current = [root, "in", op + ".json"].join("/");
    reply = [root, "out", op + ".json"].join("/");
    files.set(current, JSON.stringify({
        v: 1, session, op, seq: ++sequence, name, args,
        install: name === "device.create" ? "4".repeat(64) : undefined,
        deadline_ms: expired ? now - 1 : now + 5000
    }));
}

function check(outcome) {
    const receipt = JSON.parse(files.get(reply));
    assert.equal(receipt.outcome, outcome);
    assert.equal(receipt.request, files.get(current));
    assert.equal(receipt.seq, sequence);
    return receipt.value;
}

function retire() {
    files.delete(current);
    files.delete(current.replace("/in/", "/mark/"));
    files.delete(reply);
}

function reset() {
    if (session) engine.cleanUp();
    const old = session;
    files.clear();
    directories.clear();
    engine.main();
    assert.equal(meta.state, "ready");
    session = meta.session;
    assert.notEqual(session, old);
    root = ["C:/Users/Offline/AppData/Local/packet-tracer-mcp/agent/v1", session].join("/");
    sequence = 0;
    publish("hello", {});
    tick();
    check("COMPLETED");
    retire();
}

function profile(size) {
    reset();
    devices.length = 0;
    for (let n = 0; n < size; n++) devices.push(device("R" + n, n));
    const times = [];
    for (let n = -20; n < samples; n++) {
        publish("topology.observe", {});
        const start = performance.now();
        tick();
        const elapsed = performance.now() - start;
        assert.equal(check("COMPLETED").devices.length, size);
        retire();
        if (n >= 0) times.push(elapsed);
    }
    times.sort((a, b) => a - b);
    const quantile = p => times[Math.ceil(samples * p / 100) - 1];
    return {p50:quantile(50), p95:quantile(95), p99:quantile(99)};
}

const handler_ms = {};
for (const count of [0, 10, 41]) handler_ms[count] = profile(count);
devices.length = 0;
reset();
const random = generator(seed);
const cases = {cleanup:0, restart:0, lost:0, expired:0, decline:0, retained:0};
const names = Object.keys(cases);
for (let n = 0; n < sequences; n++) {
    if (sequence >= 9999) reset();
    const kind = names[Math.floor(random() * names.length)];
    cases[kind]++;
    const prior = effects;
    reject = kind === "decline";
    const allowed = !reject && kind !== "expired";
    dropped = kind === "lost" ? 1 : 0;
    publish("device.create", {name:"R1", model:"2911", type:0, x:100, y:80}, kind === "expired");
    tick();
    if (kind === "lost") {
        assert.ok(!files.has(reply));
        tick();
    }
    check(allowed ? "COMPLETED" : "REFUSED");
    const input = current, body = files.get(input);
    // Even if the simulated native effect itself is undone, replay must be impossible.
    devices.length = 0;
    if (kind === "cleanup" || kind === "restart") {
        retire();
        if (kind === "restart") reset();
        files.set(input, body);
    }
    const repeats = 1 + Math.floor(random() * 3);
    for (let i = 0; i < repeats; i++) tick();
    assert.equal(effects - prior, allowed ? 1 : 0, "Effect mismatch on " + kind + " at " + n);
    files.delete(input);
    retire();
    // The test removes the device outside the engine to expose any replay.
    // Discard that lab only after the retained-input check completes.
    if (allowed) reset();
}
engine.cleanUp();
assert.equal(callback, null);
console.log(JSON.stringify({mode:"OFFLINE_NODE_VM", build:engine.CM_BUILD, cases, effects,
    sequences, samples, seed, handler_ms, node:process.version,
    scope:"Simulated IPC and files. Handler tick only. Excludes poll waits, host I/O and real PT."}));
