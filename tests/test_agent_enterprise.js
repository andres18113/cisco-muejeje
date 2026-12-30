// Read-only synthetic IPC. Fixture data never becomes script text.
"use strict";
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const {devices, links, request} = JSON.parse(fs.readFileSync(0, "utf8"));
const net = new Map();
for (const d of Object.values(devices)) {
    const ports = new Map();
    const device = {
        getName: () => d.name, getModel: () => d.model, getType: () => d.type,
        getXCoordinate: () => 100, getYCoordinate: () => 20,
        getPortCount: () => ports.size,
        getPortAt: i => Array.from(ports.values())[i],
        getPort: name => ports.get(name),
        getProcess(kind) {
            const owner = {getOwnerDevice: () => device};
            if (d.endpoint) {
                if (kind === "HostIpProcess") return {...owner, getDefaultGateway: () => d.endpoint.gateway};
                if (kind === "DnsClient") return {...owner, getServerIp: () => d.endpoint.dns};
            }
            if (d.flags) {
                const field = {DnsServer: "dns", HttpServer: "http", HttpsServer: "https",
                    SmtpServer: "smtp", Pop3Server: "pop3"}[kind];
                if (field) return {...owner, isEnabled: () => d.flags[field], isHttpsEnabled: () => d.flags.https};
            }
            return null;
        }
    };
    for (const name of d.ports) {
        const p = {getName: () => name, getOwnerDevice: () => device};
        if (name === d.endpoint?.port) {
            p.getIpAddress = () => d.endpoint.address;
            p.getSubnetMask = () => d.endpoint.mask;
            p.isDhcpClientOn = () => d.endpoint.dhcp;
        }
        ports.set(name, p);
    }
    net.set(d.name, device);
}
const inventory = Array.from(net.values());
const network = {
    getDeviceCount: () => inventory.length, getDeviceAt: i => inventory[i],
    getDevice: name => net.get(name),
    getLinkCount: () => links.length,
    getLinkAt(i) {
        const [a, pa, b, pb] = links[i];
        // Only the explicit one-ended fixture has the Antenna IPC surface.
        if (links[i].length === 2) {
            return {getClassName: () => "Antenna", getPort: () => net.get(a).getPort(pa)};
        }
        return {getPort1: () => net.get(a).getPort(pa), getPort2: () => net.get(b).getPort(pb)};
    }
};
if (require.main === module) {
    const scope = vm.createContext({}, {codeGeneration: {strings: false, wasm: false}});
    vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), scope, {timeout: 2000});
    const op = scope.cmOperations({network: () => network})[request.name];
    assert.equal(op.mutates, false);
    assert(op.validate(request.args));
    process.stdout.write(JSON.stringify(op.run(request.args)));
} else {
    // agent_bundle.js supplies the complete kernel and mailbox.
    module.exports = network;
}
