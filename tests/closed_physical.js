// Real deployment adapter, synthetic IPC. No simulator, filesystem bridge or UI.
"use strict";
const path = require("node:path");
const fs = require("node:fs"), assert = require("node:assert/strict"), vm = require("node:vm");
const input = require.main === module ? JSON.parse(fs.readFileSync(0, "utf8")) : null;
const source = input ? process.argv[2] :
    path.join(__dirname, "..", "EXTENSION", "deployment", "physical.js");
const scope = vm.createContext({}, {codeGeneration: {strings: false, wasm: false}});
vm.runInContext(fs.readFileSync(source, "ascii"), scope, {timeout: 1000});
const clone = x => JSON.parse(JSON.stringify(x));
const physical = scope.cmClosedPhysical;
const build = "9.0.1.0858";
const plan = input ? input.plan : {modules: []};
const [nm, psu] = ["NM-4A/S", "AC-POWER-SUPPLY"].map(model => plan.modules.find(m => m.model === model));
const hwic = {name: "WIC", slot: "0/0", model: "HWIC-2T"};
const fixture2911 = {name: "WIC", type: 0, model: "2911", x: 10, y: 20};
function series(prefix, n) { return Array.from({length: n}, (_, i) => prefix + (i + 1)); }
const access = series("FastEthernet0/", 24).concat(series("GigabitEthernet0/", 2), "Vlan1");
const stock = {
    "2811": ["FastEthernet0/0", "FastEthernet0/1", "Vlan1"],
    "2911": ["GigabitEthernet0/0", "GigabitEthernet0/1", "GigabitEthernet0/2", "Vlan1"],
    "3650-24PS": series("GigabitEthernet1/0/", 24).concat(series("GigabitEthernet1/1/", 4), "Vlan1"),
    "2960-24TT": access, "3560-24PS": access, "7960": ["Vlan1", "Switch", "PC"],
    "PC-PT": ["Bluetooth", "FastEthernet0"], "Laptop-PT": ["Bluetooth", "FastEthernet0"],
    "AccessPoint-PT": ["Port 0", "Port 1"], "Printer-PT": ["FastEthernet0"]
};

function simulation(spec, inventory = input ? input.inventory : stock) {
    const devices = [], links = [], writes = [], toggles = [], inputs = [];
    let id = 0;
    function object(methods) {
        const s = "{00000000-1000-0000-0000-" + String(++id).padStart(12, "0") + "}";
        return {...methods, getObjectUuid: () => s};
    }
    const net = object({
        getDeviceCount: () => devices.length, getDeviceAt: i => devices[i],
        getLinkCount: () => links.length, getLinkAt: i => links[i],
        getDevice: name => devices.find(d => d.getName() === name) || null
    });
    function board(types, children) {
        return {types, children, getSlotTypeAt: i => types[i], getSlotCount: () => types.length,
            getModuleCount: () => children.length, getModuleAt: i => children[i]};
    }
    function device(name, model, type, x, y) {
        const ports = [];
        const rootBoard = {...board([2, 2, 2, 2], Array(4).fill(null)),
            getModuleType: () => 18, getModuleNumber: () => 0, getPortCount: () => model === "2811" ? 2 : 3};
        const bay = board([30, 30, 30, 30, 4, 4], Array(6).fill(null));
        const root = model === "3650-24PS" ? board([18, 18, 18], [{}, board([32, 32], [{}, {}]), bay]) :
            model === "2811" ? board([18, 1], [rootBoard, null]) : board([18], [rootBoard]);
        const d = object({
            name, type, model, root, bay, ports, power: true, boot: false,
            getModel: () => d.model, getName: () => d.name, getType: () => d.type,
            setName: n => {d.name = n;}, getXCoordinate: () => x - 23, getYCoordinate: () => y - 15,
            getPort: p => ports.find(entry => entry.getName() === p),
            getPortAt: i => ports[i], getPortCount: () => ports.length,
            getSupportedModule: () => ["AC-POWER-SUPPLY:factory"],
            getRootModule: () => root, getPower: () => d.power, isBooting: () => d.boot,
            setPower: on => {toggles.push(on); d.power = on; d.boot = on;},
            addModule(slot, kind, card) {
                writes.push(card);
                assert.equal(d.power, false);
                const isNM = model === "2811";
                assert.deepEqual([slot, kind, card], isNM ? ["1", 1, "NM-4A/S"] : ["0/0", 2, "HWIC-2T"]);
                d.pending = isNM ? ["Serial1/0", "Serial1/1", "Serial1/2", "Serial1/3"] :
                    ["Serial0/0/0", "Serial0/0/1"];
                return true;
            },
            finish() {
                d.boot = false;
                (d.pending || []).forEach(add);
                d.pending = [];
            }
        });
        bay.addModuleAt = (card, index) => {
            writes.push(card);
            assert.equal(d.power, false);
            assert.deepEqual([card, index], ["AC-POWER-SUPPLY", 4]);
            bay.children[index] = {getModuleType: () => 4, getModuleNameAsString: () => card};
            return true;
        };
        function add(label) {
            const p = object({getName: () => label, getOwnerDevice: () => d, link: null, getLink: () => p.link});
            ports.push(p);
        }
        (inventory[model] || stock[model] || ["Wireless0"]).forEach(add);
        return d;
    }
    const ws = {
        addDevice(type, model, x, y) {
            writes.push(model);
            inputs.push({type, model, x, y});
            const name = "Auto-" + devices.length;
            devices.push(device(name, model, type, x, y));
            return name;
        },
        createLink(a, pa, b, pb, type) {
            writes.push(type);
            const p = net.getDevice(a).getPort(pa), q = net.getDevice(b).getPort(pb);
            assert.ok(p && q);
            p.link = q.link = object({getPort1: () => q, getPort2: () => p, getConnectionType: () => type});
            links.push(p.link);
            return true;
        }
    };
    const app = {getVersion: () => build, getActiveWorkspace: () => ({getLogicalWorkspace: () => ws})};
    const ipc = {appWindow: () => app, network: () => net};
    return {api: physical(ipc, spec), app, ipc, ws, net, writes, toggles, devices, links, inputs};
}

