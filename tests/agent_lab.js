// An independent inventory and effect trace exercise the real registry.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const scope = vm.createContext({}, {codeGeneration: {strings: false, wasm: false}});
const files = process.argv.length > 2 ? process.argv.slice(2) :
    ["lab.js", "operations.js"].map(name => path.join(__dirname, "../EXTENSION/agent", name));
for (const file of files) vm.runInContext(fs.readFileSync(file, "utf8"), scope);
const a = {name: "__proto__", type: 8, model: "PC-PT", x: 0, y: 25};
const b = {...a, name: 'Lab "東京"', x: 120};
const edge = {device_a: a.name, device_b: b.name, port_a: "Eth0", port_b: "Eth1", cable: 8100};
const remove = {name: a.name};

function mock(wrap = value => value) {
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
            devices.push(device("new", x));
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
    return {app, ipc, file, workspace, logical, net, devices, links, device, trace, op, run, refuse, api};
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

// A guard may gather IPC facts before the native call. Recheck the bound
// context after that gathering, so a switched file gets no effect.
for (const action of ["create", "delete", "connect"]) {
    const f = mock();
    f.run("create", a);
    let args = remove;
    const switchFile = () => { f.app.getActiveFile = () => ({...f.file}); };
    if (action === "create") {
        args = b;
        const factory = f.ipc.hardwareFactory;
        f.ipc.hardwareFactory = () => { switchFile(); return factory(); };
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
    assert.equal(f.api.assertOwned(a.name), f.devices[0]);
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
