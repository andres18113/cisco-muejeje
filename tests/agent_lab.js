// An independent inventory and effect trace exercise the real registry.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const scope = vm.createContext({CM_BUILD: "a".repeat(64)}, {codeGeneration: {strings: false, wasm: false}});
const files = process.argv.length > 2 ? process.argv.slice(2) :
    ["lab.js", "operations.js", "ios.js", "services.js", "scale.js", "protocol.js", "main.js"].map(name => path.join(__dirname, "../EXTENSION/agent", name));
for (const file of files) vm.runInContext(fs.readFileSync(file, "utf8"), scope);
const a = {name: "__proto__", type: 8, model: "PC-PT", x: 0, y: 25};
const b = {...a, name: 'Lab "東京"', x: 120};
const edge = {device_a: a.name, device_b: b.name, port_a: "Eth0", port_b: "Eth1", cable: 8100};
const remove = {name: a.name};

// Underlying objects have stable UUIDs. Every accessor produces a new view.
// An operation may lose its views even when all objects still exist.
function lifetime() {
    let epoch = 0, endpoints = 0, stale = 0, next = 0;
    const ids = new WeakMap();
    const uuid = value => {
        if (!ids.has(value)) ids.set(value, "{c1000000-0000-0000-0000-" + String(++next).padStart(12, "0") + "}");
        return ids.get(value);
    };
    function wrap(value) {
        if (!value || typeof value !== "object") return value;
        const issued = epoch, ports = endpoints;
        const root = !!value.hardwareFactory;
        return new Proxy(value, {
            get(obj, field) {
                if (!root && (issued !== epoch || (obj.getOwnerDevice && ports !== endpoints))) {
                    stale++;
                    throw Error("revoked wrapper");
                }
                if (field === "getObjectUuid" && !(field in obj)) return () => uuid(obj);
                const item = obj[field];
                return typeof item === "function" ? (...args) => wrap(item.apply(obj, args)) : item;
            }
        });
    }
    return {wrap, uuid, next: () => ++epoch, revokePorts: () => ++endpoints, stale: () => stale};
}

function mock(wrap = lifetime().wrap) {
    const devices = [], links = [], trace = [];
    const getDevice = name => devices.find(d => d.name === name);
    let serial = 0;
    function device(name, x) {
        const d = {
            name, x, serial: "serial-" + ++serial, ports: [],
            getType: () => 8, getModel: () => "PC-PT",
            getXCoordinate: () => d.x, getYCoordinate: () => 25,
            getName: () => d.name, getSerialNumber: () => d.serial,
            setName: next => { trace.push("rename"); d.name = next; },
            getPortCount: () => d.ports.length, getPortAt: i => d.ports[i],
            getPort: p => d.ports.find(port => port.getName() === p)
        };
        for (const id of ["Eth0", "Eth1"]) {
            const p = {link: null, getLink: () => p.link, getOwnerDevice: () => d, getName: () => id};
            d.ports.push(p);
        }
        return d;
    }
    const net = {
        getDevice, getDeviceAt: i => devices[i], getDeviceCount: () => devices.length,
        getLinkAt: i => links[i], getLinkCount: () => links.length
    };
    const logical = {
        addDevice(t, model, x) {
            trace.push("add");
            const next = device("new", x);
            next.getType = () => t;
            next.getModel = () => model;
            devices.push(next);
            return "new";
        },
        removeDevice(name) {
            trace.push("remove");
            devices.splice(devices.indexOf(getDevice(name)), 1);
            return true;
        },
        createLink(da, pa, db, pb, type) {
            trace.push("connect");
            const p = getDevice(da).getPort(pa), q = getDevice(db).getPort(pb);
            p.link = q.link = {getPort1: () => p, getPort2: () => q, getConnectionType: () => type};
            links.push(p.link);
            return true;
        },
        deleteLink(name, port) {
            trace.push("disconnect");
            const link = getDevice(name).getPort(port).link;
            link.getPort1().link = link.getPort2().link = null;
            links.splice(links.indexOf(link), 1);
            return true;
        }
    };
    const workspace = {getLogicalWorkspace: () => logical};
    const file = {
        getSavedFilename: () => "", isActivityFile: () => false,
        getMainNetwork: () => net, getWorkspace: () => workspace
    };
    const app = {
        getVersion: () => "9.0.1.0858",
        getActiveFile: () => file, getSessionId: () => "PT-session", getActiveWorkspace: () => workspace
    };
    const ipc = {
        network: () => net, appWindow: () => app,
        hardwareFactory: () => ({devices: () => ({
            getDescriptor: () => ({getType: () => 8, getModel: () => "PC-PT"})
        })})
    };
    let api;
    const lab = scope.cmLab;
    scope.cmLab = (binding, methods) => {
        api = methods;
        return lab(binding, methods);
    };
    const ops = scope.cmOperations(wrap(ipc));
    scope.cmLab = lab;
    const op = name => ops["lab." + name];
    function run(name, args = {}) {
        const call = op(name);
        assert(call, "missing lab." + name);
        assert(call.validate(args));
        return JSON.parse(JSON.stringify(call.run(args)));
    }
    function refuse(name, args, code) {
        const before = trace.slice();
        let starts = 0;
        assert.throws(() => op(name).run(args, () => ++starts), e => op(name).refusalCode(e) === code);
        assert.equal(starts, 0);
        assert.deepEqual(trace, before);
    }
    return {ops, app, ipc, file, workspace, logical, net, devices, links, device, trace, op, run, refuse, api};
}

