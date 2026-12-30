const fs = require("fs"), vm = require("vm"), assert = require("node:assert/strict");
const source = fs.readFileSync("EXTENSION/deployment/radio-pilot.js","utf8");
function fixture() {
    const models = ["AccessPoint-PT","Webcam","Motion Detector","Smoke Detector","Humiture Monitor","Temperature Monitor","Webcam"];
    const devices = "AP-01 CAM-01 MOT-01 SMK-01 HUM-01 TMP-01 CAM-02".split(" ").map((suffix,i)=>({
        name:"PILOT-ZONE-A-"+suffix,model:models[i],type:i?27:7,
        x:[500,400,500,600,400,500,600][i],y:[400,300,300,300,500,500,500][i]}));
    const uuid = n => "{12345678-1000-4000-a000-"+String(n).padStart(12,"0")+"}";
    const f = {sim:0, wall:1000000, logs:{}, writes:[], rx:[], clients:[], lease:true, context:"A", owner:true};
    const nodes = devices.map((d,i)=>{
        const dev = {getModel:()=>d.model,getType:()=>i?39:7};
        const port = {getName:()=>i?"Wireless0":"Port 1",getOwnerDevice:()=>dev,
            getType:()=>i?35:9,isWirelessPort:()=>true,getMacAddress:()=>"0200.0000.000"+i,
            getObjectUuid:()=>uuid(i+1),getLink:()=>ant};
        const ant = {getPort:()=>port,getReceiverCount:()=>i?0:f.rx.length,
            getReceiverAt:j=>nodes[f.rx[j]].ant,getObjectUuid:()=>uuid(i+11)};
        let s = "Default";
        const proc = {getPort:()=>port,getOwnerDevice:()=>dev,getAuthenType:()=>0,getEncryptType:()=>0,
            getSsid:()=>s,getCurrentApMac:()=>f.clients.includes(i)?"02:00:00:00:00:00":"0000.0000.0000",
            setSsid:v=>{assert.equal(f.logs["radio-intent-"+i].ssid,v); f.writes.push(i); s=v;
                if(f.fail===i)throw Error("private");}};
        const base = i?"WirelessClient":"WirelessServer";
        return Object.assign(dev,{port,ant,proc,getPort:n=>n===port.getName()?port:null,
            getProcess:n=>n===base+(i===3?"Process":"")?proc:null});
    });
    const net = {getDevice:n=>nodes.find((x,i)=>devices[i].name===n)};
    const ipc = {network:()=>net,simulation:()=>({isSimulationMode:()=>false,getCurrentSimTime:()=>f.sim})};
    const r = {role:"deploy",step:"radio",filename:"",fileAttempt:false,context:"A",
        physical:{custody:()=>f.owner,owns:(n,d)=>!!d&&net.getDevice(n)===d}};
    const a = {run:r};
    const env = {Date:{now:()=>f.wall}, CM_PLAN:{profile:"radio-sample",devices,modules:[],actions:[],links:[]},
        cmClosedLease:()=>{if(!f.lease)throw Error("lost");},cmClosedContext:()=>f.context,
        cmClosedRecord:(a,k,v)=>{assert(!f.logs[k]);f.logs[k]=v;if(f.after)f.after(k);}};
    vm.runInNewContext(source,env);
    return Object.assign(f,{nodes,r,devices,tick:()=>env.cmRadioPilot(ipc,r,a)});
}
// The probe waits ten simulated seconds after the first turn.
function warm(f) {
    assert.deepEqual({...f.tick()},{done:false,waitMs:500});
    assert.deepEqual(Object.keys(f.logs),[]);
    f.sim+=10000;
    return f;
}
let f=fixture();
f.sim=5000;assert.equal(f.tick().waitMs,500);
f.sim=14999;assert.equal(f.tick().waitMs,500);assert.deepEqual(Object.keys(f.logs),[]);
f.sim=15000;
for(let i=0;i<8;i++)assert.equal(f.tick().done,false);
assert.deepEqual(f.writes,[0,1,2,3,4,5,6]);
f.rx=[1,2,3,4,5]; f.clients=[1,2,3,4,5];
f.sim=44999; assert.equal(f.tick().waitMs,500); assert(!f.logs["radio-first"]);
f.sim=45000;assert.equal(f.tick().done,false);
f.sim=74999; assert.equal(f.tick().waitMs,500); assert(!f.logs["radio-second"]);
f.sim=75000;assert(f.tick().done);
assert.deepEqual([f.logs["radio-first"].start,f.logs["radio-second"].start],[45000,75000]);
for(const k of ["radio-first","radio-second"]){
    const v=f.logs[k]; assert.equal(v.verified,false);
    assert.deepEqual(Object.keys(v),["stage","start","end","rows","verified"]);
    assert.deepEqual(Object.keys(v.rows[0]),
        ["name","model","auth","ssidMatch","current","receivers","portType","wireless"]);
    assert.deepEqual(Array.from(v.rows.slice(1),x=>x.current+x.receivers),
        ["MATCH1","MATCH1","MATCH1","MATCH1","MATCH1","ZERO0"]);
}
assert(!JSON.stringify(f.logs).match(/0200|12345678|Default/));assert.throws(f.tick,/SPENT/);
for(const mutate of [
    f=>f.nodes[1].proc.getAuthenType=()=>4,
    f=>f.nodes[2].getProcess=()=>null,
    f=>f.nodes[3].proc.getCurrentApMac=()=>{throw Error("private");},
    f=>f.nodes[4].port.getMacAddress=()=>"ff:ff:ff:ff:ff:ff",
    f=>f.nodes[5].port.getMacAddress=f.nodes[0].port.getMacAddress,
    f=>f.nodes[0].ant.getReceiverCount=undefined,
    f=>f.nodes[0].proc.getPort=undefined
]){
    f=warm(fixture());mutate(f);assert(f.tick().done);assert.equal(f.logs["radio-probe"].rows.length,7);
    assert.equal(f.logs["radio-baseline"].code,"INCONCLUSIVE");assert(!f.writes.length);assert.throws(f.tick,/SPENT/);
}
for(const mutate of [f=>f.owner=false,f=>f.lease=false,f=>f.context="B",
    f=>f.nodes[0].port.getObjectUuid=()=>"{12345678-1000-4000-a000-888888888888}",
    f=>f.nodes[0].proc.getOwnerDevice=()=>f.nodes[1],f=>{throw Error("io");}]){
    f=warm(fixture());f.tick();f.after=k=>{if(k==="radio-intent-0")mutate(f);};
    assert.throws(f.tick,/CONFLICT/);assert.throws(f.tick,/SPENT/);assert(!f.writes.length);
}
f=warm(fixture());f.fail=0;f.tick();assert.throws(f.tick,/CONFLICT/);assert.throws(f.tick,/SPENT/);
assert.deepEqual(f.writes,[0]);assert(!f.logs["radio-applied-0"]);
f=fixture();f.devices[1].x++;assert.throws(f.tick,/PLAN/);
f=fixture();f.r.role="reopen";assert.throws(f.tick,/OWNER/);
f=warm(fixture());f.rx=[1,6];f.clients=[2];f.tick();
assert.equal(f.logs["radio-baseline"].rows[1].current,"ZERO");
assert.equal(f.logs["radio-baseline"].rows[2].receivers,0);
assert.equal(f.logs["radio-baseline"].rows[6].receivers,1);
f=warm(fixture());f.rx=[1];f.nodes[0].ant.getReceiverAt=()=>{throw Error("private");};
assert(f.tick().done);assert.equal(f.logs["radio-baseline"].code,"INCONCLUSIVE");assert(!f.writes.length);
assert.deepEqual(Array.from(f.logs["radio-baseline"].rows,x=>x.current+x.receivers),
    ["APnull",...Array(6).fill("ZEROnull")]);
