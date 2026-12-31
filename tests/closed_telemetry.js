// Only the deployed sources are executable. The fixture is plain JSON.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const scope = vm.createContext({}, {codeGeneration: {strings:false, wasm:false}});
for (const file of ["session","configuration","rip","telemetry","inspection"]) {
    vm.runInContext(fs.readFileSync("EXTENSION/deployment/"+file+".js", "utf8"),scope);
}
const make=scope.cmClosedTelemetry;
function binding(x) {
    return {...x, id:"b/"+x.directory_index, phase:"voice", kind:"bind_phone_to_extension",
        phone_port:"Switch",mac_port:"Vlan1",commands:["ephone "+x.directory_index,"mac-address {{PHONE_MAC}}",
            "type 7960","button 1:"+x.directory_index,"exit"]};
}
const entries=[1,2].map(i=>({name:"Router0",phone:"phone"+i,directory_index:i,extension:"400"+i}));
const l3=[
    {name:"Router0",port:"FastEthernet0/0.20",address:"172.18.20.1",mask:"255.255.255.0"},
    {name:"Router0",port:"Serial1/0",address:"10.0.0.2",mask:"255.255.255.252"}
];
const demo={devices:[{name:"Router0",model:"2811",type:0},
    ...entries.map(x=>({name:x.phone,model:"7960",type:12}))],
    actions:entries.map(binding),links:[],verification:{extensions:entries,l3}};
function simulate(plan) {
    const network = new Map(), log = [], texts = {};
    const ipc = {network:()=>({getDevice:n=>network.get(n)})};
    const code = make(ipc,plan);
    for (const name of code.hosts()) {
        const interfaces=plan.verification.l3.filter(x=>x.name===name);
        const gateway=interfaces.find(x=>x.port.endsWith(".20")).address;
        const brief=interfaces.map(x=>x.port+" "+x.address+" YES manual up up");
        const registrations=[];
        for (const x of plan.verification.extensions.filter(x=>x.name===name)) {
            const i=x.directory_index;
            // Each router has its own block, so no MAC repeats across the network.
            const mac="0001.42"+(18+Number(name.slice(-1)))+"."+String(i).padStart(4,"0");
            const ip=gateway.replace(/\.1$/,"."+(i+1));
            const phone={getName:()=>x.phone,getModel:()=>"7960",getType:()=>12,
                getPortCount:()=>phone.ports.length,getPortAt:i=>phone.ports[i],getIpAddress:()=>ip};
            phone.ports=[
                {getName:()=>"Vlan1",getOwnerDevice:()=>phone,getMacAddress:()=>mac},
                {getName:()=>"Switch",getOwnerDevice:()=>phone,getMacAddress:()=>mac.replace("0001.","0002.")},
                {getName:()=>"Vlan20",getOwnerDevice:()=>phone,getIpAddress:()=>ip,
                 isDhcpClientOn:()=>true}
            ];
            network.set(x.phone,phone);
            registrations.push([
                "ephone-"+i+"  Mac:"+mac+"  TCP socket:[1] activeLine:0  REGISTERED in SCCP ver 12 and Server in ver 8",
                "mediaActive:0  offhook:0  ringing:0  reset:0  reset_sent:0  paging 0  debug:0",
                "IP:"+ip+"   0  Telecaster 7960   keepalive 0 max_line 6",
                "button 1: dn "+i+"  number "+x.extension+" CH1   IDLE"
            ].join("\r\n"));
        }
        texts[name]={"show ephone":registrations.join("\r\n"),
            "show ip interface brief":"Interface IP-Address OK? Method Status Protocol\n"+brief.join("\n")};
        const router={
            getObjectUuid:()=>"{00000001-0000-0000-0000-00000000000"+name.slice(-1)+"}",
            getName:()=>name,getHostName:()=>name,getType:()=>0,getModel:()=>"2811",
            getPower:()=>true,isBooting:()=>false,getEnablePassword:()=>"",getEnableSecret:()=>"",
            getConsoleLine:()=>({getOwnerDevice:()=>router,getCommandInput:()=>""}),
            getIpcTerminalLine:()=>({getOwnerDevice:()=>router,getCommandInput:()=>"",
                getPrompt:()=>name+"#",getMode:()=>"enable"}),
            enterCommand(cmd,mode) {
                assert.equal(mode,"enable");
                assert.ok(Object.hasOwn(texts[name],cmd));
                log.push(cmd);
                return {first:0,second:name+"#"+cmd+"\r\n"+texts[name][cmd]+"\r\n"+name+"#"};
            }
        };
        network.set(name,router);
    }
    return {network,log,texts,code,ipc};
}

