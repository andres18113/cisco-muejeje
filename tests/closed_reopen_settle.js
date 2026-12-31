// Synthetic read-only IPC on the frozen full plan. No device setters exist.
"use strict";
const fs = require("node:fs"), vm = require("node:vm"), assert = require("node:assert/strict");
const plan = JSON.parse(fs.readFileSync(0,"utf8"));
const ctx = vm.createContext({CM_PLAN:plan},{codeGeneration:{strings:false,wasm:false}});
for (const file of ["session","settle","reopen-settle","runner"]) {
    vm.runInContext(fs.readFileSync("EXTENSION/deployment/"+file+".js","utf8"),ctx);
}
const create = ctx.cmClosedReopenSettle;
function simulation() {
    const net = new Map(), prefixes = new Map(), count = new Map();
    const state = {reads:0,ready:false,foreign:false};
    for (const a of plan.actions) {
        if (a.kind === "set_endpoint_dhcp") prefixes.set(a.name,a.gateway.slice(0,-1));
        if (a.kind === "bind_phone_to_extension") {
            const target=plan.verification.l3.find(e=>e.name===a.name&&e.port==="FastEthernet0/0.20");
            prefixes.set(a.phone,target.address.slice(0,-1));
        }
    }
    for (const [i,t] of plan.devices.entries()) {
        const prefix=prefixes.get(t.name);
        if (!prefix) continue;
        count.set(prefix,(count.get(prefix)||10)+1);
        const ip=prefix+count.get(prefix), phone=t.model==="7960";
        const d={getName:()=>t.name,getModel:()=>t.model,
            getType:()=>t.model==="Laptop-PT"?18:t.type,
            getObjectUuid:()=>"{abcd0000-0000-0000-0000-"+String(i+1).padStart(12,"0")+"}"};
        const ports=(phone?["Switch","Vlan20"]:["FastEthernet0"]).map(label=>({
            getName:()=>label,getOwnerDevice:()=>state.foreign?{...d,getObjectUuid:()=>"changed"}:d,
            isDhcpClientOn:()=>!(state.held||[]).includes(t.name),
            getIpAddress:()=>state.ready && !(state.held||[]).includes(t.name)?ip:"0.0.0.0"}));
        d.getPortCount=()=>ports.length;
        d.getPortAt=i=>ports[i];
        d.getPort=label=>ports.find(p=>p.getName()===label);
        net.set(t.name,d);
    }
    assert.equal(net.size,176);
    const ipc={network:()=>({getDevice:name=>{state.reads++;return net.get(name);}})};
    return {state,net,ipc};
}
{
    const {state,ipc}=simulation();
    assert.throws(()=>create(ipc,plan,"deploy"),/PROFILE/);
    assert.throws(()=>create(ipc,{...plan},"reopen"),/PROFILE/);
    assert.equal(state.reads,0);
    const s=create(ipc,plan,"reopen");
    assert.deepEqual(Object.keys(s),["poll"]);
    assert.equal(state.reads,176);
    assert.equal(s.poll(1),null);
    state.ready=true;
    assert.equal(s.poll(10000),null);
    assert.equal(state.reads,352);
    const result=s.poll(10001);
    assert.equal(result.code,"OBSERVED");
    assert.equal(result.verified,false);
    assert.equal(result.first.phones_ipv4,0);
    assert.equal(result.last.phones_ipv4,69);
    assert.equal(result.last.wired_ipv4,107);
    assert.equal(result.samples,2);
    assert.doesNotMatch(JSON.stringify(result),/abcd0000|172\.|Phone/);
    assert.throws(()=>s.poll(20001),/SETTLE_CLOSED/);
}
for (const kind of ["swap","foreign","type","model","zero","duplicate","missing","throw"]) {
    const {state,ipc,net}=simulation();
    const [first,second]=[...net.values()];
    if (kind==="duplicate") second.getObjectUuid=first.getObjectUuid;
    if (kind==="zero") first.getObjectUuid=()=>"{00000000-0000-0000-0000-000000000000}";
    if (kind==="missing") net.delete(first.getName());
    if (kind==="throw") first.getName=()=>{throw Error("private-value");};
    if (["zero","duplicate","missing","throw"].includes(kind)) {
        assert.throws(()=>create(ipc,plan,"reopen"),/^Error: REOPEN_SETTLE_BIND$/);
        continue;
    }
    const s=create(ipc,plan,"reopen");
    assert.equal(s.poll(0),null);
    if (kind==="swap") net.set(first.getName(),{...first,getObjectUuid:second.getObjectUuid});
    if (kind==="foreign") state.foreign=true;
    if (kind==="type") first.getType=()=>19;
    if (kind==="model") first.getModel=()=>"Other";
    assert.throws(()=>s.poll(10000),/SETTLE_OWNER_CHANGED/);
    assert.throws(()=>s.poll(20000),/SETTLE_CLOSED/);
}
{
    const {ipc,state}=simulation(), s=create(ipc,plan,"reopen");
    for(let n=0; n<120000; n+=10000) assert.equal(s.poll(n),null);
    const before=state.reads, r=s.poll(120000);
    assert.equal(r.samples,12);
    assert.equal(r.code,"TIMEOUT");
    assert.equal(state.reads,before);
}

