"use strict";
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const resource = process.argv[3] === "resource";
const expectedURL = resource ? "this-sm:Interface0.htm" : "about:blank";
const opened = resource ? ["show"] : ["html","show"];
const calls = [];
const id = "owned";
const w = {
    getWebViewId: () => id,
    setHtml(text) { assert(text.includes("Network snapshot")); calls.push("html"); },
    show() { calls.push("show"); }
};
const c = vm.createContext({
    webViewManager: {
        createWebView(title, url) { assert.equal(url, expectedURL); return w; },
        getWebView(key) { assert.equal(key, id); return w; },
        closeWebView(key) { assert.equal(key, id); calls.push("closed"); }
    }
}, {codeGeneration: {strings: false, wasm: false}});
vm.runInContext(fs.readFileSync(process.argv[2],"utf8"), c);
const agent = c.cmAgent = {
    operations: {"topology.observe":{}}, version:"9.0.1.0858", state:"ready", timer:null,
    session:"private", files:{writePlainTextToFile:()=>false}
};
c.cmPanelOpen(agent);
assert.deepEqual(calls, opened);
assert(!JSON.stringify(agent.panel).includes("show"));
for(let i=1;i<=17;i++){
    c.cmPanelRecord(agent, {seq:i,name:"topology.observe",args:{name:"private"}},
        JSON.stringify({outcome:"COMPLETED",value:{devices:[{name:"private",ports:["private"]}], links:[]}}), Date.now());
}
c.cmPanelRecord(agent, {seq:18,name:"private"},JSON.stringify({outcome:"REFUSED"}),Date.now());
const text=c.cmPanelStatus();
assert(!text.includes("private"));
const summary=JSON.parse(text);
assert.equal(summary.events.length,12);
assert.equal(summary.events[0].name,"unsupported");
assert.equal(summary.devices,1);
assert.equal(summary.ports,1);
assert.equal(summary.links,0);
agent.uncertain=true;
assert.equal(JSON.parse(c.cmPanelStatus()).state,"uncertain");
c.cleanUp();
c.cleanUp();
assert.deepEqual(calls,[...opened,"closed"]);
assert.equal(JSON.parse(c.cmPanelStatus()).state,"stopped");

w.getWebViewId = () => "";
w.close = () => calls.push("direct close");
assert.throws(() => c.cmPanelOpen(agent), /Panel unavailable/);
assert.equal(agent.panel, null);
assert.equal(calls.at(-1), "direct close");

