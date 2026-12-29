// Exercise the assembled handlers. Never send these requests to a real workspace.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const scope = vm.createContext({}, {codeGeneration: {strings: false, wasm: false}});
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), scope, {timeout: 2000});

const port = "GigabitEthernet0/1";
const network = {getDevice: n => n === "Edge" ? device : null};
const line = {
    getOwnerDevice: () => device, getCommandInput: () => "",
    getMode: () => "enable", getPrompt: () => "Edge#", getOutput: () => "Edge#"
};
let type, prompt, fail, calls, entries;
const device = {
    isBooting: () => false, getEnableSecret: () => "", getEnablePassword: () => "",
    getName: () => "Edge", getPower: () => true, getHostName: () => "Edge",
    getType: () => type, getConsoleLine: () => line,
    getPort: id => id === port ? {getName: () => port, getOwnerDevice: () => device} : null,
    getIpcTerminalLine: () => ({
        ...line, getOutput: () => prompt, getPrompt: () => prompt, getMode: () => prompt === "Edge#" ? "enable" : "global"
    }),
    enterCommand(command, mode) {
        assert.equal(entries, 1);
        calls.push([command, mode]);
        const fault = fail(calls.length);
        if (fault !== undefined) return fault;
        if (command.startsWith("interface ")) prompt = "Edge(config-if)#";
        else if (command.startsWith("vlan ")) prompt = "Edge(config-vlan)#";
        else if (command.startsWith("ip route ")) prompt = "Edge(config)#";
        else if (command === "end") prompt = "Edge#";
        return calls.length % 2 ? {first: 0, second: ""} : [0, ""];
    }
};
// Fixed IOS tests isolate the command path from the separately exercised lab ledger.
scope.cmLab = (ipc, api) => {
    api.assertOwned = () => device;
    api.markChanged = (name, fresh) => {
        assert.equal(name, "Edge");
        assert.equal(fresh, false);
    };
    return {};
};
const ops = scope.cmOperations({network: () => network});
function reset(role) {
    type = role;
    prompt = "Edge#";
    fail = () => undefined;
    calls = [];
    entries = 0;
}
const examples = [
    ["ios.interface", 0, {port, enabled: true}, ["interface " + port, "no shutdown"]],
    ["ios.interface", 1, {port, enabled: false}, ["interface " + port, "shutdown"]],
    ["ios.address", 0, {port, address: "192.0.2.1", mask: "255.255.255.0"},
        ["interface " + port, "ip address 192.0.2.1 255.255.255.0"]],
    ["ios.vlan", 1, {vlan: 120}, ["vlan 120"]],
    ["ios.access", 1, {port, vlan: 120},
        ["interface " + port, "switchport mode access", "switchport access vlan 120"]],
    ["ios.trunk", 1, {port}, ["interface " + port, "switchport mode trunk"]],
    ["ios.route", 0, {network: "203.0.113.0", prefix: 24, next_hop: "192.0.2.2"},
        ["ip route 203.0.113.0 255.255.255.0 192.0.2.2"]],
    ["ios.route", 0, {network: "0.0.0.0", prefix: 0, next_hop: "192.0.2.2"},
        ["ip route 0.0.0.0 0.0.0.0 192.0.2.2"]]
];
for (const [name, role, fields, expected] of examples) {
    const op = ops[name];
    assert(op && op.mutates, name);
    const args = {name: "Edge", ...fields};
    const run = () => op.run(args, () => { entries++; });
    assert(op.validate(args));
    assert(!op.validate({...args, command: "reload"}));
    reset(role);
    const reply = run();
    assert.equal(reply.accepted, expected.length + 1);
    assert.deepEqual(calls, [...expected, "end"].map((cmd, i) => [cmd, i ? "" : "global"]));
    reset(role);
    prompt = "Other#";
    assert.throws(run, err => op.refusalCode(err) === "IPC_LINE_BUSY");
    assert.equal(entries, 0);
    assert.equal(calls.length, 0);
    reset(8);
    assert.throws(run, err => op.refusalCode(err) === "IOS_WRONG_ROLE");
    assert.equal(entries, 0);
    if (fields.port) {
        reset(role);
        assert.throws(() => op.run({...args, port: "GigabitEthernet0/0"}),
            err => op.refusalCode(err) === "PORT_MISSING");
        assert.equal(calls.length, 0);
    }
    for (let i = 1; i <= expected.length + 1; ++i) {
        for (const fault of [[1, ""], [2, ""], [3, ""], [4, ""], [0, "% Invalid"], null,
            [false, ""], [0, "--More--"], [0, "Username:"], [0, "[confirm]"], [0, "Password:"], [0, "[yes/no]"], [0, 124], [0, "", 1]]) {
            reset(role);
            fail = step => step === i ? fault : undefined;
            assert.throws(run, err => op.refusalCode(err) === null);
            assert.equal(entries, 1);
            assert.equal(calls.length, i);
        }
        reset(role);
        fail = step => {
            if (step === i) {
                prompt = "Elsewhere#";
                return [0, ""];
            }
        };
        assert.throws(run, err => op.refusalCode(err) === null);
        assert.equal(calls.length, i);
    }
}
for (const [name, args, expected] of JSON.parse(fs.readFileSync(0, "utf8"))) {
    assert.equal(ops[name].validate(args), expected, JSON.stringify([name, args]));
}
console.log("Agent IOS command, validation, mode drift and failure checks passed");

