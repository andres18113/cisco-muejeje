// Exercise the assembled creation boundary, stopping at its first effect.
// The module probe separately checks the underlying hardware admission guard
// for a hypothetical pre-existing router, without claiming lab ownership.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const scope = vm.createContext({}, {codeGeneration: {strings: false, wasm: false}});
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), scope, {timeout: 2000});
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const uuid = i => () => "{c1000000-0000-0000-0000-" + String(i).padStart(12, "0") + "}";
const canvas = {getObjectUuid: uuid(1)};
const workspace = {getObjectUuid: uuid(2), getLogicalWorkspace: () => canvas};
const network = {
    getObjectUuid: uuid(3), getDeviceCount: () => 0, getLinkCount: () => 0,
    getDevice: () => null
};
const file = {
    getObjectUuid: uuid(4), getSavedFilename: () => "", isActivityFile: () => false,
    getWorkspace: () => workspace, getMainNetwork: () => network
};
const app = {
    getVersion: () => input.pt, getSessionId: () => "fixture",
    getActiveWorkspace: () => workspace, getActiveFile: () => file
};
const ipc = {appWindow: () => app, network: () => network};
function admission(op, args) {
    if (!op.validate(args)) return "INVALID_ARGUMENTS";
    const boundary = new Error("Simulated effect boundary");
    try {
        op.run(args, () => { throw boundary; });
    } catch (error) {
        if (error === boundary) return "REACHED_ENTRY";
        const reason = op.refusalCode(error);
        if (reason) return reason;
        throw error;
    }
    assert.fail("No pre-effect decision");
}
const creation = input.devices.map(args =>
    admission(scope.cmOperations(ipc)["lab.create"], args));
const modules = input.modules.map(({target, args}) => {
    const d = {getName: () => target.name, getType: () => target.type, getModel: () => target.model};
    const mock = {...ipc, network: () => ({...network, getDevice: () => d})};
    return admission(scope.cmRegistry(mock, true)["module.install"], args);
});
const registry = scope.cmOperations(ipc);
const linkShapes = input.links.map(args => registry["lab.connect"].validate(args));
process.stdout.write(JSON.stringify({creation, modules, linkShapes, operations: Object.keys(registry).sort()}));
