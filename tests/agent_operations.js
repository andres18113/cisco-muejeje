// Run against the actual module source with a deliberately small Cisco IPC surface.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const file = path.resolve(__dirname, "../EXTENSION/agent/operations.js");
const scope = vm.createContext({});
vm.runInContext(fs.readFileSync(file, "utf8"), scope, {filename: file});
const effects = [];
const devices = [];
const links = [];
const byName = name => devices.find(d => d.getName() === name);
function device(name, type, model, x, y) {
    const ports = [];
    const dev = {
        getName: () => name, getType: () => type, getModel: () => model,
        getXCoordinate: () => x, getYCoordinate: () => y,
        setName: next => { effects.push("rename"); name = next; },
        getPort: id => ports.find(p => p.getName() === id),
        getPortCount: () => ports.length, getPortAt: i => ports[i]
    };
    function port(id) {
        return {
            getName: () => id, getOwnerDevice: () => dev, getLink: () => null,
            setDhcpClientFlag: on => effects.push([id, "dhcp", on]),
            setIpSubnetMask: (ip, mask) => effects.push([id, ip, mask]),
            setDefaultGateway: ip => effects.push([id, "gateway", ip]),
            setDnsServerIp: ip => effects.push([id, "dns", ip])
        };
    }
    ports.push(port("Eth0"), port("Eth1"));
    ports[0].getIpAddress = () => "192.0.2.3";
    ports[0].getSubnetMask = () => "255.255.255.0";
    return dev;
}
const network = {
    getDeviceCount: () => devices.length, getDeviceAt: i => devices[i],
    getDevice: byName, getLinkCount: () => links.length, getLinkAt: i => links[i]
};
const workspace = {
    addDevice(type, model, x, y) {
        effects.push("add");
        devices.push(device("PC0", type, model, x, y));
        return "PC0";
    },
    createLink(a, p, b, q, cable) {
        effects.push(["link", a, p, b, q, cable]);
        const first = byName(a).getPort(p), second = byName(b).getPort(q);
        const link = {getPort1: () => first, getPort2: () => second};
        links.push(link);
        first.getLink = second.getLink = () => link;
        return true;
    }
};
let version = "9.0.1.0858";
let factoryCalls = 0;
assert.throws(() => scope.cmOperations({}), /cmLab/);
const ops = scope.cmRegistry({
    network: () => network,
    appWindow: () => ({getVersion: () => version, getActiveWorkspace: () => ({getLogicalWorkspace: () => workspace})}),
    hardwareFactory: () => { ++factoryCalls; throw Error("unsafe factory"); }
}, true);
const create = {type: 8, model: "PC-PT", x: -1.25, y: 0, name: 'Lab "東京"'};
const pair = {device_a: create.name, port_a: "Eth1", device_b: "other", port_b: "Eth0", cable: 8100};
const endpoint = {name: create.name, port: "Eth1"};
const address = {...endpoint, address: "192.0.2.70", mask: "255.255.255.0",
    gateway: "192.0.2.1", dns: "192.0.2.2"};
const install = {name: "other", slot: "0/0", model: "HWIC-2T", power_cycle: true};
const query = {name: "other", query: "show_ip_interface_brief"};
const samples = {"topology.observe": {}, "device.create": create, "link.create": pair,
    "module.observe": {name: "other"}, "module.install": install,
    "ios.state": {name: "other"}, "ios.query": query, "ios.hostname": {name: "other", hostname: "Edge-2"},
    "endpoint.dhcp": endpoint, "endpoint.static": address};