{
    const {run, refuse, trace, devices, links, op} = mock();
    assert.deepEqual(run("observe"), {state: "EMPTY", code: "OK", devices: [], links: []});
    for (const [name, args] of Object.entries({observe: {}, create: a, delete: remove, connect: edge, disconnect: edge})) {
        assert.equal(op(name).mutates, name !== "observe");
        assert.equal(op(name).validate({...args, source: "unknown"}), false);
        assert.equal(op(name).validate(null), false);
    }
    for (const cable of [8107, 8109, 8112, 8115, "8100", 8100.5]) {
        assert(!op("connect").validate({...edge, cable}));
        assert(!op("disconnect").validate({...edge, cable}));
    }
    refuse("delete", remove, "LAB_NOT_OWNED");
    assert.deepEqual(run("create", a), {created: true, name: a.name, type: a.type, model: a.model});
    refuse("create", a, "DUPLICATE_NAME");
    run("create", b);
    refuse("connect", {...edge, device_b: a.name}, "LAB_LINK_MISMATCH");
    assert.deepEqual(run("connect", edge), {created: true});
    assert.deepEqual(run("observe"), {state: "OWNED", code: "OK", devices: [a, b], links: [edge]});
    refuse("disconnect", {...edge, cable: 8101}, "LAB_LINK_MISMATCH");
    refuse("disconnect", {...edge, port_b: "Eth0"}, "LAB_LINK_MISMATCH");
    refuse("delete", remove, "LAB_ATTACHED");
    assert.deepEqual(run("disconnect", edge), {deleted: true});
    assert.deepEqual(run("delete", remove), {deleted: true, name: a.name});
    refuse("delete", remove, "LAB_NOT_OWNED");
    run("delete", {name: b.name});
    assert.deepEqual(trace, ["add","rename","add","rename","connect","disconnect","remove","remove"]);
    assert.equal(devices.length + links.length, 0);
    assert.equal(run("observe").state, "EMPTY");
}

for (const tamper of [
    f => f.devices.push(f.device(a.name, 0)),
    f => f.links.push({}),
    f => { f.file.isActivityFile = () => true; },
    f => { f.file.getSavedFilename = () => "unrelated.pkt"; },
    f => { f.app.getSessionId = () => ""; },
    f => { f.app.getActiveFile = () => ({...f.file}); },
    f => { f.net.getDeviceCount = () => false; },
    f => { f.app.getActiveFile = () => {throw new Error("secret");}; }
]) {
    const f = mock();
    tamper(f);
    const result = f.run("observe");
    assert.equal(result.state, "REFUSED");
    assert(!JSON.stringify(result).includes("secret"));
    f.refuse("create", a, result.code);
}

