// Count calls made by a real assembled registry against a disposable object graph.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const fixtures = JSON.parse(fs.readFileSync(0, "utf8"));
const scope = vm.createContext({}, {codeGeneration: {strings: false, wasm: false}});
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), scope, {timeout: 2000});

function run(fixture, action, reversed) {
    let next = 0, methods = null, epoch = 0;
    function identify(obj) {
        const id = "{c1000000-0000-0000-0000-" + String(++next).padStart(12, "0") + "}";
        obj.getObjectUuid = () => id;
        return obj;
    }

    // Count only the registry crossing into a mock method. Internal mock
    // bookkeeping uses raw objects and does not contribute to the budget.
    function wrap(value, root = false) {
        if (!value || typeof value !== "object") return value;
        const issued = epoch;
        return new Proxy(value, {
            get(obj, key) {
                if (!root) assert.equal(issued, epoch, "stale wrapper");
                const fn = obj[key];
                if (typeof fn !== "function") return fn;
                return (...args) => {
                    if (!methods) return fn.apply(obj, args);
                    methods[key] = (methods[key] || 0) + 1;
                    return wrap(fn.apply(obj, args));
                };
            }
        });
    }

    const devices = [], links = [], byName = new Map();
    const at = (items, i) => items[reversed ? items.length - 1 - i : i];
    const network = identify({
        getDeviceCount: () => devices.length, getDeviceAt: i => at(devices, i),
        getDevice: name => byName.get(name),
        getLinkCount: () => links.length, getLinkAt: i => at(links, i)
    });
    function add(spec, names) {
        const ports = new Map();
        let name = spec.name;
        const d = identify({
            getName: () => name, getType: () => spec.type, getModel: () => spec.model,
            getXCoordinate: () => spec.x, getYCoordinate: () => spec.y,
            getSerialNumber: () => spec.name, getPortCount: () => ports.size,
            getPortAt: i => Array.from(ports.values())[i], getPort: id => ports.get(id),
            setName(newName) {
                assert(!byName.has(newName));
                byName.delete(name);
                name = newName;
                byName.set(name, d);
            }
        });
        for (const id of names) {
            assert(!ports.has(id));
            const p = identify({link: null, getName: () => id, getOwnerDevice: () => d,
                getLink: () => p.link});
            ports.set(id, p);
        }
        assert(!byName.has(name));
        byName.set(name, d);
        devices.push(d);
        return name;
    }
    const logical = identify({
        addDevice(type, model, x, y) {
            return add({name: "Generated-PC", type, model, x, y}, ["FastEthernet0"]);
        },
        createLink(a, pa, b, pb, cable) {
            const p = byName.get(a).getPort(pa), q = byName.get(b).getPort(pb);
            assert(!p.link && !q.link);
            const link = identify({getPort1: () => reversed ? q : p,
                getPort2: () => reversed ? p : q, getConnectionType: () => cable});
            p.link = q.link = link;
            links.push(link);
            return true;
        }
    });
    const workspace = identify({getLogicalWorkspace: () => logical});
    const file = identify({getMainNetwork: () => network, getSavedFilename: () => "",
        isActivityFile: () => false, getWorkspace: () => workspace});
    const app = {getVersion: () => "9.0.1.0858", getActiveFile: () => file,
        getActiveWorkspace: () => workspace, getSessionId: () => "synthetic"};

    // Seed through cmLab, supplying fixture models independently of the stock
    // catalog. Restore the actual creation primitive before any measurement.
    const portNames = new Map(fixture.devices.map(d => [d.name, []]));
    for (const edge of [...fixture.links, fixture.extra]) {
        portNames.get(edge.device_a).push(edge.port_a);
        portNames.get(edge.device_b).push(edge.port_b);
    }
    const lab = scope.cmLab;
    let restore;
    scope.cmLab = (ipc, api) => {
        const real = api.createDevice;
        restore = () => { api.createDevice = real; };
        api.createDevice = (spec, enter) => {
            enter();
            add(spec, portNames.get(spec.name));
            return {created: true};
        };
        return lab(ipc, api);
    };
    const ops = scope.cmOperations(wrap({appWindow: () => app, network: () => network}, true));
    scope.cmLab = lab;
    for (const [name, rows] of [["lab.create", fixture.devices], ["lab.connect", fixture.links]]) {
        for (const row of rows) {
            assert(ops[name].validate(row));
            assert(ops[name].run(row).created);
        }
    }
    restore();

    const steps = [];
    function call(name, args = {}) {
        epoch++;
        methods = {};
        assert(ops[name].validate(args));
        const result = ops[name].run(args);
        const total = Object.values(methods).reduce((a, b) => a + b, 0);
        steps.push({name, total, methods});
        methods = null;
        return JSON.parse(JSON.stringify(result));
    }

    const expected = {state: "OWNED", code: "OK", devices: [...fixture.devices], links: [...fixture.links]};
    function observe() {
        assert.deepEqual(call("lab.observe"), expected);
        const live = call("topology.observe");
        assert.equal(live.devices.length, expected.devices.length);
        assert.equal(live.links.length, expected.links.length);
        for (const spec of expected.devices) {
            const {ports, ...row} = reversed ? live.devices.pop() : live.devices.shift();
            assert.deepEqual(row, spec);
            assert.deepEqual(ports, portNames.get(row.name));
        }
        for (const {device_a, port_a, device_b, port_b} of expected.links) {
            const row = reversed ? live.links.pop() : live.links.shift();
            assert.deepEqual(row, reversed ? {device_a: device_b, port_a: port_b,
                device_b: device_a, port_b: port_a} : {device_a, port_a, device_b, port_b});
        }
    }
    observe();
    if (action === "lab.create") {
        const spec = {name: "Extra-PC", type: 8, model: "PC-PT", x: 50, y: 30};
        assert.deepEqual(call(action, spec), {created: true, name: spec.name, model: spec.model, type: 8});
        expected.devices.push(spec);
        portNames.set(spec.name, ["FastEthernet0"]);
    } else {
        assert.deepEqual(call(action, fixture.extra), {created: true});
        expected.links.push(fixture.extra);
    }
    observe();

    // Independent end-of-trial controls. No mutation or repair follows.
    let fault;
    if (action === "lab.create") {
        fault = reversed ? "serial" : "duplicate-device-id";
        if (reversed) devices[0].getSerialNumber = () => "changed";
        else devices[0].getObjectUuid = devices[1].getObjectUuid;
    } else {
        fault = reversed ? "duplicate-link-id" : "duplicate-port-id";
        if (reversed) links[0].getObjectUuid = links[1].getObjectUuid;
        else links[0].getPort1().getObjectUuid = links[0].getPort2().getObjectUuid;
    }
    const control = ops["lab.observe"].run({});
    assert.equal(control.state, "REFUSED");
    assert.equal(control.code, "LAB_CHANGED");
    assert.equal(ops["lab.observe"].run({}).code, "LAB_QUARANTINED");
    return {source: fixture.source, subset: fixture.subset, devices: fixture.devices.length,
        links: fixture.links.length, action, reversed, steps, total: steps.reduce((n, s) => n + s.total, 0),
        negative_control: fault};
}

const output = [];
for (const fixture of fixtures) for (const reversed of [false, true])
    for (const action of ["lab.create", "lab.connect"]) output.push(run(fixture, action, reversed));
process.stdout.write(JSON.stringify(output));
