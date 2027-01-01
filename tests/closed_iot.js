// Closed-profile synthetic IPC. The station-to-AP oracle is independent of the driver.
"use strict";
const assert = require("node:assert/strict"), fs = require("node:fs"), vm = require("node:vm");
const plan = JSON.parse(fs.readFileSync(0, "utf8"));
const load = name => fs.readFileSync("EXTENSION/deployment/" + name + ".js", "utf8");
const helpers = load("radio-profile-only");
const api = vm.createContext({CM_PLAN:plan}, {codeGeneration:{strings:false,wasm:false}});
vm.runInContext(load("configuration"),api);
const ok = () => true;
const head = "IP address       Client-ID/              Lease expiration        Type\n" +
    "                 Hardware address\n";
const row = (ip,mac) => ip+"      "+mac+"           --                     Automatic\n";
const mac = i => "0200.0000."+i.toString(16).padStart(4,"0");
const table = head + Array.from({length:72},(_,i)=>row("172.16.30."+(22+i),mac(i+1))).join("");
assert(table.length > 4096);
function checkQuery(owns, text, code) {
    const line = {getOwnerDevice:()=>router,getCommandInput:()=>"",getMode:()=>"enable",getPrompt:()=>"Router4#"};
    let queries=0;
    const router = {getName:()=>"Router4",getModel:()=>"2811",getType:()=>0,getHostName:()=>"Router4",
        getPower:ok,isBooting:()=>false,getEnablePassword:()=>"",getEnableSecret:()=>"",
        getConsoleLine:()=>line,getIpcTerminalLine:()=>line,
        enterCommand:(command,mode)=>{
            assert.deepEqual([command,mode],["show ip dhcp binding","enable"]);
            queries++;return [0,text];
        }};
    const config = api.cmClosedConfiguration({network:()=>({getDevice:()=>router})},plan,owns);
    if(code)assert.throws(()=>config._leases("Router4"),code);
    else {
        assert.equal(config._leases("Router4"),text);
        assert.throws(()=>config._leases("Router4"),/IOS_READ_ORDER/);
    }
    assert.equal(queries,owns?1:0);
}
checkQuery(ok,table);
checkQuery(null,table,/IOS_IDENTITY/);
checkQuery(ok,table+"--More--",/IOS_INCOMPLETE/);

const source = helpers.slice(helpers.indexOf("function cmRadioMac("),helpers.indexOf("function cmRadioFactory(")) +
    helpers.slice(helpers.indexOf("function cmRadioLeases(")) + load("iot");