{
    const {code,log}=simulate(demo);
    const r=code.registrations("Router0");
    assert.ok(r.verified && r.registered===2 && r.sviMatched===2);
    assert.equal(r.callsVerified,false);
    assert.equal(r.rows[0].sviMatches,true);
    assert.equal(r.rows[0].deviceDhcp,null);
    const link=code.connectivity("Router0");
    assert.equal(link.up,2);
    assert.equal(link.verified,false);
    assert.equal(link.forwardingVerified,false);
    assert.doesNotMatch(JSON.stringify([r,link]),/0001\.4218|172\.18|phone1|4001|show ephone/);
    assert.throws(()=>code.registrations("Router0"),/TELEMETRY_INCOMPLETE/);
    assert.deepEqual(log,["show ephone","show ip interface brief"]);
}
{
    const m = simulate(demo);
    m.texts.Router0["show ephone"] += "\r\nRouter0#";
    assert.equal(m.code.registrations("Router0").registered, 2);
}
for(const [src,edit,code] of [
    ["REGISTERED in SCCP ver 12 and Server in ver 8","UNREGISTERED","UNREGISTERED"],
    ["0001.4218.0001","0001.4218.0099","DRIFT"],
    ["dn 1","dn 9","DRIFT"],["number 4001","number 4999","DRIFT"],
    ["172.18.20.2","0.0.0.0","DRIFT"],["CH1   IDLE","CH1   DOWN","DRIFT"],
    ["CH1   IDLE","CH1   I","UNOBSERVABLE"],
    ["button 1: dn 2  number 4002 CH1   IDLE","","INCOMPLETE_TABLE"]
]) {
    const m=simulate(demo);
    m.texts.Router0["show ephone"]=m.texts.Router0["show ephone"].replace(src,edit);
    const r=m.code.registrations("Router0");
    assert.equal(r.verified,false);
    assert.equal(r.code,code);
    if(code==="INCOMPLETE_TABLE")assert.equal(r.unobserved,2);
    assert.equal(m.log.length,1);
}
for (const [src,edit] of [
    ["0001.4218.0001","0001.4218.0002"],["ephone-1","ephone-2"],
    ["number 4001","number 4002"],["172.18.20.2","172.18.20.3"],
    ["button","--More--"],["CH1","CH2"],["ephone-2","Router3#\nephone-2"]
]) {
    const m=simulate(demo);
    m.texts.Router0["show ephone"]=m.texts.Router0["show ephone"].replace(src,edit);
    assert.throws(()=>m.code.registrations("Router0"),/TELEMETRY_/);
    assert.throws(()=>m.code.registrations("Router0"),/TELEMETRY_BLOCKED/);
    assert.equal(m.log.length,1);
}
{
    const m=simulate(demo);
    const p=m.network.get("phone1");
    p.ports[2].getName=()=>"PC";
    const row=m.code.registrations("Router0").rows[0];
    assert.equal(row.sviPresent,false);
    assert.equal(row.sviMatches,null);
    assert.equal(row.deviceMatches,true);
    const d=simulate(demo);
    d.network.get("phone1").ports[2].getIpAddress=()=>"172.18.20.9";
    assert.equal(d.code.registrations("Router0").contradictions,1);
    const f=simulate(demo);
    assert.throws(()=>f.code.connectivity("other"),/TELEMETRY_HOST/);
    assert.equal(f.log.length,0);
}
// Registration is read from CME alone and compared with Vlan1, in either state.
// It says nothing about calls.
for (const state of ["REGISTERED","UNREGISTERED"]) {
    const m=simulate(demo), t=m.texts.Router0;
    t["show ephone"]=t["show ephone"].replace(/REGISTERED/g,state);
    const r=m.code.registrations("Router0");
    assert.deepEqual([r.code,r.contradictions,r.callsVerified],[state,0,false]);
    const old=simulate(demo), o=old.texts.Router0;
    o["show ephone"]=o["show ephone"].replace("0001.4218.0001","0002.4218.0001").replace(/REGISTERED/g,state);
    const row=old.code.registrations("Router0");
    assert.deepEqual([row.code,row.contradictions,row.verified],["DRIFT",1,false]);
    assert.deepEqual([row.rows[0].binding,row.rows[1].binding],[false,true]);
}
{
    const m=simulate(demo), ports=m.network.get("phone1").ports;
    ports.unshift({getName:()=>"PC",getOwnerDevice:ports[0].getOwnerDevice,getMacAddress:()=>"0000.0000.0000"});
    assert.equal(m.code.registrations("Router0").registered,2);
}
for (const [change,code] of [
    [p=>p.reverse(),/TELEMETRY_MAC_SOURCE/], [p=>p.shift(),/TELEMETRY_MAC_SOURCE/],
    [p=>p.unshift({...p[0],getName:()=>"PC"}),/TELEMETRY_MAC_SOURCE/],
    [p=>{p[1].getMacAddress=p[0].getMacAddress;},/TELEMETRY_MAC_SOURCE/],
    [p=>{p[0].getMacAddress=()=>"0000.0000.0000";},/TELEMETRY_MAC_SOURCE/],
    [p=>{p[0].getMacAddress=()=>"0300.0000.0001";},/TELEMETRY_MAC$/],
    [p=>{p[0].getMacAddress=()=>({toString:()=>"0001.4218.0001"});},/TELEMETRY_MAC$/],
    [p=>{p[1].getMacAddress=()=>"";},/TELEMETRY_MAC$/],
    [p=>p.splice(1,1),/TELEMETRY_PHONE_PORTS/], [p=>p.push(p[1]),/TELEMETRY_DUPLICATE/]
]) {
    const m=simulate(demo);
    change(m.network.get("phone1").ports);
    assert.throws(()=>m.code.registrations("Router0"),code,String(change));
    assert.throws(()=>m.code.registrations("Router0"),/TELEMETRY_BLOCKED/);
}
for (const mac_port of [undefined,"Switch","PC"]) {
    assert.throws(()=>simulate({...demo,actions:demo.actions.map(a=>({...a,mac_port}))}),/PHONE_PLAN/);
}
for (const [src,edit,code] of [
    ["Serial1/0","Serial1/1","INCOMPLETE_TABLE"],["up up","administratively down down","DRIFT"],
    ["10.0.0.2","10.0.0.1","DRIFT"],["10.0.0.2","unassigned","DRIFT"]
]){
    const m=simulate(demo);
    m.texts.Router0["show ip interface brief"]=m.texts.Router0["show ip interface brief"].replace(src,edit);
    const result=m.code.connectivity("Router0");
    assert.equal(result.code,code);
    assert.equal(result.verified,false);
}
// Three routers with 23 phones each, all read by one instance.
const sites=["Router0","Router3","Router4"];
const crowd=sites.flatMap((name,n)=>Array.from({length:23},(_,i)=>({name,phone:"p"+n+"-"+(i+1),
    directory_index:i+1,extension:String(4000+100*n+i)})));