f=warm(fixture());f.rx=[1];f.nodes[0].ant.getReceiverAt=()=>f.nodes[0].ant;
assert.throws(f.tick,/RECEIVER/);assert(!f.writes.length);
// An unreadable client at the baseline also prevents every change.
f=warm(fixture());let asked=0;
f.nodes[2].proc.getCurrentApMac=()=>asked++?"N/A":"0000.0000.0000";
assert(f.tick().done);assert.equal(f.logs["radio-baseline"].code,"INCONCLUSIVE");
assert.equal(f.logs["radio-baseline"].rows[2].current,"UNKNOWN");assert(!f.writes.length);

// Seven changes, five associated clients, ready for the first window.
function applied() {
    const f=warm(fixture());
    f.wall+=100000; // The later limit counts from the last change only.
    for(let i=0;i<8;i++)assert.equal(f.tick().done,false);
    f.rx=[1,2,3,4,5];f.clients=[1,2,3,4,5];
    return f;
}
const current=v=>Array.from(v.rows.slice(1),x=>x.current).join();
const five="MATCH,MATCH,MATCH,MATCH,MATCH,ZERO";
// A failing AP side keeps every client reading and is null, never zero.
for (const [getter,index,fault] of [
    ["getReceiverAt.getPort",0,a=>{a.getReceiverAt=()=>null;}],
    ["getReceiverAt.getPort",0,a=>{a.getReceiverAt=()=>{throw Error("private");};}],
    ["getReceiverAt.getPort",0,a=>{a.getReceiverAt=undefined;}],
    ["getReceiverAt.getPort",0,a=>{a.getReceiverAt=()=>({getPort:()=>null});}],
    ["getReceiverAt.getPort",3,(a,f)=>{const g=a.getReceiverAt;a.getReceiverAt=j=>j===3?null:g(j);}],
    ["getReceiverCount",null,a=>{let n=0;a.getReceiverCount=()=>n++%2?4:5;}],
    ...[7,-1,1.5,"5",null,undefined].map(v=>["getReceiverCount",null,a=>{a.getReceiverCount=()=>v;}]),
    ["getReceiverCount",null,a=>{a.getReceiverCount=()=>{throw Error("private");};}]
]) {
    f=applied();fault(f.nodes[0].ant,f);
    f.sim+=30000;assert.equal(f.tick().done,false);
    f.sim+=30000;assert(f.tick().done);
    for(const k of ["radio-first","radio-second"]){
        const v=f.logs[k];
        assert.equal(current(v),five);
        assert.ok(v.rows.every(x=>x.receivers===null),getter);
        assert.deepEqual([v.receivers,v.getter,v.index,v.verified],["UNKNOWN",getter,index,false]);
    }
    assert.deepEqual(f.writes,[0,1,2,3,4,5,6]);
    assert(!JSON.stringify(f.logs).match(/0200|12345678|Default|private/));
}
// A true zero stays zero and carries no unknown marker.
f=applied();f.rx=[];f.sim+=30000;f.tick();
assert.ok(f.logs["radio-first"].rows.every(x=>x.receivers===0));
assert.ok(!("receivers" in f.logs["radio-first"]));
// One bad client reading is unknown alone. The second window still runs.
for (const fake of [()=>"N/A",()=>7,()=>{throw Error("private");}]) {
    f=applied();f.nodes[3].proc.getCurrentApMac=fake;
    f.sim+=30000;assert.equal(f.tick().done,false);
    assert.equal(current(f.logs["radio-first"]),"MATCH,MATCH,UNKNOWN,MATCH,MATCH,ZERO");
    f.sim+=30000;assert(f.tick().done);assert(f.logs["radio-second"]);
}
// A foreign receiver keeps the readings and still stops the session.
f=applied();f.nodes[0].ant.getReceiverAt=()=>f.nodes[0].ant;f.sim+=30000;
assert.throws(f.tick,/RECEIVER/);assert.equal(current(f.logs["radio-first"]),five);
assert.ok(f.logs["radio-first"].rows.every(x=>x.receivers===null));assert.throws(f.tick,/SPENT/);
// Lost custody or a changed identity never leaves an observation.
for (const lose of [f=>f.owner=false,f=>f.lease=false,f=>f.context="B",
    f=>f.nodes[1].port.getMacAddress=()=>"0200.0000.0099"]) {
    f=applied();f.sim+=30000;lose(f);assert.throws(f.tick,/CONFLICT/);assert(!f.logs["radio-first"]);
}
// Real time ends each wait once, without a reading, change or second record.
for (const [stage,limit,make] of [["baseline",120000,()=>{const f=fixture();f.tick();return f;}],
    ["first",240000,applied],
    ["second",240000,()=>{const f=applied();f.sim+=30000;f.tick();return f;}]]) {
    f=make();const writes=f.writes.length;
    f.wall+=limit-1;assert.equal(f.tick().waitMs,500);
    f.wall+=1;assert(f.tick().done);
    assert.deepEqual({...f.logs["radio-"+stage]},{stage,code:"INCONCLUSIVE",reason:"TIMEOUT",verified:false});
    assert.equal(f.writes.length,writes);assert.throws(f.tick,/SPENT/);
}
f=fixture();f.tick();f.wall+=120000;f.lease=false;assert.throws(f.tick,/CONFLICT/);assert(!f.logs["radio-baseline"]);

