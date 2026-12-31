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

// The compiled integrated entry point also requires the job sampler.
// Epoch 12,345,000 is memory slot 6172 and watch slot 1234.
const {fixture}=require("./closed_fixture.js");
for(const [name,value,reason] of [
    ["memory-6170.txt","self","MEMORY_TELEMETRY_LOST"],
    ["memory-6173.txt","self","MEMORY_TELEMETRY_LOST"],
    ["memory-6172.txt","foreign","MEMORY_TELEMETRY_LOST"],
    ["memory-drain","","MEMORY_DRAIN"],
    ["memory-warn","foreign","MEMORY_TELEMETRY_LOST"]
]){
    const f=fixture();
    if(name==="memory-drain"||name==="memory-warn") f.files.set(f.path("memory-6172.txt"),f.a.session);
    if(value==="foreign") f.files.set(f.path("memory-6171.txt"),f.a.session);
    f.files.set(f.path(name),value==="self"?f.a.session:value);
    assert.equal(f.run().code,reason);
    assert(!f.dirs.has(f.base+"/deploy.claim"));
    assert.equal(f.host.writes.length+f.saves.length,0);
}
for(const slot of [6171,6172]) {
    const f=fixture(), add=f.ws.addDevice;
    f.files.set(f.path("memory-"+slot+".txt"),f.a.session);
    f.ws.addDevice=(...args)=>{
        const result=add(...args);
        f.files.set(f.path("memory-drain"),f.a.session);
        return result;
    };
    assert.equal(f.run().code,"MEMORY_DRAIN");
    assert(f.dirs.has(f.base+"/deploy.claim"));
    assert.equal(f.host.writes.length,1);
    assert.equal(f.saves.length,0);
}

// A slow synchronous call may return long after the last pulse expired.
{
    const f=fixture();
    f.files.set(f.path("memory-drain"),f.a.session);
    assert.equal(f.run().code,"MEMORY_DRAIN");
    assert(!f.dirs.has(f.base+"/deploy.claim"));
}