function verifyCables(f, reopened, snap) {
    scope.CM_PLAN = plan;
    for (const file of ["session.js", "runner.js"]) {
        const script = path.join(path.dirname(source), file);
        vm.runInContext(fs.readFileSync(script, "ascii"), scope, {timeout: 1000});
    }
    const ports = snap.devices.reduce((n, d) => n + d.ports.length, 0);
    assert.equal(scope.cmClosedGraph(snap), ports);
    const forward = clone(snap);
    forward.links = snap.links.map(e => ({
        device_a: e.device_b, port_a: e.port_b, device_b: e.device_a, port_b: e.port_a, type: e.type
    })).reverse();
    assert.equal(scope.cmClosedGraph(forward), ports);
    const pair = forward.links.find(e => e.port_a !== e.port_b);
    [pair.port_a, pair.port_b] = [pair.port_b, pair.port_a];
    assert.throws(() => scope.cmClosedGraph(forward), /EXTRA_LINK/);

    const index = plan.links.findIndex(e => e.type === 8106);
    const untyped = clone(snap);
    delete untyped.links[index].type;
    assert.throws(() => scope.cmClosedGraph(untyped), /CABLE_TYPE_MISMATCH/);
    f.links[index].getConnectionType = () => 8100;
    const changed = clone(reopened.snapshot());
    assert.equal(changed.links[index].type, 8100);
    assert.throws(() => scope.cmClosedGraph(changed), /CABLE_TYPE_MISMATCH/);
    f.links[index].getConnectionType = () => "8106";
    assert.throws(() => reopened.snapshot(), /INVALID_CABLE_TYPE/);
}