// A native, callable getter can return undefined on a new station.
// This must never supply a MAC, a zero reading or a verification verdict.
for (const blank of [undefined,null,""]) {
    f=warm(fixture());
    for(const [i,node] of f.nodes.entries()) if(i) {
        const read=node.proc.getCurrentApMac;
        node.proc.getCurrentApMac=()=>f.clients.includes(i)?read():blank;
    }
    for(let i=0;i<8;i++)assert.equal(f.tick().done,false);
    assert.equal(f.logs["radio-probe"].rows[1].currentFormat,"EMPTY");
    assert.equal(f.logs["radio-baseline"].rows[1].current,"EMPTY");
    assert.deepEqual(f.writes,[0,1,2,3,4,5,6]);
    f.rx=f.clients=[1,2,3,4,5];
    f.sim+=30000;f.tick();f.sim+=30000;assert(f.tick().done);
    for(const stage of ["first","second"]) {
        assert.equal(current(f.logs["radio-"+stage]),"MATCH,MATCH,MATCH,MATCH,MATCH,EMPTY");
        assert.equal(f.logs["radio-"+stage].verified,false);
    }
}
for(const bad of [undefined,()=>"invalid",()=>false,()=>0]){
    f=warm(fixture());
    f.nodes[6].proc.getCurrentApMac=bad;
    assert(f.tick().done);
    assert.equal(f.logs["radio-baseline"].code,"INCONCLUSIVE");
    assert.equal(f.writes.length,0);
}
console.log("Radio pilot offline fixtures passed");