for (const kind of ["deploy","reopen","timeout","lost","lease"]) {
    const {ipc,state}=simulation(), log=[];
    let clock=0, leases=0;
    ctx.Date={now:()=>clock};
    ctx.ipc=ipc;
    ctx.cmClosedContext=()=>kind==="lost" && state.reads ? "other":"bound";
    ctx.cmClosedLease=()=>{ leases++; if (kind==="lease") throw Error("lost supervision"); };
    ctx.cmClosedRecord=(_,label,body)=>log.push([label,body.code]);
    ctx.cmClosedGraph=()=>0;
    const a={files:{},panel:{count:0,events:[]}}, r={step:"inspect",position:plan.modules.length,
        role:kind==="deploy"?"deploy":"reopen",filename:"copy.pkt",target:"copy.pkt",context:"bound",
        physical:{snapshot:()=>({devices:[],links:[]})}};
    const tick=()=>ctx.cmClosedAdvance(a,r);
    if (kind==="lost"||kind==="lease") {
        state.ready=true;
        assert.throws(tick,/LOST_WORKSPACE|lost supervision/);
        assert.deepEqual(log,[]);
        continue;
    }
    if(kind!=="deploy") {
        assert.equal(tick(),400);
        assert.equal(a.panel.count,0);
        assert.equal(r.position,plan.modules.length);
        assert.deepEqual(log,[]);
        state.ready=true;
        clock=kind==="timeout"?120000:10000;
        assert.equal(tick(),20);
        assert.deepEqual(log,[["settle",kind==="timeout"?"TIMEOUT":"OBSERVED"]]);
        assert.equal(leases,2);
        assert.equal(r.reopenSettle,null);
    }
    tick();
    assert.equal(r.step,"observe");
    assert.equal(log.at(-1)[0],"topology");
    assert.equal(a.panel.count,1);
    if(kind==="deploy") assert.equal(state.reads,0);
}
console.log("reopen readiness checks passed");

