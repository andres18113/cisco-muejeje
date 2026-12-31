// Independent station-to-BSSID readings, never derived from SSID write receipts.
const assert = require("node:assert/strict"), fs = require("node:fs"), vm = require("node:vm");
const source = fs.readFileSync("EXTENSION/deployment/radio-pilot.js","ascii");
const plan = JSON.parse(fs.readFileSync(0,"utf8"));
assert.equal(plan.profile,"radio-cross");
function fixture() {
    const f = {sim:0, live:true, log:{}, writes:[], rx:[[],[]], selected:[]};
    const uuid = n => "{12345678-1000-4000-a000-"+String(n).padStart(12,"0")+"}";
    const nodes = plan.devices.map((d,i)=>{
        const device = {getPower:()=>true,getGlobalXPhysicalWS:()=>42.51234,getGlobalYPhysicalWS:()=>NaN,getModel:()=>d.model,getType:()=>i<2?7:39};
        const port = {getName:()=>i<2?"Port 1":"Wireless0",getOwnerDevice:()=>device,
            getType:()=>i<2?9:13,isWirelessPort:()=>true,getMacAddress:()=>"0200.0000.000"+i,
            isPortUp:()=>true,isProtocolUp:()=>{throw Error("sensitive");},
            getObjectUuid:()=>uuid(i+1),getLink:()=>antenna};
        const antenna = {getPort:()=>port,getReceiverCount:()=>i<2?f.rx[i].length:0,
            getReceiverAt:j=>nodes[f.rx[i][j]].antenna,getObjectUuid:()=>uuid(i+11)};
        let ssid="Factory";
        const proc = {getPort:()=>port,getOwnerDevice:()=>device,getAuthenType:()=>0,getEncryptType:()=>0,
            getSsid:()=>ssid,getCurrentApMac:()=>f.selected[i]===undefined?undefined:"0200.0000.000"+f.selected[i],
            getRadioBand:()=>1,getStandardChannel:()=>6,getNetworkType:()=>0,getCurrentNetworkCount:()=>2,
            setSsid:s=>{assert.equal(f.log["radio-intent-"+i].ssid,s);f.writes.push(s);ssid=s;
                if(f.fail===i)throw Error("sensitive");}};
        return Object.assign(device,{port,antenna,proc,getPort:n=>n===port.getName()?port:null,
            getProcess:n=>n===(i<2?"WirelessServer":"WirelessClient")?proc:null});
    });
    const net = {getDevice:n=>nodes[plan.devices.findIndex(x=>x.name===n)]};
    const ipc = {network:()=>net,simulation:()=>({isSimulationMode:()=>false,getCurrentSimTime:()=>f.sim})};
    const r = {role:"deploy",step:"radio",filename:"",fileAttempt:false,context:"C",
        physical:{custody:()=>f.live,owns:(n,d)=>!!d&&net.getDevice(n)===d}};
    const a = {run:r};
    const env = {CM_PLAN:plan,cmClosedLease:()=>{if(!f.live)throw Error("lost");},cmClosedContext:()=>"C",
        cmClosedRecord:(a,k,v)=>{assert(!f.log[k]);f.log[k]=v;if(f.after)f.after(k);}};
    vm.runInNewContext(source,env);
    f.tick=()=>env.cmRadioPilot(ipc,r,a);
    f.nodes=nodes;
    f.tick();f.sim=10000;
    return f;
}
function applied(){
    const f=fixture();
    for(let j=0;j<9;j++)assert.equal(f.tick().done,false);
    assert.deepEqual(f.writes,["A","B","A","A","A","A","A","B"].map(x=>"PT-PILOT-"+x));
    f.selected=[,,0,0,0,0,0,1];
    f.rx=[[2,3,4,5,6],[7]];
    return f;
}
let f=applied();
for(const [stage,t] of [["first",40000],["second",70000]]){
    f.sim=t-1;assert.equal(f.tick().waitMs,500);
    f.sim=t;assert.equal(f.tick().done,stage==="second");
    const v=f.log["radio-"+stage];
    assert.equal(v.verified,false);
    assert.deepEqual(Array.from(v.rows.slice(2),x=>x.current+x.receiversA+x.receiversB),
        ["A10","A10","A10","A10","A10","B01"]);
    assert.deepEqual({...v.rows[2].diagnostics},{isPortUp:true,isProtocolUp:null,getRadioBand:1,
        getStandardChannel:6,getNetworkType:0,getCurrentNetworkCount:2,powered:true,portPower:null,x:42.512,y:null});
    for (const ap of v.rows.slice(0,2)) {
        assert.equal(ap.diagnostics.getCurrentNetworkCount,null);
        assert.equal(ap.diagnostics.powered,true);
        assert.equal(ap.diagnostics.x,42.512);
    }
}
assert.throws(f.tick,/SPENT/);
assert(!JSON.stringify(f.log).match(/0200|12345678|sensitive|Factory/));
f=applied();f.rx=[[1,2,3,4,5,6,7],[0,2,3,4,5,6,7]];
f.selected[2]=1;f.selected[7]=undefined;f.sim=40000;f.tick();
let rows=f.log["radio-first"].rows;
assert.equal(rows[2].current,"B");assert.equal(rows[7].current,"EMPTY");
assert.equal(rows[7].receiversA,1);assert.equal(rows[7].receiversB,1);
f.nodes[1].antenna.getReceiverAt=()=>{throw Error("sensitive");};f.sim=70000;f.tick();
rows=f.log["radio-second"].rows;
assert.equal(rows[2].receiversB,null);assert.equal(rows[2].receiversA,1);
f=fixture();f.nodes[1].port.getMacAddress=f.nodes[0].port.getMacAddress;
assert(f.tick().done);assert.equal(f.writes.length,0);
f=fixture();f.fail=1;f.tick();f.tick();assert.throws(f.tick,/CONFLICT/);
assert.throws(f.tick,/SPENT/);assert.equal(f.writes.length,2);
f=fixture();f.after=k=>{if(k==="radio-intent-1")f.live=false;};
f.tick();f.tick();assert.throws(f.tick,/CONFLICT/);assert.equal(f.writes.length,1);
f=applied();f.nodes[1].port.getMacAddress=()=>"0200.0000.0011";f.sim=40000;
assert.throws(f.tick,/IDENTITY/);assert(!f.log["radio-first"]);
f=fixture();f.nodes[0].antenna.getReceiverCount=undefined;
assert.equal(f.tick().done,false);
assert.equal(f.log["radio-baseline"].rows[2].receiversA,null);
assert.equal(f.log["radio-baseline"].rows[2].receiversB,0);
f=fixture();f.nodes[7].proc.getCurrentApMac=undefined;
assert(f.tick().done);assert.equal(f.writes.length,0);
f=applied();f.rx[1]=[1];f.sim=40000;
assert.throws(f.tick,/RECEIVER/);assert.throws(f.tick,/SPENT/);
console.log("Radio-cross synthetic fixtures passed");
