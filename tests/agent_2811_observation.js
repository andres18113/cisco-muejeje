// Historical CP-SCALE observations captured module numbers and counts, but
// not slot paths. Exercise competing path hypotheses without calling a writer.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const scope = vm.createContext({}, {codeGeneration: {strings: false, wasm: false}});
vm.runInContext(fs.readFileSync(process.argv[2], "utf8"), scope, {timeout: 2000});
const input = JSON.parse(fs.readFileSync(0, "utf8"));

function card(number, path) {
    return {
        getModuleNumber: () => number,
        getSlotPath: () => path,
        getModuleNameAsString: () => "",
        getModuleType: () => number === 0 ? 18 : 1,
        getPortCount: () => number === 0 ? 2 : 4,
        getSlotCount: () => 0,
        getModuleCount: () => 0
    };
}

function observe(name, children, ports) {
    const root = {
        getSlotCount: () => 2, getSlotTypeAt: i => [18, 1][i],
        getModuleCount: () => children.length, getModuleAt: i => children[i]
    };
    const device = {
        getName: () => name, getModel: () => "2811", getType: () => 0,
        getPower: () => true, getRootModule: () => root,
        getPortCount: () => ports.length, getPortAt: i => ({getName: () => ports[i]})
    };
    const ipc = {network: () => ({getDevice: key => key === name ? device : null})};
    const op = scope.cmOperations(ipc)["module.observe"];
    assert.equal(op.mutates, false);
    assert.ok(op.validate({name}));
    try {
        return op.run({name}, () => assert.fail("Unexpected effect boundary"));
    } catch (error) {
        const code = op.refusalCode(error);
        if (!code) throw error;
        return code;
    }
}

const board = card(0, "0");
const rows = input.routers.map(name => {
    // A collection index or matching module number cannot supply a missing path.
    for (const path of ["", undefined, "0", "0/0"]) {
        assert.equal(observe(name, [board, card(1, path)], input.expanded), "UNKNOWN_SLOT_PATH");
    }
    assert.equal(observe(name, [card(0, "")], input.stock), "UNKNOWN_SLOT_PATH");
    assert.equal(observe(name, [board, null], input.stock), "MODULE_UNOBSERVABLE");
    return {
        name,
        stock: observe(name, [board], input.stock),
        expanded: observe(name, [card(1, "1"), board], input.expanded)
    };
});
process.stdout.write(JSON.stringify(rows));
