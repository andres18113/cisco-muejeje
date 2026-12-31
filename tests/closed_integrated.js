"use strict";
const fs = require("node:fs"), vm = require("node:vm"), assert = require("node:assert/strict");
const ctx = vm.createContext({ipc:{}}, {codeGeneration:{strings:false,wasm:false}});
vm.runInContext(fs.readFileSync(process.argv[2],"utf8"),ctx);
for(const name of ["cmClosedTraffic","cmClosedIot","cmRadioMac","cmRadioLeases","cmClosedDiscovery"])
    assert.equal(typeof ctx[name],"function",name);
const a={session:"s",panel:{count:0,events:[]}};
assert.throws(()=>ctx.cmClosedBegin(a,JSON.stringify({issued:Date.now(),role:"reopen",session:a.session,
    build:ctx.CM_BUILD,trial:ctx.CM_TRIAL})),/PERMIT_INVALID/);
const r={role:"deploy",filename:"",context:"blank",step:"apply",steps:[{}],position:1,
    settled:"settle-after",physical:{custody:()=>true},config:{}};
let count=0,starts=0;
ctx.cmClosedLease=()=>{};
ctx.cmClosedContext=()=>"blank";
ctx.cmClosedIot=()=>{starts++;return {poll:()=>++count===3};};
ctx.cmClosedVoicePorts=()=>assert.equal(count,3);
ctx.cmClosedPersistence=()=>({names:()=>[]});
while(count<3) {
    assert.equal(r.step,"apply");
    ctx.cmClosedAdvance(a,r);
    if(r.step==="persist")break;
}
assert.equal(starts,1);
assert.equal(r.step,"persist");