for (const tamper of [
    f => { f.app.getActiveFile = () => ({...f.file}); },
    f => { f.app.getSessionId = () => "another"; },
    f => { f.workspace.getLogicalWorkspace = () => ({...f.logical}); },
    f => { f.file.getSavedFilename = () => "saved.pkt"; },
    f => { f.file.getMainNetwork = () => ({...f.net}); },
    f => { f.devices[0].serial = "replacement"; },
    f => { f.devices[0].x += 1; },
    f => { f.devices[0].name = "foreign"; },
    f => { f.devices[0] = {...f.devices[0]}; },
    f => { f.devices.push(f.device("external", 123)); },
    f => { f.links.push({}); }
]) {
    const f = mock();
    f.run("create", a);
    tamper(f);
    f.refuse("delete", remove, "LAB_CHANGED");
    assert.equal(f.run("observe").state, "REFUSED");
    f.refuse("create", b, "LAB_QUARANTINED");
}

for (const tamper of [
    f => { f.links[0] = {...f.links[0]}; },
    f => { f.links[0].getConnectionType = () => 8101; },
    f => { f.links[0].getPort2 = () => f.devices[1].ports[0]; },
    f => { f.devices[0].ports[0].link = null; },
    f => { f.devices[1].ports[1].link = {...f.links[0]}; },
    f => { f.devices[0].ports[0] = {...f.devices[0].ports[0]}; },
    f => { f.devices[0].ports[0].getOwnerDevice = () => f.devices[1]; }
]) {
    const f = mock();
    f.run("create", a);
    f.run("create", b);
    f.run("connect", edge);
    tamper(f);
    f.refuse("disconnect", edge, "LAB_CHANGED");
    assert.equal(f.run("observe").state, "REFUSED");
}

{
    const f = mock();
    f.run("create", a);
    f.devices[0].ports[0].link = {};
    f.refuse("delete", remove, "LAB_ATTACHED");
    const restarted = scope.cmOperations(f.ipc);
    assert.equal(restarted["lab.observe"].run({}).state, "REFUSED");
    assert.throws(() => restarted["lab.delete"].run(remove));
    assert(!f.trace.includes("remove"));
}

{
    const f = mock();
    let calls = 0;
    f.ipc.hardwareFactory = () => { ++calls; throw Error("unexpected factory"); };
    f.refuse("create", {...a, type: 9}, "MODEL_UNAVAILABLE");
    f.refuse("create", {...a, model: "pc-pt"}, "MODEL_UNAVAILABLE");
    f.app.getVersion = () => "9.0.1";
    f.refuse("create", a, "MODEL_UNAVAILABLE");
    f.app.getVersion = () => "9.0.1.0858";
    assert.equal(f.run("create", a).created, true);
    assert.equal(calls, 0);
}

// Test stock creation only. No ports, power or phone capabilities are inferred.
for (const [type, model] of [[0, "2811"], [16, "3560-24PS"], [16, "3650-24PS"], [12, "7960"]]) {
    const f = mock();
    const spec = {...a, name: "Lab-" + model, type, model};
    let calls = 0;
    f.ipc.hardwareFactory = () => { ++calls; throw Error("unexpected factory"); };
    for (let other = 0; other <= 40; ++other) {
        if (other !== type) f.refuse("create", {...spec, type: other}, "MODEL_UNAVAILABLE");
    }
    for (const other of [model + " ", "3650-24ps", "3560-24ps", "3650", "ip_phone", "7961", "2801"]) {
        f.refuse("create", {...spec, model: other}, "MODEL_UNAVAILABLE");
    }
    f.app.getVersion = () => "9.0.1";
    f.refuse("create", spec, "MODEL_UNAVAILABLE");
    f.app.getVersion = () => "9.0.1.0858";
    assert.equal(f.ops["device.create"], f.op("create"));
    assert.deepEqual(f.run("create", spec), {created: true, name: spec.name, type, model});
    assert.deepEqual(f.run("observe").devices, [spec]);
    f.run("delete", {name: spec.name});
    assert.equal(f.run("observe").state, "EMPTY");
    assert.deepEqual(f.trace, ["add", "rename", "remove"]);
    assert.equal(calls, 0);
}

