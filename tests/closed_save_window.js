// Save once on a fresh supervisor window. Never combine this hint with
// another session or let it grant permission to write an existing file.
"use strict";
const fs = require("node:fs"), vm = require("node:vm"), assert = require("node:assert/strict");
const plan = JSON.parse(fs.readFileSync(0, "utf8"));
assert.equal(plan.profile, "full");
function fixture() {
    let now = 1800000000000, owned = true, current = "", checked = 0;
    const files = new Map(), labels = [], saves = [];
    const ctx = vm.createContext({CM_PLAN:plan, Date:{now:()=>now}}, {codeGeneration:{strings:false,wasm:false}});
    for (const file of ["session", "runner"]) {
        vm.runInContext(fs.readFileSync("EXTENSION/deployment/"+file+".js","utf8"), ctx);
    }
    ctx.cmClosedGraph = () => checked++;
    ctx.cmClosedContext = () => current;
    ctx.cmClosedRecord = (_,key) => labels.push(key);
    ctx.cmRead = (_,path) => files.get(path);
    const a = {session:"f".repeat(32), state:"ready", dir:"session", panel:{count:0, events:[]},
        files:{fileExists:k=>files.has(k), directoryExists:()=>false, getFileSize:k=>files.get(k).length},
        app:{getActiveFile:()=>({getSavedFilename:()=>""}), fileSaveAsAsync:k=>saves.push(k)}};
    const r = {step:"save",context:"",filename:"",target:"result.pkt",role:"deploy",seq:19,position:0,
        issued:now,deadline:now+60000,lastClock:now,physical:{custody:()=>owned,snapshot:()=>({})}};
    ctx.cmAgent=a;
    files.set("session/watch-"+Math.floor(now/10000)+".txt", a.session);
    return {labels,saves,files,r,ctx,a, tick:()=>ctx.cmClosedAdvance(a,r),
        acknowledge:(id=a.session,time=now)=>files.set("session/save-watch.txt",id+":"+time),
        advance:t=>{now+=t;}, lose:()=>{owned=false;}, change:()=>{current="another";},
        checks:()=>checked};
}
{
    const f=fixture();
    for(let i=0;i<4;i++){assert.equal(f.tick(),100); f.advance(100);}
    assert.deepEqual(f.labels,["before-save"]);
    assert.equal(f.checks(),1);
    f.acknowledge();
    assert.equal(f.tick(),20);
    assert.equal(f.r.step,"file");
    f.tick();
    assert.deepEqual(f.saves,["result.pkt"]);
    assert.deepEqual(f.labels,["before-save","attempt-20"]);
}
for(const [mutate,code] of [
    [f=>f.acknowledge("e".repeat(32)),/SAVE_WINDOW_CONFLICT/],
    [f=>f.acknowledge(undefined,1799999999999),/SAVE_WINDOW_CONFLICT/],
    [f=>f.acknowledge(undefined,1800000000005),/SAVE_WINDOW_CONFLICT/],
    [f=>f.acknowledge(undefined,1),/SAVE_WINDOW_CONFLICT/],
    [f=>f.advance(2500),/SAVE_ACK_EXPIRED/],
    [f=>f.advance(35000),/SAVE_ACK_EXPIRED/],
    [f=>f.lose(),/INVENTORY_CHANGED/],
    [f=>f.change(),/LOST_WORKSPACE/],
    [f=>f.files.set("result.pkt","old"),/SAVE_CONFLICT/],
    [f=>f.files.set("session/cancel",""),/SUPERVISION_LOST/],
    [f=>f.files.delete("session/watch-180000000.txt"),/SUPERVISION_LOST/]
]){
    const f=fixture();
    f.tick(); f.acknowledge(); mutate(f);
    assert.throws(f.tick,code);
    assert.deepEqual(f.saves,[]);
}
{
    const f=fixture();
    f.tick();
    f.acknowledge();
    f.r.physical.custody=()=>{ f.advance(5000); return true; };
    assert.throws(f.tick,/SAVE_ACK_EXPIRED/);
    assert.equal(f.r.fileAttempt,undefined);
    assert.deepEqual(f.saves,[]);
}
const early=fixture();
early.acknowledge();
assert.throws(early.tick,/SAVE_WINDOW_CONFLICT/);
assert.deepEqual(early.saves,[]);

// A valid supervisor acknowledgement cannot override a drain observed
// while the final save target is being checked.
for(const drain of [false,true]) {
    const f=fixture();
    f.ctx.cmClosedIot=()=>{};
    f.files.set("session/memory-900000000.txt",f.a.session);
    f.a.files.getFileContents=k=>f.files.get(k);
    f.tick();
    f.acknowledge();
    f.a.files.directoryExists=()=>{
        if(drain)f.files.set("session/memory-drain",f.a.session);
        return false;
    };
    if(drain){
        assert.throws(f.tick,/MEMORY_DRAIN/);
        assert.equal(f.r.fileAttempt,undefined);
        assert.deepEqual(f.saves,[]);
    }else{
        f.advance(500);
        assert.equal(f.tick(),20);
        assert.deepEqual(f.saves,["result.pkt"]);
    }
}