// Real startup, simulated file manager and WebView. No diagnostic can act as
// a heartbeat, carry an exception, or prevent shutdown of the owned view.
function opening(stage, fileFault, rejection) {
    let attempted = 0, otherManager = 0;
    const states = [];
    function sample() { states.push(JSON.parse(context.cmPanelStatus()).state); }
    const disk = new Map(), writes = [], closed = [];
    const fail = () => { throw Error("private failure"); };
    const files = {
        directoryExists: () => false, makeDirectory: () => true,
        writePlainTextToFile(path, text) {
            if (path.endsWith("/panel.json")) {
                writes.push(path);
                if (fileFault === "throw") fail();
                if (fileFault === "refuse") return false;
            }
            disk.set(path, text);
            return true;
        },
        getFileContents(path) {
            if (path.endsWith("/panel.json") && fileFault === "read") fail();
            return disk.get(path);
        }
    };
    const v = {
        getWebViewId() {
            sample();
            if (stage === "GET_ID") fail();
            if (stage === "ZERO_ID") return 0;
            return stage === "EMPTY_ID" ? "" : id;
        },
        close() { closed.push("direct"); },
        setHtml(html) {
            sample();
            assert(!resource);
            if (stage === "SET_HTML") fail();
            // Match the text-mode checkout read in scripts.build_agent on Windows.
            const page = fs.readFileSync("EXTENSION/panel/index.html", "utf8");
            assert.equal(html, page.replace(/\r\n/g, "\n"));
            new vm.Script(html.match(/<script>([\s\S]+)<\/script>/)[1]);
        },
        show() { sample(); if (stage === "SHOW") fail(); }
    };
    const context = vm.createContext({
        ipc: {
            systemFileManager: () => files,
            appWindow: () => ({
                getUserFolder: () => "C:/Users/Test", getVersion: () => "9.0.1.0858",
                getWebViewManager() { otherManager++; fail(); }
            })
        },
        setTimeout: () => 1, clearTimeout() {}
    });
    if (stage !== "MANAGER") context.webViewManager = {
        createWebView(...args) {
            sample();
            attempted++;
            assert.equal(this, context.webViewManager);
            assert.deepEqual(args, ["Muejeje", expectedURL, 880, 590]);
            if (rejection) throw rejection;
            if (stage === "CREATE") fail();
            return stage === "NO_VIEW" ? null : v;
        },
        getWebView: () => v,
        closeWebView(key) { closed.push(key); }
    };
    if (stage === "NO_CREATE_METHOD") delete context.webViewManager.createWebView;
    vm.runInContext(fs.readFileSync(process.argv[2],"utf8"), context);
    context.main();
    const dir = context.cmAgent.dir;
    const engine = () => JSON.parse(disk.get(dir+"/engine.json"));
    assert.equal(engine().state, "ready");
    assert.equal("stage" in engine(), false);
    if (stage === "SHOW_RETURNED") {
        assert.deepEqual(states, resource ? ["connecting","connecting","ready"] :
            ["connecting","connecting","ready","ready"]);
    }
    assert.equal(JSON.parse(context.cmPanelStatus()).state, context.cmAgent.panel ? "ready" : "unavailable");
    assert(!("panelOpening" in engine()));
    context.cleanUp();
    context.cleanUp();
    assert.equal(JSON.parse(context.cmPanelStatus()).state, "stopped");
    assert.equal(engine().state, "stopped");
    assert.equal(otherManager, 0);
    assert.equal(attempted, ["MANAGER", "NO_CREATE_METHOD"].includes(stage) ? 0 : 1);
    assert.deepEqual(writes, [dir+"/panel.json"]);
    if (!fileFault) assert.deepEqual(JSON.parse(disk.get(writes[0])), {stage});
    if (["EMPTY_ID", "ZERO_ID", "GET_ID"].includes(stage)) assert.deepEqual(closed, ["direct"]);
    else if (["SET_HTML", "SHOW", "SHOW_RETURNED"].includes(stage)) assert.deepEqual(closed, [id]);
    else assert.deepEqual(closed, []);
}

for (const stage of ["MANAGER","CREATE","NO_VIEW","GET_ID","ZERO_ID","EMPTY_ID",
    "SHOW","SHOW_RETURNED"]) opening(stage);
if (!resource) opening("SET_HTML");
for (const fileFault of ["throw","refuse","read"]) opening("SHOW_RETURNED", fileFault);

opening("NO_CREATE_METHOD");
for (const [stage, rejection] of [
    ["CREATE_PERMISSION", Error("permission denied: private URL")],
    ["CREATE_PERMISSION", Error("Insufficient security privileges")],
    ["CREATE_PERMISSION", "Not enough security privileges"],
    ["CREATE_PERMISSION", "Does not have the required security privilege"],
    ["CREATE_PERMISSION", "Security privileges not granted"],
    ["CREATE_OPAQUE", {}],
    ["CREATE_PERMISSION", "Insufficient privileges to createWebView private"],
    ["CREATE_PERMISSION", {code: "EACCES", get message() { throw Error("private"); }}],
    ["CREATE_PERMISSION", "Script Module does not have the required privilege: private"],
    ["CREATE_URL", TypeError("Invalid URL: private")],
    ["CREATE_URL", "Unsupported URL scheme: private"],
    ["CREATE_URL", {code: "ERR_INVALID_URL"}],
    ["CREATE_SIGNATURE", TypeError("No matching overloaded function createWebView private")],
    ["CREATE_SECURITY", {name: "SecurityError", message: "private"}],
    ["CREATE_OPAQUE", {get message() { throw Error("private"); }}],
    ["CREATE", Error("private URL in request for permission details")],
    ["CREATE", Error("x".repeat(256) + " invalid URL")],
    ["CREATE_OPAQUE", {toString() { throw Error("private"); }}]
]) opening(stage, null, rejection);