// A mismatched readback is a possible effect, not an admission refusal.
// A controller can ask for a separate read without claiming the device.
for (const [type, model] of [[17, "3650-24PS"], [16, "different"]]) {
    const f = mock();
    const add = f.logical.addDevice;
    f.logical.addDevice = (requestedType, requestedModel, x) => {
        assert.equal(requestedType, 16);
        assert.equal(requestedModel, "3650-24PS");
        return add(type, model, x);
    };
    const disk = new Map();
    let confirmations = 0;
    const agent = {
        operations: f.ops, session: "a".repeat(32), state: "ready", greeted: true,
        last: 1, source: null, readback: "source",
        files: {fileExists: key => disk.has(key), getFileContents: key => disk.get(key)},
        app: {showMessageBox() { ++confirmations; return 0x4000; }}
    };
    function request(name, args) {
        const seq = agent.last + 1;
        const op = String(seq).padStart(32, "0");
        const raw = JSON.stringify({name, args, seq, op, v: 1, session: agent.session,
            deadline_ms: Date.now() + 30000, install: "c".repeat(64)});
        const envelope = scope.cmEnvelope(raw, op, agent);
        assert(envelope);
        agent.last = seq;
        const paths = {input: "input", marker: "marker"};
        disk.set(paths.input, raw);
        disk.set(paths.marker, op);
        return JSON.parse(scope.cmExecute(agent, envelope, raw, paths, op));
    }
    const receipt = request("lab.create", {...a, type: 16, model: "3650-24PS", name: "MLS3"});
    assert.equal(receipt.started, true);
    assert.equal(receipt.outcome, "UNKNOWN");
    assert.equal(receipt.code, "HANDLER_FAILED");
    assert.equal(receipt.value, null);
    assert.equal(agent.uncertain, true);
    assert.deepEqual(f.trace, ["add"]);
    const read = request("topology.observe", {});
    assert.equal(read.outcome, "COMPLETED");
    assert.deepEqual(read.value, {devices: [{name: "new", type, model,
        x: a.x, y: a.y, ports: ["Eth0", "Eth1"]}], links: []});
    assert.equal(request("lab.observe", {}).value.code, "LAB_QUARANTINED");
    assert.equal(agent.uncertain, true);
    assert.equal(confirmations, 1);
    assert.deepEqual(f.trace, ["add"]);
}

// A new model may not expose its identity immediately. Never retry an add
// or remove a device if the post-add identity cannot be established.
for (const [type, model] of [[16, "3650-24PS"], [12, "7960"]]) {
    for (const field of ["getObjectUuid", "getSerialNumber"]) {
        const f = mock();
        const add = f.logical.addDevice;
        f.logical.addDevice = (...args) => {
            const name = add(...args);
            f.net.getDevice(name)[field] = () => "";
            return name;
        };
        const spec = {...a, type, model};
        assert.throws(() => f.run("create", spec));
        assert.deepEqual(f.trace, ["add", "rename"]);
        f.refuse("create", spec, "LAB_QUARANTINED");
        f.refuse("delete", {name: spec.name}, "LAB_QUARANTINED");
    }
}

// A guard may gather IPC facts before the native call. Recheck the bound
// context after that gathering, so a switched file gets no effect.
for (const action of ["create", "delete", "connect"]) {
    const f = mock();
    f.run("create", a);
    let args = remove;
    const switchFile = () => { f.app.getActiveFile = () => ({...f.file}); };
    if (action === "create") {
        args = b;
        f.app.getVersion = () => { switchFile(); return "9.0.1.0858"; };
    } else if (action === "delete") {
        f.devices[0].getPortCount = () => { switchFile(); return 2; };
    } else {
        f.run("create", b);
        args = edge;
        f.devices[1].ports[1].getLink = () => { switchFile(); return null; };
    }
    f.refuse(action, args, "LAB_CHANGED");
}

