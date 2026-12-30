// Only the deployed sources are executable. The fixture is plain JSON.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const scope = vm.createContext({}, {codeGeneration: {strings:false, wasm:false}});
for (const file of ["session","configuration","telemetry","inspection"]) {
    vm.runInContext(fs.readFileSync("EXTENSION/deployment/"+file+".js", "utf8"),scope);
}
const make=scope.cmClosedTelemetry;
function binding(x) {
    return {...x, id:"b/"+x.directory_index, phase:"voice", kind:"bind_phone_to_extension",
        phone_port:"Switch",commands:["ephone "+x.directory_index,"mac-address {{PHONE_MAC}}",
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
            const mac="0001.4218."+String(i).padStart(4,"0");
            const ip=gateway.replace(/\.1$/,"."+(i+1));
            const phone={getName:()=>x.phone,getModel:()=>"7960",getType:()=>12,
                getPortCount:()=>2,getPortAt:i=>phone.ports[i],getIpAddress:()=>ip};
            phone.ports=[
                {getName:()=>"Switch",getOwnerDevice:()=>phone,getMacAddress:()=>mac},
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
    p.ports[1].getName=()=>"Vlan1";
    const row=m.code.registrations("Router0").rows[0];
    assert.equal(row.sviPresent,false);
    assert.equal(row.sviMatches,null);
    assert.equal(row.deviceMatches,true);
    const d=simulate(demo);
    d.network.get("phone1").ports[1].getIpAddress=()=>"172.18.20.9";
    assert.equal(d.code.registrations("Router0").contradictions,1);
    const f=simulate(demo);
    assert.throws(()=>f.code.connectivity("other"),/TELEMETRY_HOST/);
    assert.equal(f.log.length,0);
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
function inspection(m) {
    const plan = {...demo, verification: {...demo.verification, serial: []}};
    const reader = scope.cmClosedConfiguration(m.ipc,plan);
    const memory = {names: () => ["Router0"], read: i => {
        assert.equal(i, 0);
        return {name:"Router0",result:{code:"UNOBSERVABLE",verified:false,
            reason:"STARTUP_VECTOR",shape:{operation:"STARTUP",stage:"VECTOR"}}};
    }};
    const checks = scope.cmClosedInspection(m.ipc,plan,reader,memory);
    assert.equal(checks.count, 3);
    assert.equal(checks.read(0).record.result.reason,"STARTUP_VECTOR");
    assert.equal(m.log.length,0);
    return checks;
}
for (const [text,code] of [["--More--", "UNOBSERVABLE"], ["unparseable", "INCOMPLETE_TABLE"]]) {
    const m = simulate(demo), checks = inspection(m);
    m.texts.Router0["show ip interface brief"] = text;
    assert.equal(checks.read(1).record.result.code,code);
    assert.equal(checks.read(2).record.result.reason,"TERMINAL_BLOCKED");
    assert.deepEqual(m.log,["show ip interface brief"]);
}
{
    const m = simulate(demo), checks = inspection(m);
    m.texts.Router0["show ephone"] = "private-value";
    assert.equal(checks.read(1).record.result.up,2);
    const res = checks.read(2).record.result;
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
        assert.equal(checks.read(1).record.result.up,2);
        m.network.get("phone1").getName = () => "other";
    }
    assert.throws(()=>checks.read(kind === "phone" ? 2 : 1), /TELEMETRY_(INCOMPLETE|PHONE)/);
}
if (process.argv.includes("--compiled")) {
    const plan=JSON.parse(fs.readFileSync(0,"utf8"));
    const m=simulate(plan);
    const counts=[];
    let up=0;
    for(const name of m.code.hosts()) {
        const r=m.code.registrations(name);
        counts.push(r.registered);
        assert.equal(r.registered,r.expected);
        assert.equal(r.verified,r.expected>0);
        up+=m.code.connectivity(name).up;
    }
    console.log(JSON.stringify({counts:counts.sort((a,b)=>a-b),up,queries:m.log.length}));
} else console.log("closed telemetry checks passed");