// Fresh devices have a console independent of the internal IPC line.
// Never supply console input, even for setup, and refuse ambiguous IPC states.
reset(0);
const address = ops["ios.address"];
const args = {name: "Edge", port, address: "192.0.2.1", mask: "255.255.255.0"};
const idle = device.getIpcTerminalLine;
device.getConsoleLine = () => ({...line, getMode: () => "user",
    getPrompt: () => "Edge>", getOutput: () => "Press RETURN to get started!"});
device.getIpcTerminalLine = () => ({...idle(), getOutput: () => prompt, getMode: () => prompt === "Edge>" ? "user" : idle().getMode()});
prompt = "Edge>";
assert.equal(address.run(args, () => entries++).accepted, 3);
assert.equal(calls[0][1], "global");
for (const fault of [
    {getCommandInput: () => "secret-test"}, {getPrompt: () => "Other>"},
    {getOutput: () => "Password:"}, {getOutput: () => "--More--"},
    {getOutput: () => "Edge#\n--More--\n%LINK-3-UPDOWN: link up"},
    {getMode: () => "global"}, {getOwnerDevice: () => ({getName: () => "Elsewhere"})}
]) {
    reset(0);
    device.getIpcTerminalLine = () => ({...idle(), ...fault});
    assert.throws(() => address.run(args, () => entries++));
    assert.equal(entries, 0);
    const state = ops["ios.state"].run({name: "Edge"});
    assert.equal(state.ipc.ready, false);
    assert(!JSON.stringify(state).includes("secret-test"));
}
for (const breakLine of [{getMode: () => "user"}, {getMode: () => "unknown"},
        {getOutput: () => "Password:\n%SYS-1-NOTICE: log"}]) {
    reset(0);
    device.getIpcTerminalLine = () => ({...idle(), getOutput: () => prompt,
        ...(calls.length ? breakLine : {})});
    assert.throws(() => address.run(args, () => entries++));
    assert.equal(calls.length, 1);
}
reset(0);
device.getIpcTerminalLine = () => ({...idle(), getOutput: () => prompt});
fail = () => { prompt = "Edge(config-if)#"; return [0, "Password:"]; };
assert.throws(() => address.run(args, () => entries++));
assert.equal(calls.length, 1);
for (const method of ["isBooting", "getEnablePassword", "getEnableSecret"]) {
    reset(0);
    const original = device[method];
    device[method] = () => method === "isBooting" ? true : "secret-test";
    assert.throws(() => address.run(args, () => entries++));
    assert.equal(entries, 0);
    device[method] = original;
}

// 9.0.1.0858, 2911 and 2960-24TT. IPC has no getOutput binding.
// Its empty prompt and logout mode are independent of the visible console.
function nativeLine(initialMode, initialPrompt) {
    return () => {
        const ipc = idle();
        delete ipc.getOutput;
        if (!calls.length) {
            ipc.getMode = () => initialMode;
            ipc.getPrompt = () => initialPrompt;
        }
        return ipc;
    };
}
for (const [mode, initialPrompt] of [["user", ""], ["logout", "Edge>"], ["", ""], ["global", ""]]) {
    reset(0);
    device.getIpcTerminalLine = nativeLine(mode, initialPrompt);
    assert.throws(() => address.run(args, () => entries++));
    assert.equal(entries, 0);
}
reset(0);
device.getIpcTerminalLine = nativeLine("logout", "");
assert.equal(ops["ios.state"].run({name: "Edge"}).ipc.mode, "logout");
assert.equal(address.run(args, () => entries++).accepted, 3);

// A 2911 returned {first:0, second:string} and intG with (config-if)#.
for (const [mode, ok] of [["intG", true], ["intF", false], ["int", false], ["intGX", false]]) {
    reset(0);
    device.getIpcTerminalLine = () => {
        const ipc = nativeLine("logout", "")();
        if (prompt.endsWith("(config-if)#")) ipc.getMode = () => mode;
        return ipc;
    };
    if (ok) assert.equal(address.run(args, () => entries++).accepted, 3);
    else {
        assert.throws(() => address.run(args, () => entries++));
        assert.equal(calls.length, 1);
    }
}
