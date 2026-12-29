// Present the real CP-SCALE inventory as a closed, synthetic Cisco network.
"use strict";
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const plan = JSON.parse(fs.readFileSync(0, "utf8"));
const byName = new Map();
const devices = plan.devices.map(d => {
    const ports = new Map();
    const dev = {
        getName: () => d.name, getModel: () => d.model, getType: () => d.type,
        getXCoordinate: () => d.x, getYCoordinate: () => d.y,
        getPortCount: () => ports.size, getPortAt: idx => Array.from(ports.values())[idx],
        getPort: name => ports.get(name)
    };
    assert(!byName.has(d.name));
    byName.set(d.name, dev);
    for (const name of d.ports) {
        assert(!ports.has(name));
        ports.set(name, {getName: () => name, getOwnerDevice: () => dev});
    }
    return dev;
});
const links = plan.links.map(l => ({
    getPort1: () => byName.get(l.device_a).getPort(l.port_a),
    getPort2: () => byName.get(l.device_b).getPort(l.port_b)
}));
const network = {
    getDeviceCount: () => devices.length, getDeviceAt: i => devices[i],
    getLinkCount: () => links.length, getLinkAt: i => links[i]
};
const scope = vm.createContext({}, {codeGeneration: {strings: false, wasm: false}});
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), scope, {timeout: 2000});
const read = scope.cmOperations({network: () => network})["topology.observe"];
assert(read.validate({}) && read.mutates === false);
const inventory = read.run({});
const length = links.length;
network.getLinkCount = () => length;
links.pop();
assert.throws(() => read.run({}));
process.stdout.write(JSON.stringify(inventory));