assert.deepEqual(Object.keys(ops).sort(), Object.keys(samples).sort());
for (const [key, args] of Object.entries(samples)) {
    assert.equal(ops[key].mutates, !key.endsWith(".observe") && key !== "ios.state");
    assert.equal(ops[key].validate(args), true);
    for (const malformed of [null, [], true, "", {...args, source: "text"},
        JSON.parse(JSON.stringify(args).replace(/^\{/, '{"__proto__":null' + (Object.keys(args).length ? ',' : '')))]) {
        assert.equal(ops[key].validate(malformed), false, key);
    }
    for (const field of Object.keys(args)) {
        const partial = {...args};
        delete partial[field];
        assert.equal(ops[key].validate(partial), false);
    }
}
assert.deepEqual(effects, []);
const observe = () => JSON.parse(JSON.stringify(ops["topology.observe"].run({})));
assert.deepEqual(observe(), {devices: [], links: []});
const maker = ops["device.create"];
for (const patch of [{type: "8"}, {type: 41}, {type: -1}, {type: 1.2}, {model: ""},
    {name: "\u0000"}, {name: "a\n"}, {x: Infinity}, {y: 100001}]) {
    assert.equal(maker.validate({...create, ...patch}), false);
}
// Risk L. The W1 build and exact type/model pair must match before entry.
for (const bad of ["9.0.1", "9.0.1.0859", null, undefined, new String("9.0.1.0858")]) {
    version = bad;
    boundary(maker, create, 0, "MODEL_UNAVAILABLE");
}
version = "9.0.1.0858";
for (const [type, model] of [[0, "2911"], [1, "2960-24TT"], [8, "PC-PT"], [9, "Server-PT"]]) {
    for (const other of [0, 1, 8, 9]) {
        if (other !== type) boundary(maker, {...create, type: other, model}, 0, "MODEL_UNAVAILABLE");
    }
    for (const invalid of [model + " ", model.toLowerCase() + "x", "__proto__", "other"]) {
        boundary(maker, {...create, type, model: invalid}, 0, "MODEL_UNAVAILABLE");
    }
    // Stop at entry to verify acceptance without adding to the shared inventory.
    const stop = new Error("entered");
    assert.throws(() => maker.run({...create, type, model}, () => { throw stop; }), e => e === stop);
}
assert.equal(factoryCalls, 0);
assert.deepEqual(effects, []);
assert.equal(maker.run(create).created, true);
assert.equal(factoryCalls, 0);
assert.throws(() => maker.run(create));
assert.deepEqual(effects, ["add", "rename"]);
assert.deepEqual(observe().devices, [{...create, ports: ["Eth0=192.0.2.3/255.255.255.0", "Eth1"]}]);
devices.push(device("other", 0, "2911", 0, 0));
const linker = ops["link.create"];
assert.equal(linker.validate({...pair, cable: 8115}), false);
assert.throws(() => linker.run({...pair, port_a: "missing"}));
assert.equal(linker.run(pair).created, true);
assert.throws(() => linker.run(pair));
assert.deepEqual(effects.slice(2), [["link", create.name, "Eth1", "other", "Eth0", 8100]]);
links.push({getPort: () => devices[0].getPort("Eth0")});
assert.deepEqual(observe().links, [
    {device_a: create.name, port_a: "Eth1", device_b: "other", port_b: "Eth0"},
    {device_a: create.name, port_a: "Eth0", device_b: null, port_b: null}
]);
links.push({getPort1: () => null});
assert.throws(observe);
links.pop();
const fixed = ops["endpoint.static"];
for (const patch of [{mask: "255.0.255.0"}, {address: "01.2.3.4"}, {gateway: "1.2.3.256"}, {dns: 0}]) {
    assert.equal(fixed.validate({...address, ...patch}), false);
}
assert.throws(() => fixed.run({...address, port: "Eth2"}));
const port = devices[0].getPort("Eth1");
const setDns = port.setDnsServerIp;
delete port.setDnsServerIp;
assert.throws(() => fixed.run(address));
assert.equal(effects.length, 3);
port.setDnsServerIp = setDns;
assert.equal(fixed.run(address).configured, true);
assert.equal(ops["endpoint.dhcp"].run(endpoint).configured, true);
assert.deepEqual(effects.slice(3), [
    ["Eth1", "dhcp", false], ["Eth1", address.address, address.mask],
    ["Eth1", "gateway", address.gateway], ["Eth1", "dns", address.dns], ["Eth1", "dhcp", true]
]);

const router = devices[1];
let power = true;
const cards = [];
let added = [];
const board = {
    getPortCount: () => 3,
    getModuleType: () => 18, getSlotPath: () => "0", getModuleNameAsString: () => "None",
    getSlotCount: () => 4, getSlotTypeAt: () => 2,
    getModuleCount: () => cards.length, getModuleAt: i => cards[i]
};
const rootTypes = [18, 29, 30, 32, 2000];
const root = {
    getSlotCount: () => rootTypes.length, getSlotTypeAt: i => rootTypes[i],
    getModuleCount: () => 1, getModuleAt: () => board
};
const changes = [];
const stock = ["GigabitEthernet0/0", "GigabitEthernet0/1", "GigabitEthernet0/2", "Vlan1"];
const serial = ["Serial0/0/0", "Serial0/0/1"];
const ports = () => stock.concat(added);
router.getPortCount = () => ports().length;
router.getPortAt = i => ({getName: () => ports()[i], getLink: () => null});
router.getPower = () => power;
router.isBooting = () => false;
const linkCount = network.getLinkCount;
network.getLinkCount = () => 0;
router.setPower = on => { power = on; changes.push(on); };
router.getRootModule = () => root;
router.getDescriptor = () => { throw Error("unsafe descriptor"); };
router.addModule = (slot, type, model) => {
    changes.push([slot, type, model]);
    assert.equal(power, false);
    added = serial.slice();
    return true;
};
const addCard = ops["module.install"];
for (const slot of ["00", "", 0, "0/1", "256", "0\n"]) {
    assert.equal(addCard.validate({...install, slot}), false);
}
assert.equal(addCard.validate({...install, power_cycle: 1}), false);
assert.equal(addCard.validate(install), true);
const readModules = () => JSON.parse(JSON.stringify(ops["module.observe"].run({name: "other"})));
assert.deepEqual(readModules().modules, [{slot: "0", type: 18, model: null}]);
assert.deepEqual(readModules().slots.slice(0, rootTypes.length), rootTypes.map((type, i) => ({
    slot: String(i), type
})));
assert.deepEqual(readModules().slots[rootTypes.length], {slot: "0/0", type: 2});
assert.deepEqual(readModules().ports, stock);
assert.equal(readModules().booting, false);
for (const [obj, key, value, code] of [
    [root, "getModuleAt", null, "MODULE_UNOBSERVABLE"],
    [root, "getSlotTypeAt", 33, "MODULE_UNOBSERVABLE"],
    [root, "getSlotTypeAt", "29", "MODULE_UNOBSERVABLE"],
    [board, "getModuleType", 32, "MODULE_TYPE_UNSUPPORTED"],
    [board, "getPortCount", 2, "MODULE_TYPE_UNSUPPORTED"],
    [board, "getSlotCount", 0, "SLOT_MISSING"],
    [board, "getSlotCount", 99999, "INVALID_COUNT"],
    [board, "getSlotTypeAt", 1, "MODULE_TYPE_UNSUPPORTED"],
    [board, "getSlotPath", "0/0", "UNKNOWN_SLOT_PATH"],
    [network, "getLinkCount", 1, "MODULE_INSTALL_UNAVAILABLE"],
    [router, "isBooting", true, "MODULE_INSTALL_UNAVAILABLE"],
    [router, "isBooting", 0, "MODULE_UNOBSERVABLE"],
    [router, "getPower", false, "MODULE_INSTALL_UNAVAILABLE"],
    [router, "getPower", 1, "POWER_UNOBSERVABLE"],
    [router, "getModel", "1941", "MODULE_INSTALL_UNAVAILABLE"],
    [router, "getType", 1, "MODULE_INSTALL_UNAVAILABLE"],
    [router, "getPortCount", 3, "MODULE_INSTALL_UNAVAILABLE"]
]) {
    const old = obj[key];
    obj[key] = () => value;
    boundary(addCard, install, 0, code);
    if (code === "MODULE_UNOBSERVABLE" || code === "UNKNOWN_SLOT_PATH") {
        boundary(ops["module.observe"], {name: "other"}, 0, code);
    }
    obj[key] = old;
}
version = "9.0.1";
boundary(addCard, install, 0, "MODULE_INSTALL_UNAVAILABLE");
version = "9.0.1.0858";
boundary(addCard, {...install, power_cycle: false}, 0, "MODULE_INSTALL_UNAVAILABLE");
boundary(addCard, {...install, slot: "0"}, 0, "MODULE_INSTALL_UNAVAILABLE");
assert.throws(() => addCard.run({...install, model: "wrong"}));
assert.throws(() => addCard.run({...install, slot: "1"}));
assert.throws(() => addCard.run({...install, slot: "2"}));
assert.deepEqual(changes, []);
const add = router.addModule;
router.addModule = () => { throw new Error("native failure"); };
assert.throws(() => addCard.run(install));
assert.deepEqual(changes, [false, true]);
router.addModule = () => false;
power = false;
assert.throws(() => addCard.run(install));
assert.deepEqual(changes, [false, true]);
router.addModule = () => { power = true; throw new Error("device reset"); };
assert.throws(() => addCard.run(install));
assert.equal(power, false);
assert.deepEqual(changes, [false, true]);
power = true;
router.addModule = add;
assert.deepEqual(JSON.parse(JSON.stringify(addCard.run(install))), {applied: true, power_restored: true});
assert.throws(() => addCard.run(install));
assert.deepEqual(changes, [false, true, false, ["0/0", 2, "HWIC-2T"], true]);
const observed = ops["module.observe"].run({name: "other"});
assert.deepEqual(readModules().modules, [{slot: "0", type: 18, model: null}]);
assert.deepEqual(readModules().ports, stock.concat(serial));
assert.equal(factoryCalls, 0);
assert.equal(observed.power, true);

router.isBooting = () => false;
router.getEnableSecret = router.getEnablePassword = () => "";
const cli = [];
let hostname = "R1";
let prompt = "R1#";
let mode = "enable";
let output = "R1#";
let input = "";
const terminal = {
    getOwnerDevice: () => router, getMode: () => mode, getPrompt: () => prompt,
    getCommandInput: () => input, getOutput: () => output
};
router.getIpcTerminalLine = router.getConsoleLine = () => terminal;
router.getHostName = () => hostname;
router.setHostName = next => { cli.push(next); hostname = next; };
router.enterCommand = (cmd, commandMode) => {
    cli.push([cmd, commandMode]);
    return [0, "Interface IP-Address OK?"];
};
const show = ops["ios.query"];
const rename = ops["ios.hostname"];
for (const id of ["show running-config", "constructor", "show_ip_interface_brief\nreload"]) {
    assert.equal(show.validate({name: "other", query: id}), false);
}
for (const value of ["a\nshutdown", "-bad", "a-", "a".repeat(64), "a b"]) {
    assert.equal(rename.validate({name: "other", hostname: value}), false);
}
for (const tail of ["R1#show\n--More--", "R1#\n--More--\n%SYS-1-NOTICE: log", "Password:"]) {
    output = tail;
    assert.throws(() => show.run(query));
}
output = "R1#";
input = "conf";
assert.throws(() => show.run(query));
input = "";
mode = "global";
assert.throws(() => show.run(query));
mode = "enable";
assert.deepEqual(cli, []);
assert.equal(show.run(query).status, 0);
assert.deepEqual(cli, [["show ip interface brief", "enable"]]);
router.enterCommand = () => [2, "invalid"];
assert.throws(() => show.run(query));
router.enterCommand = () => [0, "partial\n--More--"];
assert.throws(() => show.run(query));
router.enterCommand = () => null;
assert.throws(() => show.run(query));
// Cisco's direct hostname setter leaves the old IPC prompt on active lines.
function renameScenario(fault) {
    hostname = "R1";
    prompt = output = "R1#";
    mode = "enable";
    router.enterCommand = (cmd, commandMode) => {
        cli.push([cmd, commandMode]);
        if (cmd === "hostname Edge-2") {
            hostname = "Edge-2";
            mode = fault === "wrong-mode" ? "user" : "global";
            prompt = output = fault === "stale" ? "R1(config)#" : "Edge-2(config)#";
            if (fault === "rejected") return [2, "invalid"];
        } else if (cmd === "end") {
            mode = "enable";
            prompt = output = fault === "old-end" ? "R1#" : "Edge-2#";
            if (fault === "pager") return [0, "--More--"];
        } else return [0, "Interface IP-Address OK?"];
        return [0, ""];
    };
}
const renamed = {name: "other", hostname: "Edge-2"};
renameScenario("");
assert.equal(rename.run(renamed).hostname, "Edge-2");
assert.equal(show.run(query).status, 0);
assert.deepEqual(cli.slice(1), [["hostname Edge-2", "global"], ["end", ""],
    ["show ip interface brief", "enable"]]);
// Reproduce the internal no-history logged-out line, separate from a
// visible console that is still displaying the startup dialog.
renameScenario("");
const {getOutput, ...ipcLine} = terminal;
router.getIpcTerminalLine = () => ipcLine;
router.getConsoleLine = () => ({...terminal, getOutput: () => "initial configuration dialog?"});
mode = "logout";
prompt = "";
assert.equal(rename.run(renamed).hostname, "Edge-2");
assert.equal(show.run(query).status, 0);
router.getIpcTerminalLine = router.getConsoleLine = () => terminal;
for (const fault of ["wrong-mode", "stale", "rejected", "old-end", "pager"]) {
    renameScenario(fault);
    let entered = 0;
    const before = cli.length;
    assert.throws(() => rename.run(renamed, () => { entered++; }));
    assert.equal(entered, 1);
    assert.equal(cli.length - before, ["old-end", "pager"].includes(fault) ? 2 : 1);
}
renameScenario("");
// Explicitly recreate the stale setter state for the pre-effect guards below.
hostname = "Edge-2";

// A handler may report a refusal only before crossing the effect boundary.
// Include faults with the same text as a known guard to exercise provenance.
function boundary(operation, args, starts, code) {
    let entered = 0;
    let failure;
    try {
        operation.run(args, () => { ++entered; });
    } catch (caught) {
        failure = caught;
    }
    assert.ok(failure);
    assert.equal(entered, starts);
    assert.equal(operation.refusalCode(failure), code);
}
const noEffect = [effects.length, changes.length, cli.length];
boundary(maker, create, 0, "DUPLICATE_NAME");
boundary(linker, {...pair, port_a: "bad"}, 0, "PORT_MISSING");
boundary(linker, pair, 0, "PORT_NOT_FREE");
boundary(fixed, {...address, port: "bad"}, 0, "PORT_MISSING");
boundary(addCard, install, 0, "SLOT_OCCUPIED");
input = "pending";
boundary(show, query, 0, "CONSOLE_BUSY");
input = "";
boundary(show, query, 0, "IPC_LINE_BUSY");
boundary(rename, {name: "missing", hostname: "A"}, 0, "DEVICE_MISSING");
assert.deepEqual([effects.length, changes.length, cli.length], noEffect);
assert.equal(maker.refusalCode({code: "DUPLICATE_NAME"}), null);

// Once power can change, even a successful restoration cannot undo the claim.
cards.length = 0;
added = [];
const setPower = router.setPower;
let attempted = 0;
router.addModule = () => { ++attempted; return true; };
router.setPower = () => {};
boundary(addCard, install, 1, null);
assert.equal(attempted, 0);
router.setPower = value => {
    setPower(value);
    if (!value) cards.push({
        getSlotPath: () => "0/0", getModuleType: () => 2,
        getModuleNameAsString: () => "None"
    });
};
boundary(addCard, install, 1, null);
assert.equal(attempted, 0);
assert.equal(power, true);
boundary(addCard, install, 0, "SLOT_OCCUPIED");
cards.length = 0;
router.addModule = add;
router.setPower = value => {
    setPower(value);
    if (!value) throw new Error("SLOT_OCCUPIED");
};
boundary(addCard, install, 1, null);
assert.equal(power, true);
router.setPower = setPower;
router.addModule = () => false;
boundary(addCard, install, 1, null);
assert.equal(power, true);

// Acknowledgement covers only the add call and power restoration.
// A changed module tree belongs to the independent host observation.
function acknowledge() {
    let entries = 0;
    const ack = addCard.run(install, () => { ++entries; });
    assert.equal(entries, 1);
    assert.deepEqual(JSON.parse(JSON.stringify(ack)), {applied: true, power_restored: true});
    assert.equal(power, true);
}
router.addModule = (slot, type) => {
    added = serial.slice();
    cards.push({getSlotPath: () => slot, getModuleType: () => type,
        getModuleNameAsString: () => "None"});
    return true;
};
acknowledge();
assert.equal(readModules().modules.length, 2);
cards.length = 0;
added = [];
router.addModule = add;
router.setPower = value => { if (!value) power = false; };
boundary(addCard, install, 1, null);
assert.equal(power, false);
router.setPower = setPower;
power = true;
cards.length = 0;
added = [];
for (const delta of [[], [serial[0]], [serial[1]], [...serial, "Serial0/0/2"], [serial[0], serial[0]]]) {
    router.addModule = () => { added = delta; return true; };
    acknowledge();
    added = [];
}
// The hardware may not publish serial ports until boot has completed.
let booting = false;
router.isBooting = () => booting;
router.setPower = on => {
    setPower(on);
    booting = on;
};
router.addModule = () => true;
acknowledge();
assert.equal(readModules().booting, true);
assert.deepEqual(readModules().ports, stock);
booting = false;
added = serial.slice();
assert.deepEqual(readModules().ports, stock.concat(serial));
router.addModule = add;
router.setPower = setPower;
// Native stock 2911 reports the onboard module with an empty path.
// Four counted null children are vacant only in this exact layout.
{
    const originalRoot = router.getRootModule;
    const nativeSlots = [2, 2, 2, 2];
    const occupied = i => ({
        getSlotPath: () => "0/" + i, getModuleNumber: () => i,
        getModuleType: () => 2, getModuleNameAsString: () => "None"
    });
    let fault = () => ({});
    const reads = [[], []];
    router.getRootModule = () => {
        const bad = fault();
        const onboard = {
            getSlotPath: () => "", getModuleNumber: () => 0,
            getModuleType: () => 18, getModuleNameAsString: () => "None",
            getPortCount: () => 3, getSlotCount: () => 4,
            getSlotTypeAt: i => nativeSlots[i], getModuleCount: () => 4,
            getModuleAt(i) {
                reads[Number(power)].push(i);
                return null;
            },
            ...bad.board
        };
        return {
            getSlotCount: () => 1, getSlotTypeAt: i => [18][i],
            getModuleCount: () => 1, getModuleAt: i => [onboard][i],
            ...bad.root
        };
    };
    added = [];
    const native = readModules();
    assert.deepEqual(native.modules, [{slot: "0", type: 18, model: null}]);
    assert.equal(native.onboardPorts, 3);
    assert.deepEqual(native.slots, [{slot: "0", type: 18},
        ...nativeSlots.map((type, i) => ({slot: "0/" + i, type}))]);
    assert.deepEqual(native.ports, stock);
    reads[1].length = 0;
    const start = changes.length;
    acknowledge();
    assert.deepEqual(changes.slice(start), [false, ["0/0", 2, "HWIC-2T"], true]);
    for (const indices of reads) assert.deepEqual([...new Set(indices)].sort(), [0, 1, 2, 3]);
    added = [];
    const faults = [
        {root: {getModuleAt: () => null}},
        {root: {getSlotTypeAt: () => 2}},
        {board: {getModuleNumber: () => 1}},
        {board: {getModuleNumber: () => "0"}},
        {board: {getModuleType: () => 2}},
        {board: {getPortCount: () => 2}},
        {board: {getSlotPath: () => "0/0"}},
        {board: {getModuleCount: () => 3}},
        {board: {getSlotCount: () => 5}},
        {board: {getSlotTypeAt: i => i === 3 ? 1 : 2}},
        {board: {getModuleAt: i => i === 2 ? undefined : null}},
        ...nativeSlots.map((_, index) => ({
            board: {getModuleAt: i => i === index ? occupied(i) : null}
        }))
    ];
    for (const bad of faults) {
        for (const afterOff of [false, true]) {
            fault = () => afterOff && power ? {} : bad;
            const prior = changes.length;
            let entries = 0;
            assert.throws(() => addCard.run(install, () => ++entries), error => {
                const code = addCard.refusalCode(error);
                return afterOff ? code === null : typeof code === "string";
            });
            assert.equal(entries, Number(afterOff));
            assert.deepEqual(changes.slice(prior), afterOff ? [false, true] : []);
            assert.equal(power, true);
        }
    }
    for (const path of ["", "0", "0/0", undefined]) {
        const child = {...occupied(0), getSlotPath: () => path};
        fault = () => ({board: {getModuleAt: i => i === 0 ? child : null}});
        const count = changes.length;
        boundary(addCard, install, 0, "SLOT_OCCUPIED");
        assert.equal(changes.length, count);
        added = serial.slice();
        const after = readModules();
        assert.deepEqual(after.modules[1], {slot: path === "0/0" ? path : null, type: 2, model: null});
        assert.deepEqual(after.ports, stock.concat(serial));
        added = [];
    }
    router.getRootModule = originalRoot;
    added = serial.slice();
}

assert.equal(factoryCalls, 0);
network.getLinkCount = linkCount;
const addDevice = workspace.addDevice;
workspace.addDevice = (...args) => {
    const nativeName = addDevice(...args);
    network.getDevice = name => name === "race" ? router : byName(name);
    return nativeName;
};
boundary(maker, {...create, name: "race"}, 1, null);
network.getDevice = byName;

const free = {...pair, port_a: "Eth0", port_b: "Eth1"};
workspace.createLink = () => false;
boundary(linker, free, 1, null);
port.setDhcpClientFlag = () => { throw new Error("PORT_MISSING"); };
boundary(fixed, address, 1, null);
boundary(ops["endpoint.dhcp"], endpoint, 1, null);

hostname = "R1";
router.enterCommand = () => null;
boundary(show, query, 1, null);
router.enterCommand = () => { throw new Error("CONSOLE_BUSY"); };
boundary(rename, {name: "other", hostname: "Edge-3"}, 1, null);
router.getPower = () => { throw new Error("CONSOLE_BUSY"); };
boundary(show, query, 0, null);
console.log("PASS native operations, pre-effect refusals and post-entry uncertainty");
