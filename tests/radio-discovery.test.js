// Independent station-to-BSSID readings, never derived from SSID write receipts.
const assert = require("node:assert/strict"), fs = require("node:fs"), vm = require("node:vm");
const source = ["radio-pilot","radio-discovery"].map(k=>
    fs.readFileSync("EXTENSION/deployment/"+k+".js","ascii")).join("\n");
const plan = JSON.parse(fs.readFileSync(0,"utf8"));
assert.equal(plan.profile,"radio-discovery");
function fixture() {
    const f = {wall:10000,channel:0, networks:0, effects:[],sim:0, live:true, log:{}, writes:[], rx:[[],[]], selected:[]};
    const uuid = n => "{12345678-1000-4000-a000-"+String(n).padStart(12,"0")+"}";
    function effect(k, i) {
        const receipt=f.log["discovery-"+k+"-intent"];
        assert.equal(receipt.name, plan.devices[i].name);
        assert.equal(receipt.experiment,"e0754330528a34996b3247c2e6899bccfe9309f86eb6e9cc7a0ca007fd818e32");
        f.effects.push(k);
        if (f.failEffect===k) throw Error("uncertain");
    }
    const nodes = plan.devices.map((d,i)=>{
        let x=i===0?1269.51:1224.51, y=i===0?1236.93:1232;
        const device = {getPower:()=>true,getGlobalXPhysicalWS:()=>x,getGlobalYPhysicalWS:()=>y,
            moveByInPhysicalWS(dx,dy){assert.equal(i,2);effect("move",i);
                if(f.moveFalse)return false;
                if(!f.moveIgnored){x+=dx;y+=dy;}return true;},getModel:()=>d.model,getType:()=>i<2?7:39};
        const port = {getName:()=>i<2?"Port 1":"Wireless0",getOwnerDevice:()=>device,
            getType:()=>i<2?9:13,isWirelessPort:()=>true,getMacAddress:()=>"0200.0000.000"+i,
            isPowerOn:()=>true,isPortUp:()=>true,isProtocolUp:()=>true,
            getObjectUuid:()=>uuid(i+1),getLink:()=>antenna};
        const antenna = {getPort:()=>port,getReceiverCount:()=>i<2?f.rx[i].length:0,
            getReceiverAt:j=>nodes[f.rx[i][j]].antenna,getObjectUuid:()=>uuid(i+11)};
        let ssid="Factory";
        const proc = {getPort:()=>port,getOwnerDevice:()=>device,getAuthenType:()=>0,getEncryptType:()=>0,
            getSsid:()=>ssid,getCurrentApMac:()=>f.selected[i]===undefined?undefined:"0200.0000.000"+f.selected[i],
            getRadioBand:()=>0,getStandardChannel:()=>i===1?f.channel:0,getNetworkType:()=>i<2?3:7,
            getCurrentNetworkCount:()=>i===7?f.networks:0,
            setStandardChannel(v){assert.equal(i,1);assert.equal(v,5);effect("channel",i);if(!f.ignore)f.channel=v;},
            resetAllAssociations(){assert.equal(i,0);effect("reset",i);},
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
    const env = {Date:{now:()=>f.wall},CM_PLAN:plan,cmClosedLease:()=>{if(!f.live)throw Error("lost");},cmClosedContext:()=>"C",
        cmClosedRecord:(a,k,v)=>{assert(!f.log[k]);f.log[k]=v;if(f.after)f.after(k);}};
    vm.runInNewContext(source,env);
    f.tick=()=>env.cmRadioPilot(ipc,r,a);
    f.nodes=nodes;f.r=r;
    f.tick();f.sim=10000;
    return f;
}
function applied(){
    const f=fixture();
    for(let j=0;j<9;j++)assert.equal(f.tick().done,false);
    assert.deepEqual(f.writes,["A","B","A","A","A","A","A","B"].map(x=>"PT-PILOT-"+x));
    for(let i=0;i<8;i++)assert.equal(f.log["radio-intent-"+i].experiment.length,64);
    return f;
}
function next(f){
    f.sim+=29999;
    assert.equal(f.tick().done,false);
    f.sim++;
    return f.tick().done;
}
let f=applied();
for(const stage of ["first","second","channel","move","reset"]){
    assert.equal(next(f),stage==="reset");
    assert.equal(f.log["radio-"+stage].rows.length,8);
}
assert.deepEqual(f.effects,["channel","move","reset"]);
assert.equal(f.log["discovery-channel-returned"].actual,5);
assert.equal(f.log["discovery-move-returned"].returned,true);
assert.deepEqual(Array.from(f.log["discovery-move-returned"].position),[1269.51,1237]);
assert.equal(f.log["radio-move"].rows[2].diagnostics.y,1237);
assert.equal(f.log["discovery-end"].reason,"NO_SIGNAL");
assert.throws(f.tick,/SPENT/);
assert(!JSON.stringify(f.log).match(/0200\.0000|12345678|uncertain|Factory/));
// A positive signal always latches, even if it disappears before confirmation.
for(const phase of [0,1,2,3,4]){
    for(const signal of [f=>f.networks=1,f=>f.selected[7]=1,f=>f.rx[1]=[7]]){
        f=applied();
        for(let j=0;j<phase;j++)next(f);
        const before=f.effects.length;
        signal(f);assert(!next(f));
        f.networks=0;f.selected=[];f.rx=[[],[]];
        assert(next(f));assert(f.log["radio-confirm"]);
        assert.equal(f.effects.length,before);
        assert.throws(f.tick,/SPENT/);
    }
}
for(const change of [
    f=>f.nodes[3].port.isPowerOn=()=>false,
    f=>f.nodes[4].port.isProtocolUp=undefined,
    f=>f.nodes[2].proc.getCurrentNetworkCount=()=>undefined,
    f=>f.nodes[0].antenna.getReceiverCount=()=>undefined,
    f=>f.nodes[7].proc.getCurrentApMac=()=>"0000.0000.0000",
    f=>f.nodes[1].getPower=()=>false
]){
    f=applied();change(f);assert(next(f));assert.deepEqual(f.effects,[]);
}
f=applied();f.channel=5;next(f);next(f);
assert.equal(f.log["discovery-channel-skip"].skip,"ALREADY_CHANNEL_6");
assert.deepEqual(f.effects,[]);
for(const [x,y,reason] of [[0,0,"OUT_OF_BOUNDS"],[1190,1160,"OUT_OF_BOUNDS"],
    [1269.51,1236.93,"ZERO_DELTA"],[NaN,2,"NO_POSITION"]]){
    f=applied();f.nodes[2].getGlobalXPhysicalWS=()=>x;f.nodes[2].getGlobalYPhysicalWS=()=>y;
    next(f);next(f);next(f);
    assert.equal(f.log["discovery-move-skip"].skip,reason);
    next(f);assert.deepEqual(f.effects,["channel","reset"]);
}
for(const flag of ["moveFalse","moveIgnored"]){
    f=applied();f[flag]=true;
    next(f);next(f);next(f);assert(next(f));
    assert.deepEqual(f.effects,["channel","move"]);
    assert.equal(f.log["discovery-end"].reason,"MOVE_NOT_CONFIRMED");
}
for(const [j,k] of ["channel","move","reset"].entries()){
    f=applied();f.failEffect=k;next(f);
    for(let n=0;n<j;n++)next(f);
    assert.throws(()=>next(f),/CONFLICT/);assert.throws(f.tick,/SPENT/);
    assert.equal(f.effects.length,j+1);
    f=applied();f.after=label=>{if(label==="discovery-"+k+"-intent")f.networks=1;};
    next(f);for(let n=0;n<=j;n++)next(f);
    assert(f.log["discovery-"+k+"-cancelled"]);assert(next(f));assert.equal(f.effects.length,j);
    for(const damage of [f=>f.live=false,f=>{throw Error("journal");},
        f=>f.nodes[1].port.getMacAddress=()=>"0200.0000.0099"]){
        f=applied();f.after=label=>{if(label==="discovery-"+k+"-intent")damage(f);};
        next(f);for(let n=0;n<j;n++)next(f);
        assert.throws(()=>next(f),/CONFLICT/);assert.throws(f.tick,/SPENT/);
        assert.equal(f.effects.length,j);
    }
}
f=applied();f.ignore=true;next(f);assert.throws(()=>next(f),/CHANNEL_READBACK/);
assert.equal(f.log["discovery-channel-returned"].actual,0);
f=applied();f.wall+=150000;assert(f.tick().done);assert.deepEqual(f.effects,[]);
f=fixture();f.networks=1;assert(!f.tick().done);assert(next(f));assert(!f.writes.length);
f=fixture();let calls=0;
f.nodes[3].proc.getCurrentApMac=()=>calls++===0?"0200.0000.0000":undefined;
assert(!f.tick().done);assert(next(f));assert(!f.writes.length);
f=applied();f.nodes[2].moveByInPhysicalWS=undefined;
next(f);next(f);next(f);assert.equal(f.log["discovery-move-skip"].skip,"NO_METHOD");
f=applied();f.after=k=>{if(k==="discovery-move-intent")f.nodes[2].getGlobalXPhysicalWS=()=>1230;};
next(f);next(f);assert.throws(()=>next(f),/MOVE_DRIFT/);assert.deepEqual(f.effects,["channel"]);
f=applied();f.after=k=>{if(k==="discovery-channel-intent")f.nodes[4].port.isPortUp=()=>false;};
next(f);assert(next(f));assert.equal(f.log["discovery-channel-cancelled"].reason,"INELIGIBLE");
assert(!f.effects.length);
f=fixture();f.r.role="reopen";assert.throws(f.tick,/OWNER/);
f=fixture();
f.nodes[2].proc.getProfileCount=()=>4;
f.nodes[2].proc.getCurrentProfile=()=>({ssid:"PrivateLabel",strength:-41.5,networkType:7,
    get key(){throw Error("forbidden");},address:"PrivateAddress",password:"NeverExpose"});
f.nodes[7].proc.getCurrentProfile=()=>({ssid:"PT-PILOT-B",strength:NaN,networkType:Infinity});
f.nodes[3].proc.getProfileCount=()=>{throw Error("sensitive");};
f.nodes[3].proc.getCurrentProfile=()=>({get ssid(){throw Error("sensitive");},strength:0,networkType:3});
f.nodes[4].proc.getCurrentProfile=()=>{throw Error("sensitive");};
f.nodes[5].proc.getCurrentProfile=()=>({ssid:123});
assert(!f.tick().done);
const diag=f.log["radio-baseline"].rows.map(r=>r.diagnostics);
assert(!("getProfileCount" in diag[0]));
assert.equal(diag[2].getProfileCount,4);assert.equal(diag[2].getCurrentNetworkCount,0);
assert.equal(diag[2].profileSsidString,true);assert.equal(diag[2].profileSsidMatch,false);
assert.equal(diag[2].profileStrength,-41.5);assert.equal(diag[2].profileNetworkType,7);
assert.equal(diag[7].profileSsidMatch,true);assert.equal(diag[7].profileStrength,null);
assert.equal(diag[7].profileNetworkType,null);assert.equal(diag[3].getProfileCount,null);
assert.equal(diag[3].profileSsidString,null);assert.equal(diag[3].profileStrength,0);
assert.equal(diag[4].profileSsidMatch,null);assert.equal(diag[5].profileSsidString,false);
assert.equal(diag[5].profileSsidMatch,null);
assert(!JSON.stringify(f.log).match(/PrivateLabel|NeverExpose|PrivateAddress|sensitive|PT-PILOT-B/));
for(let i=0;i<8;i++)f.tick();
next(f);next(f);assert.deepEqual(f.effects,["channel"]);
f=fixture();plan.experiment.channel_index=6;assert.throws(f.tick,/DISCOVERY_PLAN/);
console.log("Discovery mock checks passed");
