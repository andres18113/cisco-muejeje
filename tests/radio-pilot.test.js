const fs = require("fs"), vm = require("vm"), assert = require("node:assert/strict");
const source = fs.readFileSync("EXTENSION/deployment/radio-pilot.js","utf8");
function fixture() {
    const models = ["AccessPoint-PT","Webcam","Motion Detector","Smoke Detector","Humiture Monitor","Temperature Monitor","Webcam"];
    const devices = "AP-01 CAM-01 MOT-01 SMK-01 HUM-01 TMP-01 CAM-02".split(" ").map((suffix,i)=>({
        name:"PILOT-ZONE-A-"+suffix,model:models[i],type:i?27:7,
        x:[500,400,500,600,400,500,600][i],y:[400,300,300,300,500,500,500][i]}));
    const uuid = n => "{12345678-1000-4000-a000-"+String(n).padStart(12,"0")+"}";
    const f = {sim:0, logs:{}, writes:[], rx:[], clients:[], lease:true, context:"A", owner:true};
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
    const env = {CM_PLAN:{profile:"radio-sample",devices,modules:[],actions:[],links:[]},
        cmClosedLease:()=>{if(!f.lease)throw Error("lost");},cmClosedContext:()=>f.context,
        cmClosedRecord:(a,k,v)=>{assert(!f.logs[k]);f.logs[k]=v;if(f.after)f.after(k);}};
    vm.runInNewContext(source,env);
    return Object.assign(f,{nodes,r,devices,tick:()=>env.cmRadioPilot(ipc,r,a)});
}
let f=fixture();
for(let i=0;i<8;i++)assert.equal(f.tick().done,false);
assert.deepEqual(f.writes,[0,1,2,3,4,5,6]);
f.rx=[1,2,3,4,5]; f.clients=[1,2,3,4,5];
f.sim=7999; assert.equal(f.tick().waitMs,250); assert(!f.logs["radio-first"]);
f.sim=8000;f.tick(); f.sim=11000;assert(f.tick().done);
for(const k of ["radio-first","radio-second"]){
    const v=f.logs[k]; assert.equal(v.verified,false);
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
    f=fixture();mutate(f);assert(f.tick().done);assert.equal(f.logs["radio-probe"].rows.length,7);
    assert.equal(f.logs["radio-baseline"].code,"INCONCLUSIVE");assert(!f.writes.length);assert.throws(f.tick,/SPENT/);
}
for(const mutate of [f=>f.owner=false,f=>f.lease=false,f=>f.context="B",
    f=>f.nodes[0].port.getObjectUuid=()=>"{12345678-1000-4000-a000-888888888888}",
    f=>f.nodes[0].proc.getOwnerDevice=()=>f.nodes[1],f=>{throw Error("io");}]){
    f=fixture();f.tick();f.after=k=>{if(k==="radio-intent-0")mutate(f);};
    assert.throws(f.tick,/CONFLICT/);assert.throws(f.tick,/SPENT/);assert(!f.writes.length);
}
f=fixture();f.fail=0;f.tick();assert.throws(f.tick,/CONFLICT/);assert.throws(f.tick,/SPENT/);
assert.deepEqual(f.writes,[0]);assert(!f.logs["radio-applied-0"]);
f=fixture();f.devices[1].x++;assert.throws(f.tick,/PLAN/);
f=fixture();f.r.role="reopen";assert.throws(f.tick,/OWNER/);
f=fixture();f.rx=[1,6];f.clients=[2];f.tick();
assert.equal(f.logs["radio-baseline"].rows[1].current,"ZERO");
assert.equal(f.logs["radio-baseline"].rows[2].receivers,0);
assert.equal(f.logs["radio-baseline"].rows[6].receivers,1);
f=fixture();f.rx=[1];f.nodes[0].ant.getReceiverAt=()=>{throw Error("private");};
assert(f.tick().done);assert.equal(f.logs["radio-baseline"].code,"INCONCLUSIVE");assert(!f.writes.length);
f=fixture();f.rx=[1];f.nodes[0].ant.getReceiverAt=()=>f.nodes[0].ant;
assert.throws(f.tick,/RECEIVER/);assert(!f.writes.length);
console.log("Radio pilot offline fixtures passed");
