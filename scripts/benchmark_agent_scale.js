// Test-only IPC adapter. No access to Packet Tracer or the operator's mailbox.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(process.argv[2], "utf8");
const base = path.dirname(path.resolve(process.argv[2]));
const tick = Number(process.argv[3]);
const fixture = JSON.parse(fs.readFileSync(path.join(base, "fixture.json"), "utf8"));
const devices = new Map();
for (const row of fixture) {
    const owned = {getOwnerDevice: () => device};
    const port = {
        ...owned, getName: () => row.port, getIpAddress: () => row.address,
        getSubnetMask: () => row.mask, isDhcpClientOn: () => row.dhcp
    };
    const device = {
        getName: () => row.name,
        getPort: name => row.port === name ? port : null,
        getProcess: kind => ({
            HostIpProcess: {...owned, getDefaultGateway: () => row.gateway},
            DnsClient: {...owned, getServerIp: () => row.dns}
        })[kind]
    };
    devices.set(row.name, device);
}
const prefix = "C:/Users/Test/AppData/Local/";
function local(file) {
    assert(file.startsWith(prefix));
    const target = path.resolve(base, file.slice(prefix.length));
    assert(target.startsWith(base + path.sep));
    return target;
}
const files = {
    directoryExists: f => fs.existsSync(local(f)),
    makeDirectory(f) { fs.mkdirSync(local(f), {recursive: true}); return true; },
    writePlainTextToFile(f, body) { fs.writeFileSync(local(f), body); return true; },
    fileExists: f => fs.existsSync(local(f)),
    getFileSize: f => fs.statSync(local(f)).size,
    getFileContents: f => fs.readFileSync(local(f), "utf8"),
    getFilesInDirectory: f => fs.readdirSync(local(f))
};
const app = {
    getUserFolder: () => "C:/Users/Test/Cisco Packet Tracer 9.0.1",
    getVersion: () => "9.0.1.0858"
};
const net = {getDevice: name => devices.get(name)};
const context = vm.createContext({
    ipc: {appWindow: () => app, systemFileManager: () => files, network: () => net},
    setTimeout: (fn, delay) => setTimeout(fn, tick || delay), clearTimeout
}, {codeGeneration: {strings: false, wasm: false}});
vm.runInContext(source, context, {timeout: 2000});
context.main();
const read = context.cmAgent.operations["endpoint.batch"];
assert(read && !read.mutates, "Missing read-only endpoint.batch");
const first = {name: fixture[0].name, port: fixture[0].port};
const missing = {name: "missing", port: "bad"};
const max = Array.from({length: 128}, (_, i) => ({name: String(i), port: "FastEthernet0"}));
assert(read.validate({targets: max}));
for (const targets of [[], [first, first], [first, {...missing, command: "x"}],
    [...max, first], [{...first, name: "\n"}], [{...first, port: null}]]) {
    assert(!read.validate({targets}));
}
const rows = read.run({targets: [missing, first]}).results;
assert.equal(rows.length, 2);
assert.deepEqual(JSON.parse(JSON.stringify(rows[0])), {...missing, error: "UNOBSERVABLE"});
assert.deepEqual(JSON.parse(JSON.stringify(rows[1])), fixture[0]);
fs.writeFileSync(path.join(base, "ready"), "ready");
setTimeout(() => context.cleanUp(), 300000).unref();
