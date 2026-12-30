// Isolated event loop and bounded file model. No Packet Tracer or live paths.
"use strict";
const fs = require("node:fs"), assert = require("node:assert/strict"), vm = require("node:vm");
const {simulation} = require("./closed_physical.js");
const script = fs.readFileSync(process.argv[2], "ascii");
function fixture() {
    const files = new Map(), dirs = new Set(), saves = [], timers = [];
    let now = 12345000, name = "", opens = 0;
    const sandbox = vm.createContext({
        Date: {now: () => now}, setTimeout: callback => timers.push(callback), clearTimeout: () => {},
        webViewManager: {createWebView: () => ({show() {}, getWebViewId: () => 9}),
            getWebView: () => true, closeWebView() {}}
    }, {codeGeneration: {strings: false, wasm: false}});
    vm.runInContext(script, sandbox, {timeout: 1000});
    const host = simulation(sandbox.CM_PLAN);
    const {app, net, ws, ipc} = host;
    const id = n => () => "{12345678-0aaa-0bbb-0ccc-00000000000" + n + "}";
    ws.getObjectUuid = id(1);
    const space = {getObjectUuid: id(2), getLogicalWorkspace: () => ws};
    const doc = {getObjectUuid: id(3), getMainNetwork: () => net, getWorkspace: () => space,
        getSavedFilename: () => name, isActivityFile: () => false};
    const base = "C:/Users/Example/AppData/Local/packet-tracer-mcp/agent/trials/" + sandbox.CM_TRIAL;
    dirs.add(base);
    Object.assign(app, {
        getActiveWorkspace: () => space, getUserFolder: () => "C:/Users/Example",
        getSessionId: () => "isolated", getActiveFile: () => doc,
        fileSaveAsAsync(path) { saves.push(path); name = path; files.set(path, "project"); },
        fileOpen(path) {
            opens++;
            name = path;
            const state = simulation(sandbox.CM_PLAN);
            for (const d of sandbox.CM_PLAN.devices) state.api.create(d);
            for (const m of sandbox.CM_PLAN.modules) {
                state.api.install(m);
                state.net.getDevice(m.name).finish();
            }
            host.devices.push(...state.devices);
        }
    });
    ipc.systemFileManager = () => ({
        getFileContents: p => files.get(p), fileExists: p => files.has(p),
        directoryExists: p => dirs.has(p), getFileSize: p => files.get(p).length,
        makeDirectory(p) { if (dirs.has(p)) return false; dirs.add(p); return true; },
        writePlainTextToFile(p, s) { files.set(p, s); return true; }
    });
    sandbox.ipc = ipc;
    sandbox.main();
    const a = sandbox.cmAgent;
    assert.ok(a);
    const path = file => a.dir + "/" + file;
    const ticket = {issued:now, trial:sandbox.CM_TRIAL, session:a.session,
        build:sandbox.CM_BUILD, role:"deploy"};
    function step() {
        const callback = timers.shift();
        assert.ok(callback);
        callback();
        host.devices.forEach(d => d.finish());
        now += 100;
    }
    function run(change = {}) {
        files.set(path("permit.json"), JSON.stringify({...ticket, ...change}));
        for (let i = 0; i < 300 && !a.finished; ++i) step();
        assert.equal(a.finished, true);
        const size = host.writes.length;
        for (let i = 0; i < 3 && timers.length; ++i) step();
        assert.equal(host.writes.length, size);
        a.files.writePlainTextToFile = (p, s) => { files.set(p, s); return true; };
        sandbox.cleanUp();
        if (timers.length) step();
        assert.equal(timers.length, 0);
        assert.equal(JSON.parse(files.get(path("engine.json"))).state, "stopped");
        return JSON.parse(files.get(path("failure.json")) || files.get(path("result.json")));
    }
    files.set(path("watch-" + Math.floor(now / 10000) + ".txt"), a.session);
    return {a, ws, net, ipc, files, app, doc, dirs, base, saves, run, path, host, step,
        opens: () => opens, setName: x => { name = x; }};
}
{
    const f = fixture();
    f.step();
    assert.equal(f.host.writes.length, 0);
    const result = f.run();
    assert.equal(result.attempts, 17);
    assert.equal(result.verified, false);
    assert.equal(f.host.writes.length, 16);
    assert.deepEqual(f.saves, [f.base + "/result.pkt"]);
}
{
    const f = fixture();
    f.files.set(f.base + "/copy.pkt", "project");
    assert.equal(f.run({role:"reopen"}).attempts, 1);
    assert.equal(f.opens(), 1);
    assert.equal(f.host.writes.length + f.saves.length, 0);
}
for (const change of [{role:"control"}, {session:"other"}, {issued:1}, {issued:12345001},
    {trial:null}, {target:"arbitrary"}, {build:"wrong"}]) {
    const f = fixture();
    assert.ok(f.run(change).code);
    assert.equal(f.host.writes.length + f.saves.length + f.opens(), 0);
}
for (const block of [
    f => f.setName("saved.pkt"), f => { f.doc.isActivityFile = () => true; },
    f => f.dirs.add(f.base + "/deploy.claim"), f => { f.net.getDeviceCount = () => 1; },
    f => f.files.set(f.path("cancel"), ""), f => f.files.set(f.base + "/result.pkt", "old"),
    f => { f.net.getLinkCount = () => 1; }, f => f.files.delete(f.path("watch-1234.txt"))
]) {
    const f = fixture();
    block(f);
    assert.ok(f.run().code);
    assert.equal(f.host.writes.length + f.saves.length, 0);
}
{
    const f = fixture();
    f.app.fileSaveAsAsync = path => { f.saves.push(path); throw Error("after dispatch"); };
    assert.ok(f.run().code);
    assert.equal(f.saves.length, 1);
}
{
    const f = fixture(), add = f.ws.addDevice;
    f.ws.addDevice = (...args) => {
        if (f.host.writes.length) throw Error("uncertain");
        return add(...args);
    };
    assert.ok(f.run().code);
    assert.equal(f.host.writes.length, 1);
    assert.deepEqual(f.saves, [f.base + "/partial.pkt"]);
}
{
    const f = fixture(), add = f.ws.addDevice;
    f.ws.addDevice = (...args) => {
        f.files.set(f.path("cancel"), "");
        return add(...args);
    };
    assert.equal(f.run().code, "SUPERVISION_LOST");
    assert.equal(f.host.writes.length, 1);
    assert.equal(f.saves.length, 0);
}