const wide={devices:[...sites.map(name=>({name,model:"2811",type:0})),
    ...crowd.map(x=>({name:x.phone,model:"7960",type:12}))],
    actions:crowd.map(x=>({...binding(x),id:x.phone})),links:[],
    verification:{extensions:crowd,l3:sites.map((name,n)=>({name,port:"FastEthernet0/0.20",
        address:"172."+(16+n)+".20.1",mask:"255.255.255.0"}))}};
// The same subnet everywhere lets two routers register one address.
const flat={...wide,verification:{extensions:crowd,l3:wide.verification.l3.map((x,n)=>
    ({...x,address:"172.18.20."+(200+n)}))}};
function whole(plan,change) {
    const m=simulate(plan);
    if(change)change(m);
    const rows=sites.map(name=>m.code.registrations(name));
    assert.equal(m.log.length,3);
    assert.doesNotMatch(JSON.stringify(rows),/0001|\d+\.\d+\.20\./);
    return JSON.parse(JSON.stringify(rows));
}
function edit(m,name,fn) { m.texts[name]["show ephone"]=fn(m.texts[name]["show ephone"]); }
const summary=(confirmed,extra)=>({scope:"CME_AND_VLAN20",verified:confirmed===69,callsVerified:false,
    complete:true,expected:69,compared:69,sharedMacs:0,sharedAddresses:0,confirmed,...extra});