assert(!/setCurrentProfile|addProfile|eval\(|setPower|resetAllAssociations/.test(source));
const devices = plan.devices.filter(d=>[7,27].includes(d.type));
const aps = devices.filter(d=>d.type===7).map(d=>d.name).sort();
const clients = devices.filter(d=>d.type===27).map(d=>d.name).sort();
const zone = name=>name.split("-").slice(0,-2).join("-");
const target = name=>{
    const matches=n=>zone(n)===zone(name), remaining=aps.filter(matches);
    return remaining[clients.filter(matches).indexOf(name)%remaining.length];
};
const site = name=>name.startsWith("LARGE")?["Router4",16]:name.startsWith("MULTI")?["Router0",18]:["Router3",17];
function setup(integrated) {
    const devicesByName={}, log={}, moves=[], calls=[], tables=[];
    const f={wall:1000,sim:0,supervised:true,owner:true,log,moves,calls,tables,devicesByName};
    const event=(tag,name)=>{
        assert(f.supervised && f.owner); calls.push([tag,name]);
        if(f.after)f.after(tag,name);
    };
    const uuid=i=>"{abababab-0000-0000-0000-"+String(i).padStart(12,"0")+"}";
    // Count every synthetic IPC call apart from full physical custody walks.
    f.cost={ipc:0,custody:0};
    const meter=o=>{
        for(const [k,call] of Object.entries(o))if(typeof call==="function")
            o[k]=(...args)=>{f.cost.ipc++;return call(...args);};
        return o;
    };
    const net=meter({getDevice:n=>devicesByName[n]});
    const simulation={getCurrentSimTime:()=>f.sim,isSimulationMode:()=>false};
    for(const [i,d] of devices.entries()) {
        const ap=d.type===7,n=d.name,addr=mac(i+1),radio=ap?"Port 1":"Wireless0";
        const device=devicesByName[n]={ssid:ap?"stockAP":"privateLabel",mac:addr,ip:"169.254.1.3",rx:[],allowed:[],mode:false,enabled:false,
            getModel:()=>d.model,getType:()=>ap?7:39,getPower:ok,getName:()=>n,
            getGlobalXPhysicalWS:()=>12.5,getGlobalYPhysicalWS:()=>11,
            getPort:k=>k===radio?port:k==="Port 0"?wire:null,
            getProcess:k=>k===(ap?"WirelessServer":"WirelessClient")?proc:null,
            moveByInPhysicalWS:(x,y)=>{assert.deepEqual([x,y],[0,0]);assert(!moves.includes(n));moves.push(n);event("request",n);return false;}};
        const wire={getOwnerDevice:()=>device,getName:()=>"Port 0",isPortUp:ok,isProtocolUp:ok};
        const port=device.port={...wire,getName:()=>radio,isWirelessPort:ok,isPowerOn:ok,
            getMacAddress:()=>device.mac,getObjectUuid:()=>uuid(2*i),getIpAddress:()=>device.ip,
            isDhcpClientOn:ok,getLink:()=>ant};
        const ant=device.ant={getPort:()=>port,getObjectUuid:()=>uuid(2*i+1),getReceiverCount:()=>device.rx.length,
            getReceiverAt:k=>devicesByName[device.rx[k]].ant};
        const proc=device.proc={getPort:()=>port,getOwnerDevice:()=>device,getAuthenType:()=>0,getEncryptType:()=>0,
            getSsid:()=>device.ssid,isSsidBrdCastEnabled:ok,getProfileCount:()=>1,getCurrentProfile:()=>({ssid:"privateLabel",isDhcpEnabled:true}),
            getCurrentApMac:()=>device.current,isMacFilterEnabled:()=>device.enabled,isAccessAllowed:()=>device.mode,
            getMacAddressCount:()=>device.allowed.length,getMacAddressAt:k=>device.allowed[k],
            addToMacFilterAddrList:m=>{device.allowed.push(m);event("entry",n);},
            setAllowAccess:v=>{device.mode=v;event("allow",n);},
            setMacFilterEnabled:v=>{device.enabled=v;event("enable",n);},
            setSsid:v=>{assert(device.enabled&&device.mode);device.ssid=v;event("label",n);}};
        [device,wire,port,ant,proc].forEach(meter);
    }
    f.join=n=>{
        const ap=devicesByName[target(n)],d=devicesByName[n];
        assert(ap.allowed.includes(d.mac));d.current=ap.mac;ap.rx.push(n);
        d.ip="172."+site(n)[1]+".30."+(clients.indexOf(n)+22);
    };
    f.agent={run:{role:"deploy",step:"apply",settled:"settle-after",filename:"",fileAttempt:false,context:"fresh",
        physical:{custody:()=>{f.cost.custody++;return f.owner;},inventoryStable:()=>f.owner,owns:(n,x)=>f.owner&&devicesByName[n]===x},
        deadline:10800000,reader:{_leases:router=>{
            assert.equal(f.agent.run.step,"finish");
            assert(!tables.includes(router)); tables.push(router);
            const rows=clients.filter(n=>site(n)[0]===router).map(n=>devicesByName[n]);
            const text=head+rows.map(d=>row(d.ip,d.mac)).join("")+
                row("172."+site(rows[0].getName())[1]+".10.15",mac(120+tables.length));
            return f.damage?f.damage(text,rows):text;
        }}}};
    const env={CM_PLAN:plan,ipc:{network:()=>net,simulation:()=>simulation},Date:{now:()=>f.wall},
        cmRequire:(v,c)=>{if(!v)throw new Error(c);},cmClosedLease:()=>{if(!f.supervised)throw new Error("LOST");},
        cmClosedContext:()=>"fresh",cmClosedRecord:(a,id,data)=>{
            assert(!(id in log));log[id]=JSON.parse(JSON.stringify(data));if(f.record)f.record(id);
        }};
    if (integrated) {
        // Exercise the actual tick and runner on each side of the save boundary.
        const ctx=vm.createContext({ipc:env.ipc}, {codeGeneration:{strings:false,wasm:false}});
        vm.runInContext(fs.readFileSync(process.argv[2],"utf8"),ctx);
        const r=f.agent.run;
        Object.assign(r,{position:0,steps:[],seq:0,bytes:123,issued:f.wall,lastClock:f.wall});
        // Keep the real supervisor checks around the integrated radio calls.
        delete env.cmClosedLease;
        delete env.cmRequire;
        const markers=f.markers=new Map();
        f.agent.files={fileExists:k=>markers.has(k),getFileContents:k=>markers.get(k)};
        Object.assign(f.agent,{state:"ready",panel:{count:0,events:[]},session:"fixture",dir:"fixture"});
        Object.assign(ctx,env,{cmAgent:f.agent,cmClosedVoicePorts:()=>{},cmClosedPersistence:()=>({names:()=>[]}),
            setTimeout:(cb,ms)=>{f.wait=ms;return 1;},cmPublish:()=>{}});
        f.poll=(delta=501)=>{
            f.sim+=delta;f.wall+=100;
            markers.set("fixture/watch-"+Math.floor(f.wall/10000)+".txt","fixture");
            if(!f.stale) markers.set("fixture/memory-"+Math.floor(f.wall/2000)+".txt","fixture");
            ctx.cmClosedTick(f.agent);
            if(f.expectedFailure){
                assert.equal(log.failure.code,f.expectedFailure);
                assert(f.agent.finished && f.agent.uncertain && !log.result);
                return true;
            }
            assert(!log.failure,JSON.stringify(log.failure));
            if(r.step==="persist"){
                assert(!f.tables.length);
                Object.assign(r,{step:"finish",target:"project",fileAttempt:true,filename:"project",
                    inspection:{clearForTraffic:()=>!f.blocked}});
            }
            return f.agent.finished;
        };
        f.finish=()=>{
            for(let i=0;i<1000&&!f.agent.finished;i++)f.poll();
            assert(log.result && !f.agent.uncertain);
            return log["iot-end"];
        };
        return f;
    }
    vm.runInNewContext(source,env);
    const engine=env.cmClosedIot(f.agent,f.agent.run);
    f.poll=(delta=501)=>{f.sim+=delta;f.wall+=100;const r=f.agent.run;
        if(r.done)return engine.poll(f.wall);
        if(r.step==="finish")return r.done=engine.finish();
        if(!engine.poll(f.wall))return false;
        Object.assign(r,{step:"finish",target:"project",fileAttempt:true,filename:"project",
            inspection:{clearForTraffic:()=>!f.blocked}});
        return false;};
    f.waitMs=()=>engine.waitMs();
    f.until=predicate=>{for(let i=0;i<1000&&!predicate();i++){if(f.poll())break;} assert(predicate());};
    f.finish=()=>{
        for(let i=0;i<1000;i++)if(f.poll())return log["iot-end"];
        assert.fail("unfinished");};
    return f;
}
const auto=integrated=>{const f=setup(integrated);f.after=(tag,n)=>{if(tag==="request")f.join(n);};return f;};
if(process.argv.includes("--journals")) {
    const success=auto(), unavailable=setup(), wrong=auto(), deadline=pending(), mismatch=auto();
    const duplicate=auto(), late=pending(), preset=auto();
    delete unavailable.devicesByName[aps[0]].proc.setAllowAccess;
    wrong.after=(tag,n)=>{if(tag==="request")wrong.devicesByName[n].current=mac(700);};
    // A server-side binding can exist before the station receives an ACK.
    deadline.damage=()=>head+row("172.16.30.22",deadline.devicesByName[deadline.moves[0]].mac);
    mismatch.damage=t=>t.replace("Automatic","Manual");
    duplicate.damage=t=>t.replace(/0200\.0000\.007a/,"0200.0000.0079");
    late.join(late.moves[0]);late.record=k=>{if(k==="iot-response-0")late.wall+=120000;};
    for(const n of aps)preset.devicesByName[n].mode=true;
    const busy=auto(), held=auto(), budget=auto();
    busy.damage=()=>{throw Error("IOS_BUSY");};
    held.blocked=true;budget.wall+=5400000;
    const logs=[success,preset,unavailable,wrong,deadline,mismatch,duplicate,late,busy,held,budget].map(g=>{g.finish();return g.log;});
    logs.push(prefix(rows=>head+rows.join(""),true));
    process.stdout.write(JSON.stringify(logs));
    return;
}
let f=auto(),end=f.finish();
assert.equal(end.code,"CORROBORATED");
assert.equal(end.verified,false);
assert.equal(end.corroborated,95);
assert.equal(f.tables.length,3);
assert.equal(f.moves.length,95);
assert.deepEqual(f.moves.slice(0,17).map(target),aps);
assert.equal(f.moves[8],"LARGE-BRANCH-CAMPUS-FLOOR-3-ZONE-C-MOTION-01");
assert.equal(f.calls.length,95*2+3*17);
assert.equal(f.log["iot-intent-1"].activation,"ROTATE_8");
assert.equal(f.log["iot-intent-1"].diagnostics,2);
const surfaces=Object.values(f.log).filter(v=>v.surface);
assert.equal(surfaces.length,17);
assert.deepEqual(surfaces[0].surface,{device:0,wire:0,radio:1,host:false,svis:null});
assert.deepEqual(f.calls.filter(c=>c[0]==="label").map(c=>c[1]),aps.slice(8).concat(aps.slice(0,8)));
const pacing=setup();
pacing.poll();pacing.poll();
assert.equal(pacing.waitMs(),20);
const firstAp=pacing.devicesByName[aps[8]];
firstAp.port.isPortUp=()=>false;
pacing.poll();
assert.equal(pacing.waitMs(),200);
assert.equal(pacing.calls.length,1);
firstAp.port.isPortUp=ok;
pacing.until(()=>pacing.calls.at(-1)[0]==="allow");
assert.equal(pacing.waitMs(),200);
assert(f.cost.custody<=10 && f.cost.ipc<=345000,"IOT_READ_COST "+JSON.stringify(f.cost));
assert(!/privateLabel|0200\.|172\./.test(JSON.stringify(f.log)));
assert.throws(()=>f.poll(),/IOT_SPENT/);

// No effect on a partial API, foreign filter, broken link, or a changed owner.
for (const [fault,reason] of [
    [d=>delete d.proc.setMacFilterEnabled,"NO_FILTER_API"],
    [d=>d.allowed.push(mac(700)),"FILTER_MISMATCH"],
    [d=>d.enabled=true,"FILTER_MISMATCH"],
    [d=>d.getPort("Port 0").isPortUp=()=>false,"UPLINK_DOWN"],
    [d=>d.ssid="privateLabel","AP_PRESET"]
]) {
    f=setup();fault(f.devicesByName[aps.at(-1)]);
    assert.equal(f.finish().reason,reason);assert.equal(f.calls.length,0);
}
f=setup();f.record=()=>{f.owner=false;};
assert.throws(()=>f.finish(),/OWNER_CHANGED/);assert.equal(f.calls.length,0);
f=setup();f.record=()=>{f.devicesByName[aps[8]].allowed.push(mac(600));};
assert.equal(f.finish().reason,"FILTER_MISMATCH");assert.equal(f.calls.length,0);
f=setup();f.agent.run.role="reopen";assert.throws(()=>f.poll(),/OWNER_CHANGED/);
f=setup();f.devicesByName[clients[0]].port.getObjectUuid=f.devicesByName[clients[1]].port.getObjectUuid;
assert.throws(()=>f.poll(),/IDENTITY_CONFLICT/);
// The journal callback can invalidate the network or a non-target radio.
f=setup();f.record=()=>{f.agent.run.physical.inventoryStable=()=>false;};
assert.throws(()=>f.finish(),/OWNER_CHANGED/);assert(!f.calls.length);
f=setup();f.record=()=>{f.devicesByName[aps.at(-1)].rx.push(clients.at(-1));};
assert.equal(f.finish().reason,"UNREQUESTED");assert(!f.calls.length);
f=setup();f.poll();f.devicesByName[aps.at(-1)].port.getObjectUuid=f.devicesByName[aps.at(-1)].ant.getObjectUuid;
assert.throws(()=>f.poll(),/DEVICE_CHANGED/);assert(!f.calls.length);
for(const stage of ["entry","allow","enable","label","request"]) {
    f=setup();f.after=tag=>{if(stage===tag)throw Error("lost return");};
    assert.throws(()=>f.finish(),/EFFECT_UNCERTAIN/);
    const count=f.calls.length;
    assert.throws(()=>f.poll(),/SPENT/);assert.equal(f.calls.length,count);
}
f=setup();f.devicesByName[aps[8]].proc.addToMacFilterAddrList=()=>true;
assert.throws(()=>f.finish(),/EFFECT_UNCERTAIN/);
function pending() {
    const f=setup();
    f.until(()=>f.moves.length===1);
    return f;
}
// No DHCP at the ninth AP. Record RF and address separately, once.
f=auto();f.until(()=>f.moves.length===9);
const stalled=f.devicesByName[f.moves[8]];
const closet={getType:()=>3,getPathUuid:()=>"{f0012345-0000-0000-0000-000000000001}"};
for(const d of Object.values(f.devicesByName)){
    d.getPhysicalObject=()=>({getType:()=>6,getParent:()=>closet});
    d.proc.getStandardChannel=()=>0;
}
const control=f.devicesByName[f.moves[5]];
control.proc.getCurrentNetworkCount=()=>0;
control.proc.getRadioBand=()=>3;
control.proc.getNetworkType=()=>0;
stalled.proc.getRadioBand=()=>{throw Error("unavailable");};
stalled.proc.getNetworkType=()=>256;
f.devicesByName[aps[8]].proc.getRadioBand=()=>1;
stalled.ip="169.254.9.1";
stalled.proc.getCurrentNetworkCount=()=>1;
stalled.proc.getCurrentNetworkAt=()=>({macAddress:stalled.current});
f.poll(1000);f.poll(1000);assert(f.waitMs()>200);
f.poll(90000);
const stalledEnd=f.log["iot-end"];
assert.equal(stalledEnd.reason,"RESPONSE_TIMEOUT");
assert.equal(stalledEnd.pending.index,8);
assert.deepEqual(stalledEnd.pending.location,{same:true,known:17,shared:17,apChannel:0,clientChannel:0});
assert.equal(stalledEnd.pending.visible,"YES");
assert.deepEqual(stalledEnd.pending.radio,{apBand:1,apType:null,clientBand:null,clientType:null});
const controls=stalledEnd.pending.controls;
assert.deepEqual(controls.map(c=>c.index),[5,7]);
assert.deepEqual(controls.map(c=>c.name),[f.moves[5],f.moves[7]]);
assert.equal(controls[0].visible,"NO");
assert.equal(controls[1].visible,"UNKNOWN");
assert.equal(controls[0].radio.clientBand,3);
assert.equal(controls[0].radio.clientType,0);
for(const c of controls) {
    assert.equal(c.ap,target(c.name));
    assert(c.associated && c.receiver && c.sameAddress && c.location.same);
    assert(c.sameClientCloset && c.sameApCloset);
}
assert.equal(f.moves.length,9);
assert(!JSON.stringify(controls).includes("f0012345"));
assert.deepEqual(stalledEnd.pending.scan,{count:1,aps:[9]});
for(const [ids,expected] of [[[],{count:0,aps:[]}],[[1,0,99],{count:3,aps:[1,2]}],[[1,1],null]]) {
    const q=pending(),p=q.devicesByName[q.moves[0]].proc;
    p.getCurrentNetworkCount=()=>ids.length;
    p.getCurrentNetworkAt=i=>({macAddress:ids[i]===99?mac(900):q.devicesByName[aps[ids[i]]].mac});
    q.poll(90000);
    assert.deepEqual(q.log["iot-end"].pending.scan,expected);
    assert.equal(q.log["iot-end"].pending.visible,!expected?"UNKNOWN":ids.includes(0)?"YES":"NO");
    assert.equal(q.moves.length,1);
}
assert.equal(stalledEnd.pending.receiver,true);
assert.equal(stalledEnd.pending.associated,true);
assert.equal(stalledEnd.pending.address,"LINK_LOCAL");
assert.equal(f.moves.length,9);assert.equal(f.tables.length,0);
f.damage=t=>t.replace("Automatic","Manual");
f.finish();assert.deepEqual(f.tables,["Router4"]);
assert.equal(f.log["iot-timeout-binding"].state,"UNKNOWN");
assert.equal(f.log["iot-end"].verified,false);
assert(!/privateLabel|0200\.|169\.254/.test(JSON.stringify(f.log)));
// Only the affected site's earlier observations can be compared. The pending
// station is last. Unrequested stations must not produce extra leases.
function prefix(damage, journal) {
    const q=auto();
    q.until(()=>q.moves.length===9);
    const delayed=q.devicesByName[q.moves[8]];
    q.devicesByName[target(q.moves[8])].rx=[];
    delayed.ip="169.254.1.10";delayed.current="";
    q.damage=()=>{
        const body=q.moves.slice(0,8).map(n=>row(q.devicesByName[n].ip,q.devicesByName[n].mac));
        return damage(body,q,delayed);
    };
    q.poll(90000);q.finish();
    assert.deepEqual(q.tables,["Router4"]);
    assert.equal(q.log["iot-end"].corroborated,0);
    assert.equal(q.log["iot-end"].stable,8);
    assert.equal(q.log["iot-end"].code,"PARTIAL");
    return journal?q.log:q.log["iot-timeout-binding"];
}
// Optional observations must not hide the primary timeout. A foreign
// device, unlike a missing radio observation, is a fatal identity fault.
for(const foreign of [false,true]) {
    const q=auto();
    q.until(()=>q.moves.length===9);
    const control=q.devicesByName[q.moves[5]];
    if(foreign) {
        control.getModel=()=>"foreign";
        assert.throws(()=>q.poll(90000),/IOT_DEVICE_CHANGED/);
        assert(!q.log["iot-end"]);
    } else {
        control.ip="not-an-ip";
        q.poll(90000);
        const end=q.log["iot-end"];
        assert.equal(end.reason,"RESPONSE_TIMEOUT");
        assert.deepEqual(end.pending.controls[0],{index:5,unavailable:true,name:q.moves[5],ap:target(q.moves[5])});
        assert(end.pending.controls[1].associated);
    }
    assert.equal(q.moves.length,9);
}
const good=prefix(rows=>head+rows.join("")+row("172.16.10.22",mac(700)));
assert.equal(good.state,"ABSENT");
assert.equal(good.table.total,8);
assert.deepEqual(good.table.rows.map(x=>x.lease),[...Array(8).fill("MATCH"),"NONE"]);
assert(!/0200[.]|172[.]16/.test(JSON.stringify(good)));
assert.equal(prefix(rows=>head+rows.join("")+rows[0]).state,"UNKNOWN");
assert.equal(prefix(rows=>head+rows.join("")+row("172.16.30.234",mac(700))).table.foreign,1);
assert.equal(prefix((rows,q,d)=>head+rows.join("")+row("172.16.30.234",d.mac)).state,"PRESENT");
const drift=prefix((rows,q)=>{
    q.devicesByName[q.moves[0]].ip="169.254.1.2";
    return head+rows.join("");
});
assert.equal(drift.state,"UNKNOWN");assert(drift.before && !drift.after);
assert.equal(prefix(rows=>head+rows.slice(1).join("")).state,"UNKNOWN");
f=pending();f.damage=()=>head;f.poll(90000);f.finish();
assert.equal(f.log["iot-timeout-binding"].state,"ABSENT");
f=setup(true);
for(let i=0;i<340 && !f.agent.finished;i++)f.poll(3000);
assert(f.agent.finished && f.log.result && f.log["iot-end"].pending);
assert.equal(f.log["iot-timeout-binding"].state,"UNKNOWN");assert.equal(f.tables.length,1);
f=pending();f.blocked=true;
const hidden=f.devicesByName[f.moves[0]];
hidden.proc.getCurrentNetworkCount=()=>18;
hidden.proc.getCurrentNetworkAt=()=>assert.fail("unbounded list");
f.poll(90000);f.finish();
assert.equal(f.log["iot-end"].pending.visible,"UNKNOWN");
assert.equal(f.log["iot-timeout-binding"].state,"BLOCKED");assert(!f.tables.length);
f=pending();
const cost=f.cost.ipc;
for(let i=0;i<20;i++)f.poll(200);
assert.equal(f.waitMs(),1600);
assert(f.cost.ipc-cost<1500);assert.equal(f.moves.length,1);
f.join(f.moves[0]);f.poll(1);
f.devicesByName[aps.at(-1)].rx.push(f.moves[0]);
assert.equal(f.finish().reason,"FOREIGN_RECEIVER");assert(!f.log["iot-response-0"]);
f=pending();f.join(f.moves[0]);f.poll(1);f.poll(499);assert(!f.log["iot-response-0"]);
f.poll(1);assert(f.log["iot-response-0"]);assert.equal(f.moves.length,1);
f.devicesByName[f.moves[0]].current=mac(600);
assert.equal(f.finish().reason,"WRONG_AP");assert.equal(f.moves.length,1);
for(const [ms,elapsed] of [[90000,0],[0,119900]]) {
    f=pending();f.wall+=elapsed;f.poll(ms);
    assert.equal(f.log["iot-end"].reason,"RESPONSE_TIMEOUT");assert.equal(f.moves.length,1);
}
f=pending();f.join(f.moves[0]);f.devicesByName[aps.at(-1)].rx.push(f.moves[0]);
assert.equal(f.finish().reason,"FOREIGN_RECEIVER");
f=pending();f.join(f.moves[0]);f.until(()=>f.moves.length===2);
f.join(f.moves[1]);f.devicesByName[f.moves[1]].ip=f.devicesByName[f.moves[0]].ip;
assert.equal(f.finish().reason,"DUPLICATE_IP");assert.equal(f.moves.length,2);
f=pending();f.join(f.moves[0]);f.until(()=>f.log["iot-response-0"]);
f.record=id=>{if(id.startsWith("iot-intent-"))f.devicesByName[f.moves[0]].ip="0.0.0.0";};
assert.equal(f.finish().reason,"RESPONSE_CHANGED");assert.equal(f.moves.length,1);
f=auto();f.until(()=>f.log["iot-cut-1"]);f.devicesByName[clients[0]].current=undefined;
assert.equal(f.finish().reason,"RESPONSE_CHANGED");assert(!f.tables.length);
for(const damage of [(t,rows)=>t+row(rows[0].ip,rows[0].mac), t=>t.slice(0,-3),
    t=>t+row("172.16.30.230",mac(900)),t=>t.replace("Automatic","Manual"), t=>t.replace("172.16.30.22","172.16.30.2")]) {
    f=auto();f.damage=damage;end=f.finish();
    assert.equal(end.code,"PARTIAL");assert.equal(end.reason,"LEASE_MISMATCH");
    assert.equal(end.corroborated,0);assert.equal(f.tables.length,1);
}
f=auto();f.damage=t=>t.replace(/0200\.0000\.007a/,"0200.0000.0079");
assert.equal(f.finish().reason,"DUPLICATE_LEASE");assert.equal(f.tables.length,2);
// The response must not authorize a new request if its deadline expired
// during the journal write. A lost record is fatal, even with a TypeError.
f=pending();f.join(f.moves[0]);f.record=k=>{if(k==="iot-response-0")f.wall+=120000;};
assert.equal(f.finish().reason,"RESPONSE_TIMEOUT");assert.equal(f.moves.length,1);
f=setup();f.record=k=>{if(k.startsWith("iot-intent-"))throw new TypeError("record");};
assert.throws(()=>f.finish(),/record/);assert.equal(f.calls.length,0);

f=auto(true);f.damage=()=>{throw Error("IOS_INCOMPLETE");};
assert.equal(f.finish().reason,"IOS_INCOMPLETE");assert.equal(f.tables.length,1);
f=auto();f.blocked=true;assert.equal(f.finish().reason,"TERMINAL_BLOCKED");assert(!f.tables.length);
f=auto();f.wall+=5400000;assert.equal(f.finish().reason,"PHASE_TIMEOUT");assert(!f.calls.length);
for(const drop of ["request","label"]) {
    f=auto(true);
    f.after=(tag,n)=>{
        if(tag==="request")f.join(n);
        if(tag===drop){
            let reads=0;
            f.devicesByName[n].port.isPortUp=()=>++reads>3;
        }
    };
    assert.equal(f.finish().code,"CORROBORATED");assert.equal(f.moves.length,95);
}

for(const key of ["iot-intent-1","iot-intent-147"]) {
    f=auto();
    f.record=id=>{if(id===key)f.wall+=5400000;};
    assert.equal(f.finish().reason,"PHASE_TIMEOUT");
    assert.equal(f.calls.length,key==="iot-intent-1"?0:146);
}

// No new intent after drain or telemetry loss. A returned call can still
// have taken effect even when supervision failed before its receipt.
for(const phase of ["scan","issued","stale"]) {
    const g=setup(true);
    g.poll();
    assert.equal(g.wait,200);
    g.markers.set("fixture/memory-warn","fixture");
    g.poll();
    assert.equal(g.wait,500);
    g.markers.delete("fixture/memory-warn");
    g.poll();
    assert.equal(g.wait,500);
    const before=g.calls.length;
    const drain=()=>g.markers.set("fixture/memory-drain","fixture");
    if(phase==="scan"){
        const ap=g.devicesByName[aps.at(-1)];
        ap.ant.getReceiverCount=()=>{drain();return ap.rx.length;};
        g.expectedFailure="MEMORY_DRAIN";
    }else if(phase==="issued"){
        g.after=drain;
        g.expectedFailure="IOT_EFFECT_UNCERTAIN";
    }else{
        g.stale=true;
        g.wall+=4000;
        g.expectedFailure="MEMORY_TELEMETRY_LOST";
    }
    g.poll();
    g.markers.clear();
    g.stale=false;
    g.poll();
    assert.equal(g.calls.length,before+(phase==="issued"?1:0));
    assert(!g.log["iot-ap-"+(before+1)]);
    assert.equal(!!g.log["iot-intent-"+(before+1)],phase!=="stale");
}