{
    const f = fixture(), add = f.ws.addDevice;
    f.ws.addDevice = (...args) => {
        f.setName("unrelated.pkt");
        return add(...args);
    };
    assert.ok(f.run().code);
    assert.equal(f.files.has(f.path("after-failure.json")), false);
    assert.equal(f.saves.length, 0);
}

for (const limit of [1, 5]) {
    const f = fixture(), io = f.ipc.systemFileManager();
    let drops = 0;
    f.ipc.systemFileManager = () => io;
    const write = io.writePlainTextToFile;
    f.a.files.writePlainTextToFile = (path, text) => {
        if (path.endsWith("/engine.json") && ++drops <= limit) return false;
        return write(path, text);
    };
    const result = f.run();
    if (limit === 1) assert.equal(result.attempts, 17);
    else assert.equal(result.code, "ENGINE_UNAVAILABLE");
}

{
    const f = fixture(), add = f.ws.addDevice;
    f.ws.addDevice = (...args) => {
        if (args[1] === "Motion Detector") {
            assert.equal(args[0], 28);
            return "";
        }
        return add(...args);
    };
    assert.equal(f.run().code, "ADD_EMPTY_UNCHANGED");
    const prior = JSON.parse(f.files.get(f.path("creation-evidence.json")));
    assert.equal(prior.input_type, 28);
    assert.equal(prior.observed_type, null);
    assert.equal(prior.before, prior.after);
    assert.equal(f.host.writes.length, 2);
    assert.deepEqual(f.saves, [f.base + "/partial.pkt"]);
}