const local=r=>[r.code,r.verified,r.registered,r.sviMatched];
{
    const good=whole(wide);
    assert.deepEqual(good.map(r=>[r.network.compared,r.network.complete,r.network.confirmed,r.network.verified]),
        [[23,false,23,false],[46,false,46,false],[69,true,69,true]]);
    assert.deepEqual(good[2].network,summary(69));
    // The same 23 MACs on every router. Each table alone still looks complete.
    const repeat=whole(wide,m=>crowd.forEach(x=>{
        const ports=m.network.get(x.phone).ports, mac="0001.4218."+String(x.directory_index).padStart(4,"0");
        ports[0].getMacAddress=()=>mac;
        edit(m,x.name,s=>s.replace(/0001\.42(18|21|22)\./g,"0001.4218."));
    }));
    for(const r of repeat)assert.deepEqual(local(r),["REGISTERED",true,23,23]);
    assert.deepEqual(repeat.map(r=>[r.network.sharedMacs,r.network.confirmed]),[[0,23],[46,0],[69,0]]);
    assert.deepEqual(repeat[2].network,summary(0,{sharedMacs:69}));
    // One address on two routers.
    const twice=whole(flat,m=>{
        crowd.forEach((x,k)=>{
            const ip="172.18.20."+(k===23?2:k+2), old=m.network.get(x.phone).ports[2].getIpAddress();
            m.network.get(x.phone).ports[2].getIpAddress=m.network.get(x.phone).getIpAddress=()=>ip;
            let n=0;
            edit(m,x.name,s=>s.replace(/IP:\S+/g,v=>++n===x.directory_index?"IP:"+ip:v));
        });
    });
    for(const r of twice)assert.deepEqual(local(r),["REGISTERED",true,23,23]);
    assert.deepEqual(twice[2].network,summary(67,{sharedAddresses:2}));
}
// An unreadable or missing Vlan20 keeps the CME result but confirms nothing.
for(const change of [p=>{delete p.ports[2].getIpAddress;},p=>{p.ports[2].getIpAddress=()=>"0.0.0.0";},
    p=>{p.ports[2].getIpAddress=()=>undefined;},p=>p.ports.pop()]) {
    const one=whole(wide,m=>change(m.network.get("p0-1")));
    assert.deepEqual(local(one[0]),["REGISTERED",true,23,22]);
    assert.equal(one[0].rows[0].deviceMatches,true);
    assert.deepEqual(one[2].network,summary(68));
    const all=whole(wide,m=>crowd.forEach(x=>change(m.network.get(x.phone))));
    for(const r of all)assert.deepEqual(local(r),["REGISTERED",true,23,0]);
    assert.deepEqual(all[2].network,summary(0));
}
{
    // One phone that is not registered costs only itself, on any router.
    for(const [n,name] of sites.entries()) {
        const r=whole(wide,m=>edit(m,name,s=>s.replace("REGISTERED","UNREGISTERED")));
        sites.forEach((_,k)=>assert.deepEqual(local(r[k]),
            k===n?["UNREGISTERED",false,22,23]:["REGISTERED",true,23,23]));
        assert.deepEqual(r[2].network,summary(68));
    }
    // Several phones without an address do not share one.
    const idle=whole(wide,m=>sites.forEach(name=>edit(m,name,s=>s.replace(/REGISTERED/g,"UNREGISTERED")
        .replace(/IP:\S+/g,"IP:0.0.0.0"))));
    assert.deepEqual(idle[2].network,summary(0));
    // An incomplete table is left out, and later tables are still compared.
    const cut=whole(wide,m=>edit(m,"Router0",s=>s.replace(/button 1: dn 23 .*/,"")));
    assert.deepEqual(cut.map(r=>r.code),["INCOMPLETE_TABLE","REGISTERED","REGISTERED"]);
    assert.deepEqual(cut[2].network,summary(46,{complete:false,compared:46}));
    // Another phase starts empty and reads each value once.
    const m=simulate(wide), calls={};
    for(const x of crowd)for(const p of m.network.get(x.phone).ports)for(const k of ["getMacAddress","getIpAddress"]) {
        const get=p[k], key=p.getName()+k;
        if(get)p[k]=()=>{calls[key]=(calls[key]||0)+1;return get();};
    }
    sites.forEach(name=>m.code.registrations(name));
    assert.deepEqual(calls,{Vlan1getMacAddress:69,SwitchgetMacAddress:69,Vlan20getIpAddress:69});
    assert.deepEqual({...make(m.ipc,wide).registrations("Router4").network},
        summary(23,{complete:false,compared:23}));
}
function inspection(m) {
    const plan = {...demo, verification: {...demo.verification, serial: []}};
    const reader = scope.cmClosedConfiguration(m.ipc,plan);
    const memory = {names: () => ["Router0"], read: i => {
        assert.equal(i, 0);
        return {name:"Router0",result:{code:"UNOBSERVABLE",verified:false,
            reason:"IOS_INCOMPLETE",shape:{operation:"STARTUP",stage:"EXEC"}}};
    }};
    const checks = scope.cmClosedInspection(m.ipc,plan,reader,memory);
    assert.equal(checks.count, 3);
    assert.equal(m.log.length,0);
    return checks;
}
for (const [text,code] of [["--More--", "UNOBSERVABLE"], ["unparseable", "INCOMPLETE_TABLE"]]) {
    const m = simulate(demo), checks = inspection(m);
    m.texts.Router0["show ip interface brief"] = text;
    assert.equal(checks.read(0).record.result.code,code);
    assert.equal(checks.read(1).record.result.reason,"TERMINAL_BLOCKED");
    assert.equal(checks.read(2).record.result.reason,"TERMINAL_BLOCKED");
    assert.deepEqual(m.log,["show ip interface brief"]);
}
{
    const m = simulate(demo), checks = inspection(m);
    m.texts.Router0["show ephone"] = "private-value";
    assert.equal(checks.read(0).record.result.up,2);
    const res = checks.read(1).record.result;
    assert.equal(checks.read(2).record.result.reason,"TERMINAL_BLOCKED");
    assert.equal(res.code,"UNOBSERVABLE");
    assert.equal(res.reason,"TERMINAL_TABLE");
    assert.deepEqual(m.log,["show ip interface brief","show ephone"]);
}
for (const kind of ["owner","host","exception","phone"]) {
    const m = simulate(demo), checks = inspection(m);
    const d = m.network.get("Router0");
    if (kind === "owner") d.getConsoleLine = () => ({getOwnerDevice:()=>m.network.get("phone1")});
    if (kind === "host") d.getHostName = () => m.log.length ? "Other" : "Router0";
    if (kind === "exception") d.enterCommand = () => { throw Error("IOS_INCOMPLETE"); };
    if (kind === "phone") {
        assert.equal(checks.read(0).record.result.up,2);
        m.network.get("phone1").getName = () => "other";
    }
    assert.throws(()=>checks.read(kind === "phone" ? 1 : 0), /TELEMETRY_(INCOMPLETE|PHONE)/);
}
const ripCommand = "show ip route rip";
// Same CP-SCALE Router0 rows as the captured PT 9.0.1 regression fixture,
// wrapped by the synthetic enable-mode terminal, not a new native run.
const routes = {
    Router0: "     10.0.0.0/30 is subnetted, 3 subnets\n" +
        "R       10.0.0.4 [120/1] via 10.0.0.1, 00:00:12, Serial1/0\n" +
        "                 [120/1] via 10.0.0.9, 00:00:08, Serial1/1",
    Router3: "R    10.0.0.0/30 [120/1] via 10.0.0.5, 00:00:02, Serial1/1",
    Router4: "R    10.0.0.8/30 [120/1] via 10.0.0.2, 00:00:10, Serial1/0\n" +
        "     172.17.0.0/24 is subnetted, 3 subnets\n" +
        "R    172.17.10.0 [120/1] via 10.0.0.6, 00:00:05, Serial1/1\n" +
        "R    172.17.20.0 [120/1] via 10.0.0.6, 00:00:05, Serial1/1\n" +
        "R    172.17.30.0 [120/1] via 10.0.0.6, 00:00:05, Serial1/1"
};
function passive(plan, reply) {
    const profile = {...plan, verification:{...plan.verification, serial:[]}};
    const m = simulate(profile);
    for (const name of Object.keys(routes)) m.texts[name][ripCommand] = routes[name];
    if (reply !== undefined) m.texts.Router0[ripCommand] = reply;
    const reader = scope.cmClosedConfiguration(m.ipc,profile);
    const ios=plan.devices.filter(d=>plan.actions.some(a=>a.commands.length && a.name===d.name));
    const checks = scope.cmClosedInspection(m.ipc,profile,reader,{
        names:()=>ios.map(d=>d.name),
        read:i=>{
            assert.equal(m.log.length,plan.profile==="full"?9:6);
            return {name:ios[i].name,result:{code:"STARTUP_LINES",verified:false}};
        }
    });
    const records = {};
    for (let i=0; i<checks.count; ++i) {
        const row = checks.read(i);
        records[row.label] = row.record.result;
    }
    return {records, log:m.log};
}
function testRip(plan) {
    const {records,log} = passive(plan);
    const voice = plan.profile === "full";
    assert.equal(records[voice?"startup-17":"startup-2"].code,"STARTUP_LINES");
    const brief = Array(3).fill("show ip interface brief");
    assert.deepEqual(log, [...brief, ...Array(3).fill(ripCommand), ...Array(voice?3:0).fill("show ephone")]);
    assert.equal(records["rip-0"].paths.length,1);
    assert.equal(records["rip-1"].paths.length,2);
    assert.equal(records["rip-1"].paths[1].next_hop,"10.0.0.9");
    assert.equal(records["rip-2"].paths[0].port,"Serial1/1");
    if (!voice) return;
    const raw=routes.Router0;
    const reverse = raw.replace("0.0.1,", "0.0.9,").replace("Serial1/0","Serial1/1")
        .split("\n").slice(0,2).join("\n") + "\n   [120/1] via 10.0.0.1, 00:00:03, Serial1/0";
    assert.deepEqual(passive(plan,reverse).records["rip-1"],records["rip-1"]);
    const short=simulate(plan);
    short.network.get("Router0").enterCommand=()=>({first:0,second:ripCommand+"\n"+raw});
    assert.throws(()=>short.code.rip("Router0"),/TELEMETRY_TABLE/);
    for (const invalid of [
        raw.replace("10.0.0.4","10.0.0.8"), raw.replace("10.0.0.1","10.0.0.9"),
        raw.replace("Serial1/0","Serial1/1"), raw.replace("120/1","120/2"),
        raw.replace("120/1","110/1"), raw.replace("00:00:12","00:03:00"),
        raw.replace("R ","C "), raw.replace("/30","/24"), raw.split("\n")[1],
        raw.replace("10.0.0.4","10.0.0.4/24"), raw+"\n"+raw.split("\n")[2],
        raw+"\n"+raw.split("\n")[1], raw.slice(0,-2), raw+"\nRouter3#",
        raw+"\nprivate-value", raw+"\n--More--", raw+"\n% Invalid input"
    ]) {
        const failed=passive(plan,invalid);
        assert.deepEqual(failed.log,[...brief,ripCommand,ripCommand]);
        assert.equal(failed.records["rip-1"].code,"UNOBSERVABLE");
        assert.equal(failed.records["rip-2"].reason,"TERMINAL_BLOCKED");
        assert.equal(failed.records["startup-0"].reason,"TERMINAL_BLOCKED");
        for (let i=0; i<3; i++) assert.equal(failed.records["registration-"+i].reason,"TERMINAL_BLOCKED");
        assert.doesNotMatch(JSON.stringify(failed.records),/private-value|--More--|120\/1/);
    }
    const m=simulate(plan);
    m.texts.Router0[ripCommand]=raw;
    m.code.rip("Router0");
    assert.throws(()=>m.code.rip("Router0"),/TELEMETRY_INCOMPLETE/);
    assert.deepEqual(m.log,[ripCommand]);
    for (const kind of ["owner","uuid","host"]) {
        const sim=simulate(plan), d=sim.network.get("Router0");
        sim.texts.Router0[ripCommand]=raw;
        if (kind==="uuid") d.getObjectUuid=()=>sim.log.length?"changed":"{11111111-0000-0000-0000-000000000000}";
        if (kind==="host") {
            d.getHostName=()=>"Router3";
            const line=d.getIpcTerminalLine();
            d.getIpcTerminalLine=()=>({...line,getPrompt:()=>"Router3#"});
        }
        const t=make(sim.ipc,plan,()=>kind!=="owner");
        assert.throws(()=>t.rip("Router0"),/TELEMETRY_INCOMPLETE/);
        assert.throws(()=>t.rip("Router4"),/TELEMETRY_BLOCKED/);
        assert.equal(sim.log.length,kind==="uuid"?1:0);
    }
}
if (process.argv.includes("--compiled")) {
    const plan=JSON.parse(fs.readFileSync(0,"utf8"));
    if (plan.profile !== "hardware") testRip(plan);
    const m=simulate(plan);
    const counts=[];
    let up=0;
    for(const name of m.code.hosts()) {
        const r=m.code.registrations(name);
        counts.push(r.registered);
        assert.equal(r.registered,r.expected);
        assert.equal(r.verified,r.expected>0);
        up+=m.code.connectivity(name).up;
        assert.equal(r.network.verified,plan.profile==="full" && counts.length===3);
        assert.equal(r.network.confirmed,counts.reduce((a,b)=>a+b,0));
    }
    console.log(JSON.stringify({counts:counts.sort((a,b)=>a-b),up,queries:m.log.length}));
} else console.log("closed telemetry checks passed");

// Deployment alone has ownership receipts. A same-name replacement or
// borrowed port is ineligible even if every displayed value agrees.
for (const change of ["device", "port"]) {
    const m = simulate(demo), original = new Map(m.network);
    const code = make(m.ipc, demo, (name,d) => original.get(name) === d);
    const phone = m.network.get("phone2");
    if (change === "device") m.network.set("phone2", {...phone});
    else phone.ports.at(-1).getOwnerDevice = () => ({...phone});
    assert.throws(() => code.registrations("Router0"), /TELEMETRY_PHONE|TELEMETRY_PORT_OWNER/);
    assert.throws(() => code.registrations("Router0"), /TELEMETRY_BLOCKED/);
    assert.deepEqual(m.log, ["show ephone"]);
}
