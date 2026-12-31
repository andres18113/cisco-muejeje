"use strict";
// Exercise the compiled registry with fixed, typed service responses.
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const scope = vm.createContext({}, {codeGeneration: {strings: false, wasm: false}});
for (const file of process.argv.slice(2)) {
    vm.runInContext(fs.readFileSync(file, "utf8"), scope, {filename: file});
}
const effects = [];
let name = "S1";
let model = "Server-PT";
let owner = {};
const table = {};
const device = {
    getName: () => name, getModel: () => model,
    getProcess: key => table[key] || null,
    getPort: key => key === "Eth1" ? port : null
};
owner = device;
const port = {
    getName: () => "Eth1", getOwnerDevice: () => device,
    getIpAddress: () => "192.0.2.3", getSubnetMask: () => "255.255.255.0",
    isDhcpClientOn: () => false
};
const processOwner = () => owner;
table.HostIpProcess = {getOwnerDevice: processOwner, getDefaultGateway: () => "192.0.2.1"};
table.DnsClient = {getOwnerDevice: processOwner, getServerIp: () => "192.0.2.2"};
for (const key of ["HttpServer", "HttpsServer", "DnsServer", "SmtpServer", "Pop3Server"]) {
    let enabled = false;
    const write = flag => { effects.push(key); enabled = flag; };
    table[key] = {getOwnerDevice: processOwner, isEnabled: () => enabled, setEnable: write};
    if (key === "HttpsServer") {
        table[key].isEnabled = () => { throw new Error("Wrong protocol"); };
        table[key].isHttpsEnabled = () => enabled;
        table[key].setHttpsEnable = write;
    }
}
let record = null;
Object.assign(table.DnsServer, {
    isDomainNameExisted: key => Boolean(record && record.name === key),
    getARecordWithAddress: (key, ip) => record && record.name === key && record.ipAddress === ip ? record : null,
    addARecordToNameServerDb: (key, ip) => {
        effects.push("add"); record = {name: key, ipAddress: ip}; return true;
    }
});
const pool = {
    getDhcpPoolName: () => "LAN", getNetworkAddress: () => "192.0.2.0",
    getSubnetMask: port.getSubnetMask, getDefaultRouter: table.HostIpProcess.getDefaultGateway,
    getDnsServerIp: table.DnsClient.getServerIp, getStartIp: () => "192.0.2.10",
    getEndIp: () => "192.0.2.15", getMaxUsers: () => 6
};
const dhcp = {
    getOwnerDevice: processOwner, isEnable: () => true,
    getPool: key => key === "LAN" ? pool : null
};
table.DhcpServerMain = {
    getOwnerDevice: processOwner,
    getDhcpServerProcessByPortName: key => key === "Eth1" ? dhcp : null
};
const ipc = {network: () => ({getDevice: key => key === name ? device : null})};
// Keep actual validation and service handlers. Replace only the lab ledger.
let admitted = false;
scope.cmLab = (ipc, api) => {
    api.markChanged = (requested, fresh) => {
        assert.equal(requested, name);
        assert.equal(fresh, false);
    };
    api.assertOwned = requested => {
        api.requireFact(admitted && requested === name, "LAB_NOT_OWNED");
        return device;
    };
    return {};
};
const ops = scope.cmOperations(ipc);
const reads = ["endpoint.observe", "service.observe", "dns.observe", "dhcp.pool.observe"];
for (const key of reads) assert.equal(ops[key].mutates, false);
for (const key of ["service.enable", "dns.add"]) assert.equal(ops[key].mutates, true);
function read(op, args) {
    assert(ops[op].validate(args));
    return JSON.parse(JSON.stringify(ops[op].run(args, () => assert.fail("Unexpected write"))));
}
const endpoint = {name, port: "Eth1"};
assert.deepEqual(read("endpoint.observe", endpoint), {
    ...endpoint, address: "192.0.2.3", mask: "255.255.255.0",
    gateway: "192.0.2.1", dns: "192.0.2.2", dhcp: false
});
assert.throws(() => read("endpoint.observe", {...endpoint, port: "Eth0"}));
owner = {getName: () => "Other"};
assert.throws(() => read("endpoint.observe", endpoint));
owner = device;
const target = {...endpoint, pool: "LAN"};
assert.deepEqual(read("dhcp.pool.observe", target), {
    ...target, enabled: true, present: true, network: "192.0.2.0", mask: "255.255.255.0",
    gateway: "192.0.2.1", dns: "192.0.2.2", start: "192.0.2.10", end: "192.0.2.15", users: 6
});
assert.equal(read("dhcp.pool.observe", {...target,pool: "missing"}).present, false);
dhcp.getPool = () => undefined;
assert.throws(() => read("dhcp.pool.observe", target));
for (const service of ["http", "https", "dns", "smtp", "pop3"]) {
    assert.deepEqual(read("service.observe", {name,service}), {name,service,enabled:false});
}
assert.equal(effects.length, 0);
for (const service of ["smtp", "pop3", "dhcp", "__proto__", "toString", null]) {
    assert.equal(ops["service.enable"].validate({name,service}), false);
}
assert.equal(ops["service.observe"].validate({name,service:"http", password:"no"}), false);
const item = {name, hostname: "pc-a.lab", address: "192.0.2.8"};
for (const hostname of ["x.", "x..y", "-x", "x-y-", "1.2.3.4", "a".repeat(64)]) {
    assert.equal(ops["dns.add"].validate({...item,hostname}), false);
}
for (const address of ["0.0.0.0", "10.1.02.3", "127.0.0.1", "224.0.0.1", "::", "x"]) {
    assert.equal(ops["dns.add"].validate({...item,address}), false);
}
assert.equal(read("dns.observe", item).present, false);
function refused(key, args, reason) {
    const before = effects.length;
    assert.throws(() => ops[key].run(args, () => effects.push("enter")),
        err => ops[key].refusalCode(err) === reason);
    assert.equal(effects.length, before);
}
const enable = {name, service:"http"};
refused("service.enable", enable, "LAB_NOT_OWNED");
refused("dns.add", item, "LAB_NOT_OWNED");
admitted = true;
model = "PC-PT";
refused("service.enable", enable, "SERVER_REQUIRED");
refused("dns.add", item, "SERVER_REQUIRED");
model = "Server-PT";
const http = table.HttpServer;
table.HttpServer = null;
refused("service.enable", enable, "SERVICE_UNAVAILABLE");
table.HttpServer = {...http, isEnabled: () => 1};
refused("service.enable", enable, "SERVICE_UNREADABLE");
table.HttpServer = http;
const write = (op,args) => ops[op].run(args, () => effects.push("enter"));
for (const service of ["http", "https", "dns"]) {
    const args = {name, service};
    assert(ops["service.enable"].validate(args));
    assert.equal(write("service.enable", args).changed, true);
    assert.equal(read("service.observe", args).enabled, true);
    assert.equal(write("service.enable", args).changed, false);
}
assert.equal(write("dns.add", item).changed, true);
assert.equal(read("dns.observe", item).present, true);
assert.equal(write("dns.add", item).changed, false);
refused("dns.add", {...item,address:"192.0.2.9"}, "DNS_CONFLICT");
assert.deepEqual(effects, ["enter", "HttpServer", "enter", "HttpsServer",
    "enter", "DnsServer", "enter", "add"]);
for (const wrong of [undefined, true, {}, {name:"other.lab",ipAddress:item.address}]) {
    table.DnsServer.getARecordWithAddress = () => wrong;
    refused("dns.add", item, "SERVICE_UNREADABLE");
}
table.HttpServer = {...http, isEnabled: () => false};
assert.throws(() => write("service.enable",enable),
    err => ops["service.enable"].refusalCode(err) === null);
assert.deepEqual(effects.slice(-2), ["enter", "HttpServer"]);
