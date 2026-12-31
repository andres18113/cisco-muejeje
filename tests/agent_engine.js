"use strict";

// node tests/agent_engine.js [assembled main.js]
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const dir = path.resolve(__dirname, "../EXTENSION/agent");
const code = process.argv[2] ? fs.readFileSync(process.argv[2], "utf8") :
    ["protocol.js", "main.js"].map(file => fs.readFileSync(path.join(dir, file), "utf8")).join("\n");
const build = "a".repeat(64);

function fixture(withReadback = true) {
    const disk = new Map();
    const dirs = new Set();
    const timers = new Map();
    const f = { disk, effects: 0, reads: 0, now: 1798318300000, answer: 0x10000 };
    let id = 0;
    const refusal = new Error("DUPLICATE_NAME");
    const fm = {
        directoryExists: p => dirs.has(p),
        makeDirectory(p) { dirs.add(p); return true; },
        fileExists: p => disk.has(p),
        getFileSize: p => Buffer.byteLength(disk.get(p)),
        getFileContents: p => disk.get(p),
        getFilesInDirectory(p) {
            const result = [".", ".."];
            for (const key of disk.keys()) {
                if (path.posix.dirname(key) === p) result.push(path.posix.basename(key));
            }
            return result;
        },
        writePlainTextToFile(p, value) {
            if (f.fail && p.includes(f.fail)) return false;
            disk.set(p, value);
            return true;
        }
    };
    const app = {
        getVersion: () => "9.0.1.0858",
        getUserFolder: () => "C:/Users/Test/Cisco Packet Tracer 9.0.1",
        showMessageBox(title, text, detail, icon, buttons, reject, escape) {
            assert.equal(reject, 0x10000);
            assert.equal(escape, reject);
            assert.equal(buttons, 0x14000);
            assert.match([text, detail].join(" "), /device.create/);
            assert.match([text, detail].join(" "), /R1/);
            if (f.confirm) f.confirm();
            return f.answer;
        }
    };
    const context = vm.createContext({
        CM_BUILD: build, Date: { now: () => f.now },
        ipc: { appWindow: () => app, systemFileManager: () => fm },
        cmOperations: () => ({
            "device.create": {
                mutates: true,
                validate: a => Object.keys(a).length === 1 && a.name === "R1",
                refusalCode(error) { return error === refusal ? "DUPLICATE_NAME" : null; },
                run(args, onEnter) {
                    if (f.fault === "early") throw refusal;
                    if (f.fault === "foreign") throw new Error("DUPLICATE_NAME");
                    if (onEnter) onEnter();
                    f.effects++;
                    if (f.fault === "late") throw refusal;
                    if (f.fault) throw Error("private");
                    return {created: true};
                }
            },
            "module.observe": {
                mutates: false,
                validate: () => true,
                refusalCode(error) { return error === refusal ? "UNKNOWN_SLOT_PATH" : null; },
                run() {
                    if (f.fault === "foreign") throw new Error("UNKNOWN_SLOT_PATH");
                    throw refusal;
                }
            },
            "topology.observe": {
                mutates: false,
                validate: a => Object.keys(a).length === 0,
                run() { f.reads++; return f.result || {devices: []}; }
            }
        }),
        setTimeout(callback, delay) { timers.set(++id, {callback, delay}); return id; },
        clearTimeout(key) { timers.delete(key); }
    });
    const stubOperations = context.cmOperations;
    vm.runInContext(code, context);
    context.cmOperations = stubOperations;
    if (withReadback) {
        context._ScriptModule = {getScriptCode(id) {
            assert.equal(id, "main.js");
            return process.argv[2] ? code : [context.CM_BUILD, code].join("\n");
        }};
    }
    f.start = () => {
        context.main();
        assert.equal(timers.size, 1);
        f.meta = [...disk.keys()].filter(x => x.endsWith("/engine.json")).pop();
        assert.match(f.meta, /^C:\/Users\/Test\/AppData\/Local\/packet-tracer-mcp\/agent\/v1\/[0-9a-f]{32}\/engine\.json$/);
        f.session = JSON.parse(disk.get(f.meta)).session;
        f.root = path.posix.dirname(f.meta);
        f.seq = 0;
    };
    f.stop = () => { context.cleanUp(); assert.equal(timers.size, 0); };
    f.step = () => {
        assert.equal(timers.size, 1);
        const [key, timer] = timers.entries().next().value;
        timers.delete(key);
        f.now += timer.delay;
        timer.callback();
    };
    f.put = (name, attrs = {}) => {
        const seq = ++f.seq;
        const msg = Object.assign({v:1,session:f.session,seq,op:seq.toString(16).padStart(32,"0"),
            name,install:name === "device.create" ? "4".repeat(64) : undefined,args:name === "device.create" ? {name:"R1"} : {},deadline_ms:f.now+10000},attrs);
        f.input = path.posix.join(f.root, "in", msg.op + ".json");
        f.marker = f.input.replace("/in/", "/mark/");
        f.out = f.input.replace("/in/", "/out/");
        f.request = JSON.stringify(msg);
        disk.set(f.input, f.request);
    };
    f.send = (name, attrs) => {
        f.put(name, attrs);
        f.step();
        const reply = JSON.parse(disk.get(f.out));
        assert.equal(reply.request, f.request);
        assert.equal(reply.op, reply.end);
        assert.equal(reply.build, context.CM_BUILD);
        assert.equal(reply.session, f.session);
        return reply;
    };
    f.start();
    const hello = f.send("hello");
    assert.equal(hello.started, false);
    assert.equal(hello.value.last_seq, 1);
    return f;
}

