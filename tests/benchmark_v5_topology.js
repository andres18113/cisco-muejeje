// Run only the tracked V5 file tick on a disposable CP-SCALE fixture.
// The public topology adapter emits a single constant, argument-free read.
// Reject every other byte sequence before V5's evaluator can receive it.
"use strict";
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const network = require("./test_agent_enterprise.js");

const queryDigest = "9bb0d4b7663f95218fa8df15b2e822c48db1f3d2229c0935b73800d50db11698";
const directory = "synthetic-v5";
fs.mkdirSync(directory, {mode: 0o700});

function local(file) {
    assert.match(file, /^synthetic-v5\/(?:alive\.txt|req_\d+_[a-f0-9]{8}_\d+\.js|res_\d+_[a-f0-9]{8}_\d+\.txt)$/);
    return file;
}

const files = {
    directoryExists: f => f === directory,
    getFilesInDirectory(f) {
        assert.equal(f, directory);
        return fs.readdirSync(f);
    },
    getFileContents(f) {
        const bytes = fs.readFileSync(local(f));
        if (crypto.createHash("sha256").update(bytes).digest("hex") !== queryDigest) {
            // A thrown error could be swallowed by fileBridgeTick.
            process.exit(86);
        }
        return bytes.toString("utf8");
    },
    getFileModificationTime: f => fs.statSync(local(f)).mtimeMs / 1000,
    writePlainTextToFile(f, body) { fs.writeFileSync(local(f), body); return true; },
    removeFile(f) { fs.rmSync(local(f), {force: true}); return true; }
};
const source = path.resolve(__dirname, "../EXTENSION/script-engine/main.js");
const context = vm.createContext({
    ipc: {systemFileManager: () => files, network: () => network},
    setTimeout, clearTimeout
});
vm.runInContext(fs.readFileSync(source, "utf8"), context, {timeout: 2000});
assert.equal(context.FILE_BRIDGE_TICK_IDLE_MS, 1500);
assert.equal(context.FILE_BRIDGE_TICK_FAST_MS, 250);
context._fileBridgeDir = directory;
context.startFileBridge();
setTimeout(() => process.exit(87), 30000).unref();
