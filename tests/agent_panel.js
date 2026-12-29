"use strict";
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const calls = [];
const id = "owned";
const w = {
    getWebViewId: () => id,
    setHtml(text) { assert(text.includes("Network snapshot")); calls.push("html"); },
    show() { calls.push("show"); }
};
const c = vm.createContext({
    webViewManager: {
        createWebView(title, url) { assert.equal(url, "about:blank"); return w; },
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
assert.deepEqual(calls, ["html","show"]);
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
assert.deepEqual(calls,["html","show","closed"]);
assert.equal(JSON.parse(c.cmPanelStatus()).state,"stopped");

w.getWebViewId = () => "";
w.close = () => calls.push("direct close");
assert.throws(() => c.cmPanelOpen(agent), /Panel unavailable/);
assert.equal(agent.panel, null);
assert.equal(calls.at(-1), "direct close");