{
    const f = fixture();
    const session = f.session;
    f.step();
    assert.equal(f.reads, 0);
    assert.equal(f.send("topology.observe").outcome, "COMPLETED");
    assert.equal(f.reads, 1);
    f.stop();
    assert.equal(JSON.parse(f.disk.get(f.meta)).state, "stopped");
    f.start();
    assert.notEqual(f.session, session);
    f.step();
    assert.equal(f.reads, 1);
}
{
    const f = fixture();
    assert.equal(f.send("device.create").outcome, "REFUSED");
    f.answer = 0x4000;
    assert.equal(f.send("device.create").outcome, "COMPLETED");
    assert.equal(f.effects, 1);
    f.step(); // request removal failed
    f.disk.delete(f.input);
    f.disk.delete(f.out);
    f.disk.delete(f.marker);
    f.disk.set(f.input, f.request);
    f.step();
    assert.equal(f.effects, 1);
    f.put("device.create", {op: JSON.parse(f.request).op});
    f.step();
    assert.equal(f.effects, 1);
}
for (const change of [{session:"b".repeat(32)}, {deadline_ms:1}, {seq:9}, {v:2}, {source:"x"},
    {args:{name:"R1",extra:true}}, {name:"toString"}, {name:"__proto__"}]) {
    const f = fixture();
    f.answer = 0x4000;
    f.put("device.create", change);
    f.step();
    assert.equal(f.effects, 0);
}
for (const action of ["close", "delay", "tamper"]) {
    const f = fixture();
    f.answer = 0x4000;
    f.confirm = () => {
        if (action === "close") f.stop();
        if (action === "delay") f.now += 20000;
        if (action === "tamper") f.disk.set(f.input, "{}");
    };
    f.put("device.create");
    f.step();
    assert.equal(f.effects, 0);
}
for (const fail of ["/out/", "/mark/"]) {
    const f = fixture();
    f.answer = 0x4000;
    f.fail = fail;
    f.put("device.create");
    f.step();
    f.fail = null;
    if (fail === "/mark/") {
        assert.equal(JSON.parse(f.disk.get(f.meta)).state, "blocked");
        assert.equal(f.effects, 0);
        continue;
    }
    f.step();
    f.step();
    assert.equal(f.effects, fail === "/out/" ? 1 : 0);
    if (fail === "/out/") assert.equal(JSON.parse(f.disk.get(f.out)).outcome, "COMPLETED");
}
{
    const f = fixture();
    f.answer = 0x4000;
    f.fault = true;
    assert.equal(f.send("device.create").outcome, "UNKNOWN");
    assert.equal(f.disk.get(f.out).includes("private"), false);
    f.step();
    assert.equal(f.effects, 1);
}
{
    const f = fixture(false);
    f.answer = 0x4000;
    assert.equal(f.send("topology.observe").outcome, "COMPLETED");
    assert.equal(f.send("device.create", {install:undefined}).code, "SOURCE_UNVERIFIED");
    assert.equal(f.effects, 0);
}
{
    const f = fixture();
    f.answer = 0x4000;
    f.confirm = () => f.disk.set(path.posix.join(f.root, "loaded.txt"), "changed");
    assert.equal(f.send("device.create").code, "SOURCE_UNVERIFIED");
    assert.equal(f.effects, 0);
}
{
    const f = fixture();
    f.result = {data: "a".repeat(1048576)};
    assert.equal(f.send("topology.observe").code, "RESULT_TOO_LARGE");
}
{
    const f = fixture();
    const rejected = f.send("module.observe");
    assert.equal(rejected.started, true);
    assert.equal(rejected.outcome, "REFUSED");
    assert.equal(rejected.code, "UNKNOWN_SLOT_PATH");
    f.fault = "foreign";
    assert.equal(f.send("module.observe").code, "HANDLER_FAILED");
    assert.equal(f.send("topology.observe").outcome, "COMPLETED");
}
{
    // A typed precondition failed inside the handler before its first native mutation.
    const f = fixture();
    f.answer = 0x4000;
    f.fault = "early";
    const rejected = f.send("device.create");
    assert.equal(rejected.started, true);
    assert.equal(rejected.outcome, "REFUSED");
    assert.equal(rejected.code, "DUPLICATE_NAME");
    assert.equal(rejected.value, null);
    assert.equal(f.effects, 0);
    f.fault = null;
    assert.equal(f.send("device.create").outcome, "COMPLETED");
    assert.equal(f.effects, 1);
}
for (const fault of ["late", "foreign"]) {
    // A matching error string cannot establish provenance or absence of effects.
    const f = fixture();
    f.answer = 0x4000;
    f.fault = fault;
    const unknown = f.send("device.create");
    assert.equal(unknown.outcome, "UNKNOWN");
    assert.equal(unknown.started, true);
    assert.equal(unknown.code, "HANDLER_FAILED");
    f.fault = null;
    assert.equal(f.send("device.create").outcome, "REFUSED");
    assert.equal(f.effects, fault === "late" ? 1 : 0);
}
console.log("Agent lifecycle, admission, replay, expiry and failure tests passed");

