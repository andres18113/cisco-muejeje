// Isolated event loop and bounded file model. No Packet Tracer or live paths.
"use strict";
const fs = require("node:fs"), assert = require("node:assert/strict"), vm = require("node:vm");
const {simulation} = require("./closed_physical.js");
function fixture(script = fs.readFileSync(process.argv[2], "ascii"), epoch=12345000) {
    const files = new Map(), dirs = new Set(), saves = [], timers = [];
    let now = epoch, name = "", opens = 0;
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
    return {sandbox, a, ws, net, ipc, files, app, doc, dirs, base, saves, run, path, host, step,
        plan: sandbox.CM_PLAN, build: sandbox.CM_BUILD, trial: sandbox.CM_TRIAL,
        opens: () => opens, setName: x => { name = x; }};
}
module.exports = {fixture};