// All three deploy windows precede their effect. A timeout never repeats
// an action, consumes a command attempt, or advances the panel count.
for (const end of [10000, 120000]) {
    const {ipc,state,net}=simulation(), log=[];
    const steps=[{kind:"bootstrap"}, {kind:"voice_signal"}, {kind:"voice_signal"},
        {phase:"control",kind:"configure_stp"}];
    let clock=0;
    ctx.Date={now:()=>clock};
    ctx.ipc=ipc;
    ctx.cmClosedContext=()=>"bound";
    ctx.cmClosedLease=()=>{};
    ctx.cmClosedRecord=(_,label,body)=>log.push([label,body.code]);
    ctx.cmClosedPersistence=()=>({names:()=>[]});
    const a={files:{},panel:{count:0,events:[]}}, r={step:"apply",position:0,seq:0,
        role:"deploy",filename:"",context:"bound",steps,cabled:true,
        physical:{owns:(name,d)=>net.get(name)===d,custody:()=>true},
        config:{apply:()=>({done:true}), observe:()=>({code:"MATCH"})}};
    if (end === 10000) ipc.simulation=()=>({getCurrentSimTime:()=>clock,isSimulationMode:()=>false});
    ctx.cmClosedDiscovery=()=>({gate:()=>({ready:false})});
    const tick=()=>ctx.cmClosedAdvance(a,r);
    for (const [i,label] of [[0,null],[1,"settle-wired"],[2,null],[3,"settle-before"],[4,"settle-after"]]) {
        if (label) {
            state.ready=false;
            state.held=label==="settle-wired"?plan.links.filter(e=>e.pa==="PC").map(e=>e.b):[];
            const size=log.length;
            assert.equal(tick(),400);
            assert.equal(log.length,size);
            clock+=end;
            state.ready=true;
            if (label==="settle-after" && end===10000) {
                assert.equal(tick(),400);
                assert.equal(log.length,size);
                clock+=10000;
            }
            assert.equal(tick(),20);
            assert.deepEqual(log.at(-1),[label,end===10000?"OBSERVED":"TIMEOUT"]);
            assert.equal(r.position,i);
            assert.equal(r.seq,i);
            assert.equal(a.panel.count,i);
        }
        if (label==="settle-before") {
            // One withheld reading precedes control and consumes no step.
            assert.equal(tick(),20);
            assert.deepEqual(log.at(-1),["discovery-gate","WITHHELD"]);
            assert.deepEqual([r.step,r.position,r.seq,a.panel.count],["apply",i,i,i]);
        }
        tick();
    }
    assert.equal(r.step,"persist");
    assert.equal(r.seq,4);
    assert.equal(a.panel.count,4);
    assert.equal(log.filter(([k])=>k.startsWith("settle-")).length,3);
    // The port reading follows the last window and precedes every write.
    assert.deepEqual(log.at(-1),["voice-ports","VOICE_PORTS"]);
    assert.equal(log.at(-2)[0],"settle-after");
}

// Each start is recorded, then every later step waits for that one client.
// Nothing is applied while a wait returns no reading.
{
    const clients=plan.actions.filter(a=>a.kind==="set_endpoint_dhcp");
    const end={id:"other",kind:"configure_hostname"};
    const log=[], calls=[], gate=[];
    let settled=false;
    const poll=()=>settled?{code:"LEASED"}:null;
    ctx.cmClosedClients=()=>({ready:poll,poll,started:(_,item)=>gate.push(item.id)});
    const a={files:{},panel:{count:0,events:[]}};
    const r={role:"deploy",step:"apply",filename:"",context:"bound",position:0,seq:0,
        steps:clients.concat(end),physical:{},config:{
            apply(item){calls.push(item.id);return {done:true,code:"ACCEPTED"};}
        }};
    ctx.cmClosedContext=()=>"bound";
    ctx.cmClosedLease=()=>{};
    ctx.cmClosedRecord=(_,label,body)=>log.push([label,body.id]);
    const hold=(label,position,pause)=>{
        const size=log.length;
        settled=false;
        for(let n=0;n<3;n++) assert.equal(ctx.cmClosedAdvance(a,r),pause);
        assert.equal(log.length,size);
        assert.equal(calls.length,position);
        settled=true;
        assert.equal(ctx.cmClosedAdvance(a,r),20);
        assert.equal(log.at(-1)[0],label);
        assert.equal(r.position,position);
        assert.equal(a.panel.count,position);
    };
    assert.equal(clients.length,107);
    hold("network-ready",0,1000);
    for(const [index,client] of clients.entries()){
        assert.equal(ctx.cmClosedAdvance(a,r),500);
        assert.deepEqual(log.at(-1),["action-"+index,client.id]);
        assert.equal(r.position,index+1);
        hold("client-"+index,index+1,500);
    }
    assert.equal(ctx.cmClosedAdvance(a,r),35);
    assert.deepEqual(calls,r.steps.map(s=>s.id));
    assert.deepEqual(gate,clients.map(c=>c.id));
    assert.equal(a.panel.count,r.steps.length);
    assert.equal(log.length,1+3*clients.length+2);
}