{
    const messages = [];
    const context = vm.createContext({
        CM_BUILD: build, dprint: text => messages.push(text),
        ipc: {
            appWindow: () => ({getUserFolder: () => "C:/Users/Test", getVersion: () => "9.0.1"}),
            systemFileManager: () => ({})
        }
    });
    vm.runInContext(code, context);
    context.main();
    assert.equal(context.cmAgent, null);
    assert.deepEqual(messages, ["Agent startup failed at VERSION."]);
}

{
    const f = fixture(false);
    const pin = "4".repeat(64);
    f.answer = 0x10000;
    assert.equal(f.send("device.create", {install:pin}).code, "NOT_AUTHORIZED");
    assert.equal(f.effects, 0);
    f.answer = 0x4000;
    assert.equal(f.send("device.create", {install:pin}).outcome, "COMPLETED");
    assert.equal(f.effects, 1);
}
{
    const f = fixture();
    f.answer = 0x4000;
    f.disk.set(path.posix.join(f.root, "loaded.txt"), "changed");
    assert.equal(f.send("device.create", {install:"4".repeat(64)}).code, "SOURCE_UNVERIFIED");
    assert.equal(f.effects, 0);
}

{
    const f = fixture();
    f.answer = 0x4000;
    assert.equal(f.send("device.create", {install:undefined}).code, "SOURCE_UNVERIFIED");
    assert.equal(f.effects, 0);
}

{
    const f = fixture();
    f.answer = 0x4000;
    f.fail = "engine.json";
    f.put("device.create");
    f.step();
    assert.equal(f.effects, 1);
    assert.equal(JSON.parse(f.disk.get(f.out)).outcome, "COMPLETED");
}

// Bursts only follow a published receipt. Idle polling stays bounded.
{
    const f = fixture();
    function next() {
        const before = f.now;
        f.step();
        return f.now - before;
    }
    assert.deepEqual(Array.from({length: 5}, next), [12, 24, 48, 96, 100]);
    assert.equal(f.send("topology.observe").outcome, "COMPLETED");
    assert.equal(next(), 12);
    assert.equal(next(), 24);
    assert.equal(f.reads, 1);
    f.stop();
}
