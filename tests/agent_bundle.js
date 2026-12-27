"use strict";
// The real bundle runs in a separate process with no browser or legacy helpers.
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const assert = require("node:assert/strict");
const source = fs.readFileSync(process.argv[2], "utf8");
const base = path.dirname(process.argv[2]);
const prefix = "C:/Users/Test/AppData/Local/";
function local(file) {
    assert(file.startsWith(prefix));
    const target = path.resolve(base, file.slice(prefix.length));
    assert(target.startsWith(base + path.sep));
    return target;
}
const files = {
    directoryExists: f => fs.existsSync(local(f)),
    makeDirectory(f) { fs.mkdirSync(local(f), {recursive:true}); return true; },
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
const network = process.argv[4] === "enterprise"
    ? require("./test_agent_enterprise.js")
    : { getDevice: () => null, getDeviceCount: () => 0, getLinkCount: () => 0 };
const context = vm.createContext({
    ipc: {appWindow: () => app, systemFileManager: () => files, network: () => network},
    _ScriptModule: { getScriptCode: id => id === "main.js" ? source : "" },
    setTimeout, clearTimeout
}, {codeGeneration: {strings: false, wasm: false}});
const isolated = process.argv[3] === "isolated";
if (isolated) {
    // The native read-only run succeeded without script readback. Also make
    // legacy access fatal even when a handler tries to catch a missing global.
    delete context._ScriptModule;
    for (const name of [
        "htmlWindow", "runCode", "reportResult", "allModuleTypes", "installMcpHelpers",
        "lwAddDevice", "lwAddLink", "addDevice", "addLink", "configureIosDevice",
        "configurePcIp", "configurePcIpv6", "addModule", "swapLaptopToWireless", "$se"
    ]) {
        Object.defineProperty(context, name, {
            get() { process.exit(86); }, set() { process.exit(86); }
        });
    }
}
vm.runInContext(source, context, {timeout: 2000});
context.main();
assert(context.cmAgent);
const folder = local(context.cmAgent.dir);
if (isolated) assert(!fs.existsSync(path.join(folder, "loaded.txt")));
else assert.equal(fs.readFileSync(path.join(folder, "loaded.txt"), "utf8"), source);
assert.equal(JSON.parse(fs.readFileSync(path.join(folder, "engine.json"))).state, "ready");
if (isolated || process.argv[3] === "serve") {
    console.log("ready");
    setTimeout(() => context.cleanUp(), 30000).unref();
} else {
    context.cleanUp();
    assert.equal(JSON.parse(fs.readFileSync(path.join(folder, "engine.json"))).state, "stopped");
}