function run() {
    const f = simulation(plan);
    for (const d of plan.devices) {
        const receipt = f.api.create(d);
        assert.equal(receipt.created, true);
        const expected = d.model === "Printer-PT" ? 10 : d.model === "Laptop-PT" ? 18 :
            ["Webcam", "Smoke Detector", "Motion Detector", "Temperature Monitor", "Humiture Monitor"]
                .includes(d.model) ? 39 : d.type;
        assert.deepEqual(f.inputs.at(-1), {type: expected, model: d.model, x: d.x, y: d.y});
        assert.equal(receipt.plan_type, d.type);
        assert.equal(receipt.input_type, expected);
        assert.equal(receipt.type, expected);
        assert.equal(receipt.x, d.x - 23);
        const actual = f.net.getDevice(d.name);
        assert.equal(f.api.owns(d.name, {...actual}), true);
        for (const id of ["", null, "{00000000-0000-0000-0000-000000000000}",
            "{11111111-1111-1111-1111-111111111111}"]) {
            assert.equal(f.api.owns(d.name, {...actual,getObjectUuid:()=>id}), false);
        }
    }
    for (const m of plan.modules) {
        assert.ok(f.api.ready(m));
        assert.deepEqual(clone(f.api.install(m)), {applied: true, power_restored: true});
        assert.equal(f.api.complete(m), false);
        f.net.getDevice(m.name).finish();
        assert.ok(f.api.complete(m));
    }
    for (const e of plan.links) assert.ok(f.api.link(e).created);
    let acquisitions = 0;
    f.ipc.network = () => { acquisitions++; return f.net; };
    assert.equal(f.api.custody(), true);
    assert.equal(acquisitions, 2, "one local network and one final ownership check");
    f.ipc.network = () => f.net;
    const reopened = physical(f.ipc, clone(plan));
    assert.equal(reopened.owns(plan.devices[0].name,f.devices[0]), false);
    for (const m of plan.modules) {
        assert.ok(reopened.observed(m));
        if (m.model === "AC-POWER-SUPPLY") assert.equal(reopened.supplyIdentity(m), "MATCH");
    }
    const snap = clone(reopened.snapshot());
    assert.deepEqual(snap, clone(f.api.snapshot()));
    assert.deepEqual(snap.devices.map(d => [d.name, d.model]), plan.devices.map(d => [d.name, d.model]));
    assert.deepEqual(snap.links, plan.links.map(e => ({
        device_a: e.b, port_a: e.pb, device_b: e.a, port_b: e.pa, type: e.type
    })));
    assert.equal(f.writes.length, plan.devices.length + plan.modules.length + plan.links.length);
    assert.throws(() => reopened.link(plan.links[0]), /INVENTORY_CHANGED/);
    assert.throws(() => reopened.custody(), /CUSTODY_INVENTORY_CHANGED/);
    verifyCables(f, reopened, snap);
    return {devices: snap.devices.length, models: new Set(snap.devices.map(d => d.model)).size,
        modules: plan.modules.length, links: snap.links.length, serial: f.writes.filter(x => x === 8106).length};
}

function single(m) {
    const d = m === hwic ? fixture2911 : plan.devices.find(s => s.name === m.name);
    const f = simulation({devices: [d], modules: [m], links: []});
    f.api.create(d);
    f.d = f.devices[0];
    return f;
}