for (const [method, name, args] of [
    ["removeDevice", "delete", remove], ["deleteLink", "disconnect", edge],
    ["addDevice", "create", b], ["createLink", "connect", edge]
]) {
    for (const behavior of ["returnFalse", "lie", "throwAfter"]) {
        const f = mock();
        f.run("create", a);
        if (name === "disconnect" || name === "connect") f.run("create", b);
        if (name === "disconnect") f.run("connect", edge);
        const original = f.logical[method];
        let calls = 0;
        f.logical[method] = (...values) => {
            ++calls;
            if (behavior === "throwAfter") {
                original(...values);
                throw new Error("native failure");
            }
            return behavior === "lie";
        };
        assert.throws(() => f.run(name, args), error => f.op(name).refusalCode(error) === null);
        assert.equal(calls, 1);
        f.refuse(name, args, "LAB_QUARANTINED");
        assert.equal(calls, 1);
    }
}
{
    const f = mock();
    assert.equal(typeof f.api.assertOwned, "function");
    assert.throws(() => f.api.assertOwned(a.name));
    f.run("create", a);
    assert.equal(f.api.assertOwned(a.name).getName(), a.name);
    assert.throws(() => f.api.assertOwned(b.name));
    f.devices[0] = {...f.devices[0]};
    assert.throws(() => f.api.assertOwned(a.name));
    assert.equal(f.run("observe").code, "LAB_QUARANTINED");
    assert.deepEqual(f.trace, ["add", "rename"]);
}
console.log("Lab ownership, replacement, link integrity and partial effects passed");

for (const timing of ["initial", "during", "after"]) {
    const f = mock();
    const managed = f.device("Power Distribution Device0", 0);
    managed.getModel = () => "Power Distribution Device";
    managed.ports = [];
    if (timing === "initial") f.devices.push(managed);
    const add = f.logical.addDevice;
    f.logical.addDevice = (t, m, x) => {
        if (timing === "during") f.devices.push(managed);
        return add(t, m, x + 7);
    };
    f.run("create", a);
    if (timing === "after") f.devices.push(managed);
    assert.deepEqual(f.run("observe").devices, [{...a, x: 7}]);
    f.refuse("delete", {name:managed.name}, "LAB_NOT_OWNED");
    f.run("delete", remove);
    assert.deepEqual(f.devices, [managed]);
    f.devices.length = 0;
    f.refuse("create", b, "LAB_CHANGED");
}
{
    const f = mock();
    f.run("create", a);
    delete f.logical.removeDevice;
    f.refuse("delete", remove, "LAB_UNAVAILABLE");
}

// In 9.0.1 successive calls return fresh wrappers for the same IPC object.
for (const changed of ["none", "different", "nil", "malformed", "throws"]) {
    const ids = new Map();
    let substitute;
    function wrap(value) {
        if (!value || typeof value !== "object") return value;
        if (!ids.has(value)) ids.set(value, ids.size + 1);
        const id = "{12345678-1234-5678-90ab-" + String(ids.get(value)).padStart(12, "0") + "}";
        return new Proxy(value, {
            get(obj, field) {
                if (field === "getObjectUuid") return () => {
                    if (obj !== substitute) return id;
                    if (changed === "throws") throw Error("stale");
                    if (changed === "nil") return "{00000000-0000-0000-0000-000000000000}";
                    if (changed === "malformed") return "same";
                    return "{12345678-aaaa-5678-90ab-000000000000}";
                };
                const item = obj[field];
                return typeof item === "function" ? (...args) => wrap(item.apply(obj,args)) : item;
            }
        });
    }
    const f = mock(wrap);
    assert.equal(f.run("observe").state, "EMPTY");
    f.run("create", a);
    f.run("create", b);
    f.run("connect", edge);
    if (changed !== "none") {
        substitute = f.net;
        f.refuse("disconnect", edge, "LAB_CHANGED");
        continue;
    }
    f.run("disconnect", edge);
    f.run("delete", remove);
    f.run("delete", {name:b.name});
    assert.equal(f.run("observe").state, "EMPTY");
}

