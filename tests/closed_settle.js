"use strict";
const fs=require("node:fs"), vm=require("node:vm"), assert=require("node:assert/strict");
const {simulation}=require("./closed_physical.js");
const plan=JSON.parse(fs.readFileSync(0,"utf8"));
const source=fs.readFileSync("EXTENSION/deployment/settle.js","ascii");
assert.doesNotMatch(source,/enterCommand|getProcess|getEnable|setDhcp|setPower|setTimeout|setInterval|write|fileExists|\.getMacAddress|eval\(|new Function/i);
const scope=vm.createContext({}, {codeGeneration:{strings:false,wasm:false}});
vm.runInContext(source,scope,{timeout:1000});
const make=scope.cmClosedSettle;
const clone=o=>JSON.parse(JSON.stringify(o));
const f=simulation(plan);
plan.devices.forEach(d=>f.api.create(d));
const x=f.api.owns, poller=(p=plan)=>make(f.ipc,p,x);
const pcs=[], phones=[];
const hits={};
let reads=0;
function attach(p,gateway,rows) {
    const host=hits[gateway]=(hits[gateway]||1)+1;
    const ip=gateway.slice(0,-1)+host;
    rows.push(Object.assign(p,{ip,dhcp:true,getIpAddress(){reads++;return p.ip;},isDhcpClientOn:()=>p.dhcp}));
}
for(const a of plan.actions) if(a.kind==="set_endpoint_dhcp") attach(f.net.getDevice(a.name).getPort(a.port),a.gateway,pcs);
for(const b of plan.verification.extensions) {
    const d=f.net.getDevice(b.phone);
    const g=plan.verification.l3.find(s=>s.name===b.name&&s.port==="FastEthernet0/0.20").address;
    const p={getName:()=>"Vlan20",getOwnerDevice:()=>d};
    attach(p,g,phones);d.ports.push(p);
}
const expected={sim_ms:null,svi:69,phones_dhcp:69,phones_ipv4:69,wired_dhcp:107,wired_ipv4:107,link_local:0,duplicates:0,unavailable:0};
function safe(result) {
    assert.equal(result.verified,false);
    const text=JSON.stringify(result);
    assert.doesNotMatch(text,/\d+\.\d+\.\d+\.\d+|phone\d|Router|FastEthernet|secret|[0-9a-f]{8}-[0-9a-f]{4}/i);
    assert.deepEqual(Object.keys(result).sort(),["code","elapsed_ms","first","last","samples","verified"]);
}
{
    const w=poller(),r=w.poll(1000);safe(r);
    assert.equal(r.code,"OBSERVED");
    assert.deepEqual(clone(r.last),expected);
    assert.equal(reads,176);
    assert.throws(()=>w.poll(2000),/SETTLE_CLOSED/);
}
function delayed(change, expectedDelta) {
    const undo=change(), w=poller(), origin=reads;
    for(let t=0;t<120000;t+=1000) assert.equal(w.poll(t),null);
    const readCount=reads-origin;
    const r=w.poll(120000);safe(r);
    assert.equal(r.code,"TIMEOUT");
    assert.equal(r.elapsed_ms,120000);
    assert.equal(r.samples,12);
    assert.equal(reads-origin,readCount);
    assert.deepEqual(clone(r.first),{...expected,...expectedDelta});
    assert.deepEqual(clone(r.last),clone(r.first));
    undo();
}
function swap(obj,k,v) {
    const saved=obj[k];obj[k]=v;return ()=>obj[k]=saved;
}
const phone=phones[0], pc=pcs[0], d=phone.getOwnerDevice();
for(const suffix of ["0","1","255","01","256","8.0","3\n"]) {
    delayed(()=>swap(phone,"ip",phone.ip.slice(0,-1)+suffix),
        {phones_ipv4:68,unavailable:['0','1','255'].includes(suffix)?0:1});
}
delayed(()=>swap(phone,"ip","169.254.4.2"),{phones_ipv4:68,link_local:1});
delayed(()=>swap(pc,"ip","0.0.0.0"),{wired_ipv4:106});
delayed(()=>swap(phone,"ip",pc.ip),{phones_ipv4:68,wired_ipv4:106,duplicates:2});
delayed(()=>swap(pc,"ip",pcs[1].ip),{wired_ipv4:105,duplicates:2});
delayed(()=>swap(phone,"ip","172.19.20.2"),{phones_ipv4:68});
delayed(()=>swap(phone,"isDhcpClientOn",null),{phones_dhcp:68,unavailable:1});
delayed(()=>swap(pc,"dhcp",1),{wired_dhcp:106,unavailable:1});
delayed(()=>swap(phone,"dhcp",false),{phones_dhcp:68});
delayed(()=>swap(pc,"getIpAddress",null),{wired_ipv4:106,unavailable:1});
{
    const remove=phones.map(p=>swap(p,"getName",()=>"Other"));
    const restore=pcs.map(p=>swap(p,"ip","0.0.0.0"));
    const w=poller();assert.equal(w.poll(10),null);
    [...remove,...restore].forEach(fn=>fn());
    const start=reads;
    assert.equal(w.poll(10009),null);
    assert.equal(reads,start);
    const r=w.poll(10010);safe(r);
    assert.equal(r.code,"OBSERVED"); assert.equal(r.samples,2);
    assert.deepEqual(clone(r.first),{...expected,svi:0,phones_dhcp:0,phones_ipv4:0,wired_ipv4:0,unavailable:69});
    assert.deepEqual(clone(r.last),expected);
}
for (const [change,reason] of [
    [()=>swap(d,"getObjectUuid",()=>"foreign"),/SETTLE_OWNER_CHANGED/],
    [()=>swap(phone,"getOwnerDevice",()=>pc.getOwnerDevice()),/SETTLE_OWNER_CHANGED/],
    [()=>swap(pc,"getOwnerDevice",()=>d),/SETTLE_OWNER_CHANGED/],
    [()=>swap(phone,"getIpAddress",()=>{throw Error("secret");}),/^Error: SETTLE_IPC$/],
    [()=>swap(d.getPort("Vlan1"),"getName",()=>"Vlan20"),/SETTLE_PORTS/],
    [()=>swap(d.getPort("Switch"),"getName",()=>"PC"),/SETTLE_PORTS/]
]) {
    const undo=change(),w=poller();
    assert.throws(()=>w.poll(0),reason);
    undo();
    assert.throws(()=>w.poll(10000),/SETTLE_CLOSED/);
}
for (const t of [NaN,Infinity,0.1,-1,true,"1",null]) assert.throws(()=>poller().poll(t),/SETTLE_CLOCK/);
{
    const undo=swap(pc,"dhcp",false),w=poller();
    assert.equal(w.poll(1000),null);
    assert.throws(()=>w.poll(999),/SETTLE_CLOCK/);
    undo();
}
assert.throws(()=>make(f.ipc,plan),/SETTLE_PLAN/);
for (const fn of [
    p=>p.profile="hardware",
    p=>p.verification.extensions.pop(),
    p=>p.links.splice(p.links.findIndex(e=>e.pa==="PC"),1),
    p=>p.verification.extensions[0].name="other",
    p=>p.verification.extensions[0].directory_index=0,
    p=>p.actions.find(a=>a.kind==="set_endpoint_dhcp").port="Wireless0",
    p=>p.actions.find(a=>a.kind==="set_endpoint_dhcp").network="bad"
]) {const p=clone(plan);fn(p);assert.throws(()=>poller(p),/SETTLE_PLAN/);}
assert.equal(f.writes.length,314);assert.deepEqual(f.toggles,[]);
console.log("settle OK, 69 voice and 107 wired, original 314 creations only");
{
    const undo=swap(phone,"ip","0.0.0.0");
    f.ipc.simulation=()=>({getCurrentSimTime:()=>13000,isSimulationMode:()=>false});
    // Both held clients already have valid leases. Never look them up early.
    const held=new Set(plan.links.flatMap(e=>e.pa==="PC"?[e.b]:e.pb==="PC"?[e.a]:[]));
    assert.equal(held.size,2);
    const active=pcs.filter(p=>!held.has(p.getOwnerDevice().getName()));
    assert.equal(active.length,105);
    const lookup=f.net.getDevice;
    const restore=swap(f.net,"getDevice",name=>{
        assert.ok(!held.has(name),"held client read");
        return lookup(name);
    });
    const recover=active.slice(0,2).flatMap(p=>[swap(p,"dhcp",false),swap(p,"ip","0.0.0.0")]);
    const window=make(f.ipc,plan,x,true);
    assert.equal(window.poll(0),null);
    recover.forEach(fn=>fn());
    const data=window.poll(10000);
    restore();
    assert.equal(data.first.wired_ipv4,103);
    assert.equal(data.first.wired_dhcp,103);
    assert.equal(data.last.wired_dhcp,105);
    assert.equal(make(f.ipc,plan,x).poll(0),null);
    assert.equal(data.code,"OBSERVED");
    assert.equal(data.last.wired_ipv4,105);
    assert.equal(data.last.sim_ms,13000);
    assert.equal(data.last.phones_ipv4,68);
    undo();
}
// A stalled simulator clock cannot exhaust the budget for later work.
for (const [early,limit] of [[true,120000],[false,180000]]) {
    f.ipc.simulation=()=>({getCurrentSimTime:()=>1000,isSimulationMode:()=>false});
    const quiet=pcs.map(p=>swap(p,"ip","0.0.0.0"));
    const w=make(f.ipc,plan,x,early,!early);
    for(let t=0;t<limit;t+=10000) assert.equal(w.poll(t),null);
    const r=w.poll(limit);
    assert.equal(r.code,"TIMEOUT");
    assert.equal(r.samples,limit/10000);
    quiet.forEach(fn=>fn());
}
// Simulated time decides after two minutes. Real time still bounds the window.
for (const [rate,limit,samples] of [[1,120000,12],[0.5,181000,19],[0.3,300000,30],[0.1,300000,30],[0,300000,30]]) {
    let now=0;
    f.ipc.simulation=()=>({getCurrentSimTime:()=>1000+Math.round(now*rate),isSimulationMode:()=>false});
    const undo=swap(phone,"ip","0.0.0.0"), w=poller(), origin=reads;
    let r=null;
    for (;!r;now+=1000) { assert.ok(now<=360000); r=w.poll(now); }
    safe(r);
    assert.equal(r.code,"TIMEOUT");
    assert.equal(r.elapsed_ms,limit);
    assert.equal(r.samples,samples);
    assert.equal(reads-origin,176*samples);
    undo();
}
{
    // A phone that needs 60 simulated seconds is seen at a third of real time.
    let now=0;
    f.ipc.simulation=()=>({getCurrentSimTime:()=>Math.round(now*0.3),isSimulationMode:()=>false});
    const undo=swap(phone,"getIpAddress",()=>now*0.3<60000?"0.0.0.0":phone.ip), w=poller();
    let r=null;
    for (;!r;now+=1000) r=w.poll(now);
    assert.equal(r.code,"OBSERVED");
    assert.equal(r.elapsed_ms,200000);
    undo();
    // Losing the clock restores the two minute limit.
    now=0;
    const stop=swap(phone,"ip","0.0.0.0"), other=poller();
    f.ipc.simulation=()=>{ if(now>100000) throw Error("private"); return {getCurrentSimTime:()=>0,isSimulationMode:()=>false}; };
    for (r=null;!r;now+=1000) r=other.poll(now);
    assert.equal(r.elapsed_ms,120000);
    stop();
}
// A reopened network can advertise the same lease on two phones while booting.
for (const recovers of [false,true]) {
    let now=0;
    const simulated=()=>Math.round(now*0.35);
    f.ipc.simulation=()=>({getCurrentSimTime:simulated,isSimulationMode:()=>false});
    const undo=swap(phone,"getIpAddress",()=>recovers && simulated()>=85000?phone.ip:phones[1].ip);
    const window=poller();
    let result;
    for (;!result;now+=1000) {
        assert.ok(now<=360000);
        result=window.poll(now);
    }
    assert.equal(result.first.duplicates,2);
    assert.equal(result.first.phones_ipv4,67);
    assert.equal(result.last.duplicates,recovers?0:2);
    assert.equal(result.code,recovers?"OBSERVED":"TIMEOUT");
    assert.equal(result.elapsed_ms,recovers?250000:261000);
    undo();
}
// Four samples in a row with every wired lease and no voice interface end a
// late window. Phones never lose the name check, so hide the interface instead.
{
    const hidden={...expected,svi:0,phones_dhcp:0,phones_ipv4:0,unavailable:69};
    const hide=()=>{const undo=phones.map(p=>swap(p,"getName",()=>"Other"));return ()=>undo.forEach(fn=>fn());};
    const late=short=>make(f.ipc,plan,x,false,short,true);
    f.ipc.simulation=()=>{throw Error("private");};
    const run=(w,step,change=()=>{})=>{
        for(let t=0;;t+=step) {
            assert.ok(t<=360000);
            change(t);
            const r=w.poll(t);
            if(r) { assert.throws(()=>w.poll(t+10000),/SETTLE_CLOSED/); return r; }
        }
    };
    const closing=(r,from)=>{
        assert.equal(r.code,"VOICE_MISSING");
        assert.equal(r.verified,false);
        assert.deepEqual(Object.keys(r).sort(),["code","elapsed_ms","first","last","missing","samples","verified"]);
        assert.doesNotMatch(JSON.stringify(r),/\d+\.\d+\.\d+\.\d+|phone\d|Router|FastEthernet/i);
        assert.equal(r.samples,from+3);
        assert.deepEqual(clone(r.missing),[0,1,2,3].map(n=>({sample:from+n,elapsed_ms:10000*(from+n-1),view:hidden})));
        assert.equal(r.elapsed_ms,10000*(from+2));
    };
    let show=hide();
    for(const short of [true,false]) for(const step of [1000,10000]) {
        const start=reads, r=run(late(short),step);
        closing(r,1);
        // Hidden interfaces have no address to read. Only the wired clients do.
        assert.equal(reads-start,4*107);
    }
    // The sampling period is at least ten seconds, never four quick polls.
    {
        const w=late(true);
        for(let t=0;t<30000;t+=400) assert.equal(w.poll(t),null);
        assert.equal(w.poll(30000).code,"VOICE_MISSING");
    }
    // The reopened copy and callers that did not ask keep the whole window.
    for(const [short,limit] of [[true,120000],[false,120000]]) {
        const r=run(make(f.ipc,plan,x,false,short),10000);
        safe(r);assert.equal(r.code,"TIMEOUT");assert.equal(r.elapsed_ms,limit);
    }
    // The first window reports 105 leases and never looks for missing voice.
    {
        const r=make(f.ipc,plan,x,true).poll(0);
        safe(r);assert.equal(r.code,"OBSERVED");
    }
    assert.throws(()=>make(f.ipc,plan,x,true,false,true),/SETTLE_PLAN/);
    // One different sample in third place restarts the count at zero.
    for(const change of [
        ()=>swap(pc,"ip","0.0.0.0"), ()=>swap(pc,"ip","169.254.4.2"), ()=>swap(pc,"ip",pcs[1].ip),
        ()=>swap(pc,"ip","172.31.9.9"), ()=>swap(pc,"dhcp",false), ()=>swap(pc,"dhcp",1),
        ()=>swap(pc,"getIpAddress",null), ()=>swap(phone,"getName",()=>"Vlan20"),
        ()=>{const undo=[swap(phone,"getName",()=>"Vlan20"),swap(phone,"ip","0.0.0.0"),swap(phone,"isDhcpClientOn",null)];
            return ()=>undo.forEach(fn=>fn());},
        ()=>{const undo=[swap(phone,"getName",()=>"Vlan20"),swap(phone,"ip","0.0.0.0"),swap(phone,"dhcp",false)];
            return ()=>undo.forEach(fn=>fn());}
    ]) {
        let undo=null;
        const r=run(late(true),10000,t=>{
            if(t===20000) undo=change();
            if(t===30000) undo();
        });
        closing(r,4);
        // The same difference throughout never ends the window early.
        undo=change();
        const whole=run(late(false),10000);
        undo();
        safe(whole);assert.equal(whole.code,"TIMEOUT");assert.equal(whole.elapsed_ms,120000);
    }
    // Voice that appears in the fourth sample is observed, not missing.
    {
        const r=run(late(true),10000,t=>{ if(t===30000) show(); });
        safe(r);assert.equal(r.code,"OBSERVED");assert.equal(r.samples,4);
    }
    // Three matching samples are not enough when the window expires.
    show=hide();
    {
        const undo=swap(pc,"ip","0.0.0.0");
        const r=run(late(true),10000,t=>{ if(t===90000) undo(); });
        safe(r);assert.equal(r.code,"TIMEOUT");assert.deepEqual(clone(r.last),hidden);
    }
    // Lost ownership still stops the window.
    {
        const w=late(true);
        for(const t of [0,10000,20000]) assert.equal(w.poll(t),null);
        const undo=swap(d,"getObjectUuid",()=>"foreign");
        assert.throws(()=>w.poll(30000),/SETTLE_OWNER_CHANGED/);
        undo();
    }
    show();
}

// Final deployment only. A release needs the same address on each owned
// endpoint in two consecutive samples, even when all totals still match.
function finalWindow() {
    return make(f.ipc,plan,x,false,false,false,true);
}
let sim=5000;
f.ipc.simulation=()=>({getCurrentSimTime:()=>sim,isSimulationMode:()=>false});
for (const group of [phones, pcs]) {
    // Exercise identity-preserving swaps in every pool and both device classes.
    const pairs=new Map();
    for (const p of group) {
        const prefix=p.ip.slice(0,p.ip.lastIndexOf("."));
        if (!pairs.has(prefix)) pairs.set(prefix,[]);
        pairs.get(prefix).push(p);
    }
    for (const hosts of pairs.values()) {
        if (hosts.length<2) continue;
        const a=hosts[0], b=hosts.at(-1), w=finalWindow();
        assert.equal(w.poll(0),null);
        [a.ip,b.ip]=[b.ip,a.ip];
        sim+=500;
        assert.equal(w.poll(10000),null);
        sim+=500;
        const r=w.poll(20000);
        assert.equal(r.code,"OBSERVED");
        assert.equal(r.stable.matched,176);
        assert.equal(r.stable.elapsed_ms,10000);
        assert.equal(r.stable.prior.sim_ms,sim-500);
        assert.equal(r.duplicate_samples,0);
        assert.doesNotMatch(JSON.stringify(r),/\d+\.\d+\.\d+\.\d+|Router|FastEthernet|[0-9a-f]{8}-/i);
        [a.ip,b.ip]=[b.ip,a.ip];
    }
}
{
    const w=finalWindow();
    assert.equal(w.poll(0),null);
    sim+=500;
    const restore=swap(pcs.at(-1),"ip",pcs[0].ip);
    assert.equal(w.poll(10000),null);
    restore();
    sim+=500;
    assert.equal(w.poll(20000),null);
    sim+=500;
    const r=w.poll(30000);
    assert.equal(r.duplicate_samples,1);
    assert.equal(r.stable.elapsed_ms,20000);
    assert.deepEqual(clone(r.collisions),[{sample:2,groups:[{link_local:false,members:[70,176]}]}]);
}
{
    const w=finalWindow();
    const restore=[swap(phone,"ip","169.254.4.2"),swap(pc,"ip","169.254.4.2"),
        swap(pcs[2],"ip",phones[1].ip),swap(pcs[3],"ip",phones[1].ip)];
    assert.equal(w.poll(0),null);
    restore.forEach(fn=>fn());
    sim+=500;
    assert.equal(w.poll(10000),null);
    sim+=500;
    const r=w.poll(20000);
    assert.deepEqual(clone(r.collisions),[{sample:1,groups:[
        {link_local:true,members:[1,70]},{link_local:false,members:[2,72,73]}]}]);
    assert.doesNotMatch(JSON.stringify(r),/169[.]254|Router|FastEthernet/i);
}
for (const increment of [0, 499, null]) {
    const w=finalWindow();
    sim=increment===null ? null : 0;
    for (let t=0;t<300000;t+=10000) {
        const r=w.poll(t);
        if (r) {
            assert.equal(r.code,"TIMEOUT");
            assert.equal(r.stable,undefined);
            break;
        }
        if (sim!==null) sim+=increment;
        if (t===290000) assert.equal(w.poll(300000).code,"TIMEOUT");
    }
}
for (const broken of [null, 0]) {
    sim=5000;
    const w=finalWindow();
    assert.equal(w.poll(0),null);
    sim=broken;
    assert.equal(w.poll(10000),null);
    sim=6000;
    assert.equal(w.poll(20000),null);
    sim=7000;
    assert.equal(w.poll(30000),null);
    assert.equal(w.poll(300000).code,"TIMEOUT");
}