function exercise() {
    for (const [module, change, reason] of [
        [nm, d => {d.root.types[1] = 2;}, /SLOT_TYPE_MISMATCH/],
        [nm, d => {d.root.children[1] = {};}, /NM_SLOT_OCCUPIED/],
        [nm, d => {d.ports.pop();}, /STOCK_PORT_MISMATCH/],
        [nm, d => {d.boot = true;}, /MODULE_NOT_READY/],
        [hwic, d => {d.root.children[0].children[1] = {};}, /HWIC_SLOT_OCCUPIED/],
        [psu, d => {d.bay.children[5] = {};}, /FACTORY_SLOT_OCCUPIED/],
        [psu, d => {d.getSupportedModule = () => ["AC-POWER-SUPPLY-OTHER"];}, /SUPPLY_NOT_SUPPORTED/],
        [psu, d => {d.bay.types[4] = 2;}, /SLOT_TYPE_MISMATCH/],
        [psu, d => {d.getObjectUuid = () => "{00000000-1000-0000-0000-000000000121}";}, /TARGET_CHANGED/]
    ]) {
        const f = single(module);
        change(f.d);
        assert.throws(() => f.api.install(module), reason);
        assert.deepEqual(f.toggles, []);
    }
    for (const m of [nm, hwic, psu]) {
        const f = single(m);
        f.api.install(m);
        f.d.finish();
        assert.ok(f.api.complete(m));
        assert.throws(() => f.api.install(m), /MODULE_NOT_READY/);
        assert.deepEqual(f.toggles, [false, true]);
    }
    {
        const f = single(nm);
        f.d.addModule = () => {throw new Error("private");};
        assert.throws(() => f.api.install(nm), err => err.message === "PHYSICAL_IPC_ERROR");
        assert.deepEqual(f.toggles, [false, true]);
        assert.throws(() => f.api.install(nm), /PHYSICAL_BLOCKED/);
    }
    {
        const f = single(nm);
        f.api.install(nm);
        f.d.finish();
        f.d.ports.pop();
        assert.throws(() => f.api.complete(nm), /SERIAL_DELTA_MISMATCH/);
    }
    {
        const f = single(psu);
        f.api.install(psu);
        f.d.finish();
        f.d.bay.children[4].getModuleNameAsString = () => "";
        assert.ok(f.api.complete(psu));
        assert.equal(f.api.supplyIdentity(psu), "UNOBSERVABLE");
        f.d.bay.children[4].getModuleNameAsString = () => {throw new Error("private");};
        assert.equal(f.api.supplyIdentity(psu), "UNOBSERVABLE");
        f.d.bay.children[4].getModuleNameAsString = () => "WRONG";
        assert.throws(() => f.api.complete(psu), /SUPPLY_IDENTITY_MISMATCH/);
    }
    for (const changed of [true, false]) {
        const f = simulation(plan), add = f.ws.addDevice;
        const first = plan.devices.find(d => d.model === "AccessPoint-PT");
        const second = plan.devices.find(d => d.model === "Motion Detector");
        f.api.create(first);
        let calls = 0;
        f.ws.addDevice = (...args) => {
            ++calls;
            assert.equal(args[0], 39);
            if (changed) add(...args);
            return "";
        };
        const status = changed ? "ADD_EMPTY_CHANGED" : "ADD_EMPTY_UNCHANGED";
        assert.throws(() => f.api.create(second), err => err.message === status);
        assert.deepEqual(clone(f.api.creationEvidence()), {plan_type: 27, input_type: 39,
            observed_type: changed ? 39 : null, before: 1, after: changed ? 2 : 1,
            model_match: changed ? true : null, status});
        assert.throws(() => f.api.create(second), /PHYSICAL_BLOCKED/);
        assert.equal(calls, 1);
        if (changed) {
            assert.equal(f.devices[1].name, "Auto-1");
            assert.throws(() => f.api.custody(), /CUSTODY_INVENTORY_CHANGED/);
        } else {
            assert.equal(f.api.custody(), true);
        }
    }
    for (const reason of ["ADD_EMPTY_UNCHANGED", "WRONG_BUILD", "UNPLANNED_DEVICE"]) {
        const f = simulation(plan), d = clone(plan.devices[0]);
        if (reason === "ADD_EMPTY_UNCHANGED") f.ws.addDevice = () => {f.writes.push("attempt"); return "";};
        if (reason === "WRONG_BUILD") f.app.getVersion = () => "9.0.1";
        if (reason === "UNPLANNED_DEVICE") d.x++;
        assert.throws(() => f.api.create(d), err => err.message === reason);
        assert.throws(() => f.api.create(d), /PHYSICAL_BLOCKED/);
        assert.equal(f.writes.length, Number(reason === "ADD_EMPTY_UNCHANGED"));
    }
    {
        const f = single(nm);
        f.api.install(nm);
        f.d.finish();
        f.d.getObjectUuid = () => "{00000000-1000-0000-0000-000000000999}";
        assert.throws(() => f.api.complete(nm), /TARGET_CHANGED/);
        const next = physical(f.ipc, {devices: [plan.devices.find(d => d.name === nm.name)], modules: [nm], links: []});
        f.d.ports.push({getName: () => "FastEthernet0/0.10"}, {getName: () => "Vlan5"});
        assert.ok(next.observed(nm));
        f.d.ports.push({getName: () => "Serial1/9"});
        assert.throws(() => next.observed(nm), /SERIAL_DELTA_MISMATCH/);
    }
    {
        const f = simulation(plan), add = f.ws.addDevice;
        f.ws.addDevice = (...args) => {
            const auto = add(...args);
            f.devices[0].type = -1;
            return auto;
        };
        assert.throws(() => f.api.create(plan.devices[0]), /DEVICE_TYPE_MISMATCH/);
        assert.equal(f.devices[0].name, "Auto-0");
    }
    for (const fault of ["occupied", "reversed", "bad_ack", "wrong_cable", "wrong_endpoint", "duplicate"]) {
        const e = plan.links.find(link => link.type === 8100);
        const subset = plan.devices.filter(d => [e.a, e.b].includes(d.name));
        const f = simulation({devices: subset, modules: [], links: [e]});
        subset.forEach(d => f.api.create(d));
        if (fault === "occupied") f.net.getDevice(e.a).getPort(e.pa).link = {};
        const create = f.ws.createLink;
        f.ws.createLink = (...args) => {
            create(...args);
            if (fault === "wrong_cable") f.links[0].getConnectionType = () => 8106;
            if (fault === "wrong_endpoint") f.links[0].getPort2 = f.links[0].getPort1;
            return fault !== "bad_ack";
        };
        if (fault === "duplicate") f.api.link(e);
        const arg = fault === "reversed" ? {...e, a: e.b, b: e.a} : e;
        const reason = {occupied: "PORT_NOT_FREE", reversed: "UNPLANNED_LINK", bad_ack: "LINK_UNCONFIRMED",
            wrong_cable: "LINK_READBACK_MISMATCH", wrong_endpoint: "LINK_ENDPOINT_MISMATCH", duplicate: "UNPLANNED_LINK"};
        assert.throws(() => f.api.link(arg), err => err.message === reason[fault]);
        assert.throws(() => f.api.link(e), /PHYSICAL_BLOCKED/);
        assert.equal(f.links.length, Number(!["occupied", "reversed"].includes(fault)));
    }
    for (const change of ["replace", "extra", "pdu", "signal", "signal_owner", "duplicate", "network"]) {
        const f = simulation(plan), add = f.ws.addDevice;
        const ap = plan.devices.find(d => d.type === 7);
        const pdu = {getName: () => "PD-1", getPortCount: () => 0, getType: () => 45,
            getXCoordinate: () => 10, getYCoordinate: () => 20,
            getModel: () => "Power Distribution Device",
            getObjectUuid: () => "{00000000-1000-0000-0000-000000001111}"};
        f.ws.addDevice = (...args) => {
            const auto = add(...args);
            f.devices.push(pdu);
            return auto;
        };
        f.api.create(ap);
        const port = f.devices[0].getPort("Port 1");
        const radio = {getPort: () => port, getObjectUuid: () => "{00000000-1000-0000-0000-000000001112}"};
        radio.getConnectionType = () => assert.fail("An antenna is not a cable");
        port.link = radio;
        f.links.push(radio);
        assert.deepEqual(clone(f.api.snapshot()).links, [
            {device_a: ap.name, port_a: "Port 1", device_b: null, port_b: null}
        ]);
        assert.equal(f.api.custody(), true);
        assert.equal(f.api.inventoryStable(), true);
        if (change === "replace") f.devices[0].getObjectUuid = () => "{00000000-1000-0000-0000-000000001113}";
        if (change === "extra") add(0, "2811", 10, 20);
        if (change === "pdu") pdu.getPortCount = () => 1;
        if (change === "signal") port.link = null;
        if (change === "signal_owner") port.getOwnerDevice = () => pdu;
        if (change === "duplicate") f.links.push(radio);
        if (change === "network") {
            let first = true;
            const changed = {...f.net, getObjectUuid: () => "{00000000-1000-0000-0000-000000001114}"};
            f.ipc.network = () => {
                if (!first) return changed;
                first = false;
                return f.net;
            };
            assert.throws(() => f.api.custody(), /CUSTODY_CHANGED/);
            assert.throws(() => f.api.custody(), /CUSTODY_INVENTORY_CHANGED/);
            assert.throws(() => f.api.create(ap), /PHYSICAL_BLOCKED/);
            assert.equal(f.writes.length, 1);
            continue;
        }
        if (change === "extra" || change === "duplicate") assert.equal(f.api.inventoryStable(), false);
        assert.throws(() => f.api.custody());
        assert.equal(f.writes.length, change === "extra" ? 2 : 1);
    }
    for (const fault of ["foreign", "missing", "type", "port", "endpoint", "id"]) {
        const e = plan.links.find(item => item.type === 8100);
        const subset = plan.devices.filter(d => [e.a, e.b].includes(d.name));
        const f = simulation({devices: subset, modules: [], links: [e]});
        subset.forEach(d => f.api.create(d));
        if (fault === "foreign") {
            f.ws.createLink(e.a, e.pa, e.b, e.pb, e.type);
        } else {
            f.api.link(e);
            assert.equal(f.api.custody(), true);
        }
        if (fault === "missing") f.links.pop();
        if (fault === "type") f.links[0].getConnectionType = () => 8101;
        if (fault === "port") f.net.getDevice(e.a).getPort(e.pa).link = null;
        if (fault === "endpoint") f.links[0].getPort2 = f.links[0].getPort1;
        if (fault === "id") f.links[0].getObjectUuid = () => "{00000000-1000-0000-0000-000000001115}";
        assert.throws(() => f.api.custody());
        assert.equal(f.writes.length, 3);
    }
    return run();
}

module.exports = {simulation};
if (require.main === module) process.stdout.write(JSON.stringify(exercise()));