for (const invalidate of ["between", "createLink", "deleteLink"]) {
    const clock = lifetime();
    const f = mock(clock.wrap);
    const managed = f.device("Power0", 0);
    managed.getModel = () => "Power Distribution Device";
    managed.ports = [];
    f.devices.push(managed);
    if (invalidate !== "between") {
        const action = f.logical[invalidate];
        f.logical[invalidate] = (...args) => {
            const result = action(...args);
            clock.revokePorts();
            return result;
        };
    }
    const actions = [["observe"], ["create", a], ["create", b], ["connect", edge],
        ["observe"], ["disconnect", edge], ["delete", remove], ["delete", {name:b.name}]];
    for (const [name, args] of actions) {
        if (invalidate === "between") clock.next();
        const result = f.run(name, args);
        assert.notEqual(result.state, "REFUSED");
    }
    assert.equal(clock.stale(), 0);
    assert.deepEqual(f.devices, [managed]);
}

for (const kind of ["file", "workspace", "net", "logical", "device", "power", "port", "link"]) {
    for (const fault of ["missing", "zero", "object", "different", "throw"]) {
        const clock = lifetime();
        const f = mock(clock.wrap);
        const power = f.device("Power0", 0);
        power.getModel = () => "Power Distribution Device";
        power.ports = [];
        f.devices.push(power);
        f.run("create", a);
        f.run("create", b);
        f.run("connect", edge);
        const target = {device:f.devices[1], power, port:f.devices[2].ports[1], link:f.links[0]}[kind] || f[kind];
        const original = clock.uuid(target);
        target.getObjectUuid = fault === "missing" ? undefined : () => {
            if (fault === "throw") throw Error("revoked");
            if (fault === "zero") return "{00000000-0000-0000-0000-000000000000}";
            if (fault === "object") return {toString: () => original};
            return clock.uuid({});
        };
        f.refuse("disconnect", edge, "LAB_CHANGED");
        f.refuse("disconnect", edge, "LAB_QUARANTINED");
    }
}

for (const field of ["net", "file", "logical", "workspace"]) {
    const f = mock();
    f[field].getObjectUuid = undefined;
    assert.equal(f.run("observe").state, "REFUSED");
    assert.deepEqual(f.trace, []);
}
for (const replace of ["createLink", "deleteLink"]) {
    const f = mock();
    f.run("create", a);
    f.run("create", b);
    if (replace === "deleteLink") f.run("connect", edge);
    const action = f.logical[replace];
    f.logical[replace] = (...args) => {
        const result = action(...args);
        const ports = f.devices[0].ports;
        ports[0] = {...ports[0]};
        return result;
    };
    assert.throws(() => f.run(replace === "createLink" ? "connect" : "disconnect", edge));
    f.refuse("delete", remove, "LAB_QUARANTINED");
}

// A managed device cannot borrow the identity of a lab device even when
// both name lookups agree with the inventory.
{
    const clock = lifetime();
    const f = mock(clock.wrap);
    f.run("create", a);
    const power = f.device("Power0", 0);
    power.getModel = () => "Power Distribution Device";
    power.ports = [];
    power.getObjectUuid = () => clock.uuid(f.devices[0]);
    f.devices.push(power);
    f.refuse("delete", remove, "LAB_CHANGED");
    f.refuse("delete", remove, "LAB_QUARANTINED");
}
{
    const clock = lifetime();
    const f = mock(clock.wrap);
    f.run("create", a);
    const id = clock.uuid(f.devices[0]);
    clock.next();
    assert.equal(f.api.assertOwned(a.name).getObjectUuid(), id);
    f.run("delete", remove);
    clock.next();
    f.run("create", a);
    assert.notEqual(f.api.assertOwned(a.name).getObjectUuid(), id);
    assert.equal(clock.stale(), 0);
}
console.log("Fresh lookup, revoked endpoints, identity faults and name reuse passed");

for (const side of [0, 1]) {
    const f = mock();
    f.run("create", a);
    f.run("create", b);
    const ports = f.devices[side].ports;
    const other = f.devices[1 - side].ports[1 - side];
    other.getLink = () => {
        ports[side] = {...ports[side]};
        return null;
    };
    f.refuse("connect", edge, "LAB_CHANGED");
}
for (const side of [0, 1]) {
    const clock = lifetime();
    const f = mock(clock.wrap);
    f.run("create", a);
    f.run("create", b);
    f.run("connect", edge);
    const ports = f.devices[side].ports;
    ports[1 - side].getObjectUuid = () => clock.uuid(ports[side]);
    f.refuse("connect", {...edge, port_a:"Eth1", port_b:"Eth0"}, "LAB_LINK_MISMATCH");
}

{
    const f = mock();
    f.run("create", a);
    const install = f.ops["module.install"];
    const args = {name: a.name, slot: "0", model: "HWIC-2T", power_cycle: true};
    assert(install.validate(args));
    let entered = false;
    assert.throws(() => install.run(args, () => { entered = true; }),
        error => install.refusalCode(error) === "MODULE_INSTALL_UNAVAILABLE");
    assert.equal(entered, false);
}


// Exercise the packaged ownership guard with a fresh wrapper at every lookup.
for (const scenario of ["success", "replace", "ambiguous"]) {
    const f = mock();
    const spec = {...a, name: "R1", model: "2911", type: 0};
    f.run("create", spec);
    const d = f.devices[0];
    let power = true;
    const ports = ["GigabitEthernet0/0", "GigabitEthernet0/1", "GigabitEthernet0/2", "Vlan1"];
    const board = {
        getSlotPath: () => "0", getModuleType: () => 18, getModuleNameAsString: () => "None",
        getSlotCount: () => 4, getModuleCount: () => 0, getSlotTypeAt: () => 2,
        getPortCount: () => 3
    };
    d.getRootModule = () => ({
        getSlotCount: () => 1, getSlotTypeAt: () => 18,
        getModuleCount: () => 1, getModuleAt: () => board
    });
    d.getPortCount = () => ports.length;
    d.getPortAt = i => ({getName: () => ports[i], getLink: () => null});
    d.getPower = () => power;
    d.isBooting = () => false;
    d.setPower = on => { f.trace.push(on); power = on; };
    d.addModule = (...args) => {
        assert.equal(power, false);
        f.trace.push(args);
        ports.push("Serial0/0/1", "Serial0/0/0");
        return true;
    };
    const op = f.ops["module.install"];
    const args = {name: spec.name, slot: "0/0", model: "HWIC-2T", power_cycle: true};
    let entered = 0;
    const call = () => op.run(args, () => ++entered);
    if (scenario === "replace") {
        board.getSlotTypeAt = () => { d.serial = "foreign"; return 2; };
        assert.throws(call);
        assert.equal(entered, 0);
        assert.deepEqual(f.trace, ["add", "rename"]);
    } else if (scenario === "ambiguous") {
        d.addModule = () => { f.trace.push("attempt"); throw Error("lost acknowledgement"); };
        assert.throws(call);
        assert.throws(call, error => op.refusalCode(error) === "MODULE_INSTALL_UNAVAILABLE");
        assert.equal(entered, 1);
        assert.deepEqual(f.trace, ["add", "rename", false, "attempt", true]);
    } else {
        assert.deepEqual(JSON.parse(JSON.stringify(call())), {applied: true, power_restored: true});
        assert.throws(call);
        assert.equal(entered, 1);
        assert.deepEqual(f.trace, ["add", "rename", false, ["0/0", 2, "HWIC-2T"], true]);
    }
}

require("./agent_lab_temporal")(mock, lifetime);
