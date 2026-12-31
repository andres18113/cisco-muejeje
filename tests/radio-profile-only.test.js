// One profile call on CAM-01, judged only by readings the setter cannot echo.
const assert = require("node:assert/strict"), fs = require("node:fs"), vm = require("node:vm");
const source = ["radio-pilot","radio-profile-only"].map(k=>
    fs.readFileSync("EXTENSION/deployment/"+k+".js","ascii")).join("\n");
const plan = JSON.parse(fs.readFileSync(0,"utf8"));
assert.equal(plan.profile,"radio-profile-only");
const HEAD = "IP address       Client-ID/              Lease expiration        Type\n" +
    "                 Hardware address\n";
const row = (ip,mac) => ip+"      "+mac+"           --                     Automatic\n";
const mac = i => "0200.0000.000"+i, zero = "0000.0000.0000";
function fixture(o = {}) {
    const f = {moves:0,wall:10000,sim:0,live:true,custody:true,context:"C",log:{},order:[],writes:[],effects:[],rx:[[],[]],selected:[],
        ips:{},networks:{},table:HEAD,queries:0,assigned:null,profiles:{}};
    const uuid = n => "{12345678-1000-4000-a000-"+String(n).padStart(12,"0")+"}";
    const secret = {get key(){throw Error("secret read");},get password(){throw Error("secret read");},
        get userID(){throw Error("secret read");}};
    const nodes = plan.devices.map((d,i)=>{
        const x=i===0?1269.51:1224.51, y=i===0?1236.93:1232;
        let ssid="FactoryRadio";
        const router = i===8, ap = i<2;
        const device = {getPower:()=>true,getGlobalXPhysicalWS:()=>x,getGlobalYPhysicalWS:()=>y,
            getModel:()=>d.model,getType:()=>router?0:ap?7:39,
            moveByInPhysicalWS(dx,dy){
                assert.deepEqual([i,dx,dy,f.writes.length,f.moves],[2,0,0,8,0]);
                assert(f.log["profile-zero-intent"]);f.moves++;
                if(o.onZero)o.onZero(f);
                return false;
            },setPower(){throw Error("power");}};
        const port = {getName:()=>router?"FastEthernet0/0":ap?"Port 1":"Wireless0",getOwnerDevice:()=>device,
            getType:()=>ap?9:13,isWirelessPort:()=>true,getMacAddress:()=>mac(i),isPowerOn:()=>true,
            isPortUp:()=>true,isProtocolUp:()=>true,isDhcpClientOn:()=>true,
            getIpAddress:()=>router?"10.250.77.1":f.ips[i]||"0.0.0.0",
            getObjectUuid:()=>uuid(i+1),getLink:()=>antenna};
        const wired = {getName:()=>"Port 0",getOwnerDevice:()=>device,isPortUp:()=>true,isProtocolUp:()=>true};
        const antenna = {getPort:()=>port,getReceiverCount:()=>ap?f.rx[i].length:0,
            getReceiverAt:j=>nodes[f.rx[i][j]].antenna,getObjectUuid:()=>uuid(i+11)};
        f.profiles[i] = Object.defineProperties({name:"FactoryName",ssid:"FactoryLabel",networkType:7,strength:0,
            macAddress:zero,authenType:0,isDhcpEnabled:true,isDhcpv6Enabled:false,ipAddress:"0.0.0.0",
            subnetMask:"0.0.0.0",defaultGateway:"0.0.0.0",dnsServer:"0.0.0.0"},Object.getOwnPropertyDescriptors(secret));
        const nets=()=>f.networks[i] || (i===2 && f.moves && f.sim>=40000 ?
            [{ssid:"PT-PILOT-A",macAddress:mac(0),strength:1,networkType:7}]:[]);
        const proc = {getPort:()=>port,getOwnerDevice:()=>device,getAuthenType:()=>0,getEncryptType:()=>0,
            getSsid:()=>ssid,getCurrentApMac:()=>f.selected[i]===undefined?undefined:mac(f.selected[i]),
            getRadioBand:()=>0,getStandardChannel:()=>0,getNetworkType:()=>ap?3:7,
            isSsidBrdCastEnabled:()=>true,isMacFilterEnabled:()=>false,isAccessAllowed:()=>false,getMacAddressCount:()=>0,
            getCurrentNetworkCount:()=>nets().length,getCurrentNetworkAt:j=>nets()[j],
            getProfileCount:()=>1,getCurrentProfile:()=>f.profiles[i],
            setSsid:v=>{assert.equal(f.log["radio-intent-"+i].ssid,v);f.writes.push(v);ssid=v;},
            setCurrentProfileStringIPs(...v){
                assert(f.log["profile-call-intent"]);assert(f.log["radio-gate-call"]);
                f.effects.push("call");
                assert.equal(i,2);
                assert.deepEqual(v,["FactoryName","PT-PILOT-A",7,mac(0),0,0,"","","",true,false,
                    "0.0.0.0","0.0.0.0","0.0.0.0","0.0.0.0"]);
                if(o.throws)throw Error("sensitive");
                const p=f.profiles[2];p.ssid=v[1];p.macAddress=v[3];
                if(o.echo)f.selected[2]=0;
                if(o.join){f.selected[2]=0;if(!o.deaf)f.rx[0]=[2];f.ips[2]="10.250.77.11";f.table=HEAD+row("10.250.77.11",mac(2));}
                return "returns" in o?o.returns:true;
            }};
        return Object.assign(device,{port,wired,antenna,proc,getPort:n=>n===port.getName()?port:n==="Port 0"&&ap?wired:null,
            getProcess:n=>!router&&n===(ap?"WirelessServer":"WirelessClient")?proc:null});
    });
    const net = {getDevice:n=>nodes[plan.devices.findIndex(d=>d.name===n)]};
    const ipc = {network:()=>net,simulation:()=>({isSimulationMode:()=>false,getCurrentSimTime:()=>f.sim})};
    const r = {role:"deploy",step:"radio",filename:"",fileAttempt:false,context:"C",
        config:{_leases:n=>{assert.equal(n,plan.devices[8].name);assert(f.log["profile-query-intent"]);
            f.queries++;if(f.queryError)throw Error(f.queryError);return f.table;}},
        physical:{custody:()=>f.custody,owns:(n,d)=>!!d&&net.getDevice(n)===d}};
    const a = {run:r};
    const env = {Date:{now:()=>f.wall},CM_PLAN:o.plan||plan,cmClosedLease:()=>{if(!f.live)throw Error("lost");},
        cmClosedContext:()=>f.context,cmClosedRecord:(a,k,v)=>{assert(!f.log[k],k);
            f.log[k]=JSON.parse(JSON.stringify(v));f.order.push(k);if(f.after)f.after(k);}};
    vm.runInNewContext(source,env);
    f.tick=()=>env.cmRadioPilot(ipc,r,a);f.nodes=nodes;f.r=r;f.env=env;
    if(o.before)o.before(f);
    f.tick();f.sim=10000;
    return f;
}
function applied(o){
    const f=fixture(o);
    for(let j=0;j<9;j++)assert.equal(f.tick().done,false);
    assert.equal(f.writes.length,8);
    assert.equal(f.moves,1);
    assert.equal(f.log["profile-zero-returned"].returned,false);
    assert(f.log["radio-zero-immediate"]);
    return f;
}
function next(f,ms=f.log["profile-call-returned"] ? 30000 : 15000){
    const seen=f.order.length;
    f.sim+=ms-1;assert.equal(f.tick().done,false);assert.equal(f.order.length,seen);
    f.sim++;return f.tick().done;
}
const last=f=>{next(f);next(f);return next(f,60000);};
const called=o=>{const f=applied(o);assert(!next(f));assert(!next(f));assert.deepEqual(f.effects,["call"]);return f;};
function stopped(f,reason,outcome="NOT_TESTED",effects=[]){
    const end=f.log["profile-end"];
    assert.deepEqual([end.reason,end.outcome,end.verified],[reason,outcome,false]);
    assert.deepEqual(f.effects,effects);
    assert(f.queries<=1);assert(!end.unread||end.unread.length===Math.min(20,end.gaps));
    assert.throws(f.tick,/SPENT/);
    assert(f.queries<=1);
    assert(!JSON.stringify(f.log).match(/0200\.0000|020000|10\.250|12345678|Factory|sensitive|Automatic|Client-ID/),
        "records keep labels only");
}
const cell=(f,stage,i=2)=>f.log["radio-"+stage].rows[i].diagnostics;
const cuts=["first","second"];
// Lease and receiver on the subject only, with untouched controls.
let f=called({join:true});
for(const cut of cuts){
    assert.deepEqual(f.log["radio-"+cut].rows.slice(2).map(v=>v.diagnostics.profileSsid),Array(6).fill("DIFFERENT"));
    assert.deepEqual(f.log["radio-"+cut].rows.slice(2).map(v=>v.ssidMatch),Array(6).fill(true));
    assert(f.log["profile-gateway-"+cut]);
}
assert.deepEqual(f.log["profile-zero-intent"].before,f.log["profile-zero-returned"].after);
assert.equal(f.log["radio-first"].start-f.log["radio-applied-7"].sim,15000);
assert.deepEqual(["zero-immediate","first","second"].map(k=>cell(f,k).networks.length),[0,0,1]);
assert(f.log["radio-second"].start-f.log["radio-applied-7"].sim===30000);
assert.deepEqual(["profile-call-intent","radio-gate-call","profile-call-returned","radio-returned"]
    .map(k=>f.order.indexOf(k)).map((n,i,v)=>i?n>v[i-1]:n>f.order.indexOf("radio-second")),Array(4).fill(true));
assert(last(f));stopped(f,"OBSERVED","SUBJECT_LEASE",["call"]);
assert.equal(f.queries,1);
assert.deepEqual(["returned","early","middle","late"].map(k=>cell(f,k).ipState),Array(4).fill("POOL"));
assert.deepEqual([0,1].map(i=>[cell(f,"first",i).ssidBroadcast,cell(f,"first",i).macFilter,
    cell(f,"first",i).macFilterCount]),[[true,false,0],[true,false,0]]);
assert.deepEqual(f.log["profile-leases"].rows.map(v=>v.lease),["MATCH",...Array(5).fill("NONE")]);
const ends=(g,...v)=>{const e=g.log["profile-end"];assert.deepEqual([e.lease,e.radio,e.route,e.gaps],v);};
ends(f,"MATCH","A",true,0);
assert(f.order.indexOf("profile-gateway-end")>f.order.indexOf("profile-leases"));
assert.deepEqual([0,1,2].map(i=>cell(f,"late",i).x),[0,1,2].map(i=>cell(f,"baseline",i).x));
// An echo changes the profile fields and the current AP. It is no effect.
f=called({echo:true});last(f);stopped(f,"OBSERVED","NO_EFFECT",["call"]);ends(f,"NONE","NONE",true,0);
assert.deepEqual([cell(f,"late").profileSsid,cell(f,"late").profileBssid],["MATCH","A"]);
assert.equal(f.log["radio-late"].rows[2].current,"A");
assert.deepEqual(f.log["radio-late"].rows.slice(3).map(v=>v.diagnostics.profileSsid),Array(5).fill("DIFFERENT"));
// Partial, unknown and shared results never become a lease.
for(const [outcome,change] of [
    ["SUBJECT_RADIO_ONLY",g=>g.rx[0]=[2]],
    ["INCONCLUSIVE",g=>g.rx[1]=[2]],
    ["INCONCLUSIVE",g=>g.nodes[0].antenna.getReceiverCount=()=>undefined],
    ["INCONCLUSIVE",g=>g.ips[2]="10.250.77.11"],
    ["INCONCLUSIVE",g=>g.nodes[2].port.getIpAddress=()=>{throw Error("sensitive");}],
    ["INCONCLUSIVE",g=>g.table=HEAD+row("10.250.77.12",mac(2))],
    ["INCONCLUSIVE",g=>g.table=HEAD+row("10.250.77.12",mac(9))],
    ["INCONCLUSIVE",g=>g.table="odd"],["INCONCLUSIVE",g=>g.queryError="IOS_INCOMPLETE"],
    ["CONTROL_CHANGED",g=>g.selected[4]=0],["CONTROL_CHANGED",g=>g.rx[0]=[2,3]],
    ["CONTROL_CHANGED",g=>g.ips[6]="10.250.77.12"],["CONTROL_CHANGED",g=>g.table=HEAD+row("10.250.77.12",mac(5))]
]){f=called();change(f);last(f);stopped(f,"OBSERVED",outcome,["call"]);}
f=called({join:true});f.selected[7]=1;last(f);stopped(f,"OBSERVED","CONTROL_CHANGED",["call"]);
// The lease and the receivers stay separate. A lease alone is uncorroborated.
const joined=(change,o={join:true})=>{const g=called(o);change(g);last(g);return g;};
for(const [outcome,change,...facts] of [
    ["INCONCLUSIVE",g=>g.rx[0]=[],"MATCH","LOST_A",true,0],
    ["INCONCLUSIVE",g=>g.rx=[[],[2]],"MATCH","BOTH",true,0],
    ["INCONCLUSIVE",g=>g.rx=[[2],[2]],"MATCH","BOTH",true,0],
    ["INCONCLUSIVE",g=>g.selected[2]=1,"MATCH","A",true,0],
    ["INCONCLUSIVE",g=>g.table=HEAD+row("10.250.77.11",mac(2)).replace("Automatic","Manual"),"UNREAD","A",true,0],
    ["INCONCLUSIVE",g=>g.table="","UNREAD","A",true,0],
    ["INCONCLUSIVE",g=>g.table=row("10.250.77.11",mac(2)),"UNREAD","A",true,0],
    ["INCONCLUSIVE",g=>g.queryError="IOS_INCOMPLETE","UNREAD","A",true,0]
]){
    f=joined(change);stopped(f,"OBSERVED",outcome,["call"]);ends(f,...facts);
}
f=called({join:true,deaf:true});last(f);stopped(f,"OBSERVED","LEASE_WITHOUT_RECEIVER",["call"]);
ends(f,"MATCH","NONE",true,0);
// A partial table is kept for review and gives no lease, and no absence either.
f=joined(g=>g.table=HEAD+row("10.250.77.11",mac(2))+"cut off");
assert.deepEqual(["code","header","odd","total"].map(k=>f.log["profile-leases"][k]),["PARTIAL",2,1,1]);
assert.equal(f.log["profile-leases"].rows[0].lease,"MATCH");stopped(f,"OBSERVED","INCONCLUSIVE",["call"]);
for(const [table,code] of [["","NO_LINES"],["  \r\n","NO_LINES"],[HEAD.split("\n")[0],"PARTIAL"],
    ["Hardware address\n","PARTIAL"],[HEAD+"x","PARTIAL"]]){
    f=joined(g=>g.table=table,{});assert.equal(f.log["profile-leases"].code,code);
    stopped(f,"OBSERVED","INCONCLUSIVE",["call"]);ends(f,"UNREAD","NONE",true,0);
}
// One bad cut is enough, even if every later cut is clean again.
const legs=["returned","early","middle","late"];
function during(at,change,undo,o={join:true}){
    const g=applied(o);next(g);
    const seen={"returned":"profile-call-returned","early":"radio-returned","middle":"radio-early","late":"radio-middle"};
    g.after=k=>{if(k===seen[at])change(g);if(k==="radio-"+at)undo(g);};
    assert(!next(g));assert(last(g));return g;
}
for(const at of legs){
    for(const [change,undo] of [
        [g=>g.selected[4]=0,g=>g.selected[4]=undefined],[g=>g.rx[0]=[2,3],g=>g.rx[0]=[2]],
        [g=>g.rx[1]=[7],g=>g.rx[1]=[]],[g=>g.rx[0]=[2,1],g=>g.rx[0]=[2]],[g=>g.ips[6]="10.250.77.12",g=>delete g.ips[6]],
        [g=>g.profiles[5].ssid="PT-PILOT-A",g=>g.profiles[5].ssid="FactoryLabel"],
        [g=>g.nodes[3].proc.getProfileCount=()=>2,g=>g.nodes[3].proc.getProfileCount=()=>1]
    ]){f=during(at,change,undo);stopped(f,"OBSERVED","CONTROL_CHANGED",["call"]);}
    f=during(at,g=>g.nodes[1].proc.getStandardChannel=()=>5,g=>g.nodes[1].proc.getStandardChannel=()=>0);
    stopped(f,"CONSTANT_CHANGED","NOT_ISOLATED",["call"]);
    f=during(at,g=>g.nodes[4].port.isDhcpClientOn=()=>false,g=>g.nodes[4].port.isDhcpClientOn=()=>true);
    stopped(f,"DHCP_CHANGED","NOT_ISOLATED",["call"]);
    for(const o of [{join:true},{}])for(const [key,i,change,undo] of [
        ["receiversA",0,g=>{g.keep=g.nodes[0].antenna.getReceiverCount;g.nodes[0].antenna.getReceiverCount=()=>undefined;},
            g=>g.nodes[0].antenna.getReceiverCount=g.keep],
        ["receiversB",0,g=>{g.keep=g.nodes[1].antenna.getReceiverCount;g.nodes[1].antenna.getReceiverCount=()=>undefined;},
            g=>g.nodes[1].antenna.getReceiverCount=g.keep],
        ["current",5,g=>{g.keep=g.nodes[5].proc.getCurrentApMac;g.nodes[5].proc.getCurrentApMac=()=>{throw Error("sensitive");};},
            g=>g.nodes[5].proc.getCurrentApMac=g.keep],
        ["ipState",6,g=>{g.keep=g.nodes[6].port.getIpAddress;g.nodes[6].port.getIpAddress=()=>undefined;},
            g=>g.nodes[6].port.getIpAddress=g.keep],
        ["dhcpPort",7,g=>g.nodes[7].port.isDhcpClientOn=undefined,g=>g.nodes[7].port.isDhcpClientOn=()=>true],
        ["profileSsid",4,g=>{g.keep=g.profiles[4].ssid;g.profiles[4].ssid=1;},g=>g.profiles[4].ssid=g.keep],
        ["getStandardChannel",1,g=>g.nodes[1].proc.getStandardChannel=undefined,g=>g.nodes[1].proc.getStandardChannel=()=>0]
    ]){
        f=during(at,change,undo,o);stopped(f,"OBSERVED","INCONCLUSIVE",["call"]);
        assert(f.log["profile-end"].unread.includes(at+"/"+i+"/"+key),at+key);
        assert(f.log["profile-end"].unread.length<=20);
    }
}
// CAM-01 near AP-02, or a lost receiver or address, in one cut only.
for(const at of legs.slice(0,3)){
    f=during(at,g=>g.rx[1]=[2],g=>g.rx[1]=[]);stopped(f,"OBSERVED","INCONCLUSIVE",["call"]);ends(f,"MATCH","BOTH",true,0);
    f=during(at,g=>g.rx[0]=[2],g=>g.rx[0]=[],{});stopped(f,"OBSERVED","INCONCLUSIVE",["call"]);ends(f,"NONE","LOST_A",true,0);
    f=during(at,g=>g.ips[2]="10.250.77.11",g=>delete g.ips[2],{});stopped(f,"OBSERVED","INCONCLUSIVE",["call"]);
}
// Unread controls before the call block the write.
f=applied({join:true});f.nodes[6].port.getIpAddress=()=>undefined;next(f);f.nodes[6].port.getIpAddress=()=>"0.0.0.0";
assert(next(f));stopped(f,"CONTROL_UNCERTAIN");
assert.deepEqual(f.log["profile-end"].unread,["first/6/ipState"]);
f=applied({join:true,before:g=>g.nodes[1].proc.isMacFilterEnabled=undefined});next(f);assert(next(f));
stopped(f,"CONTROL_UNCERTAIN");assert(f.log["profile-end"].unread.includes("first/1/macFilter"));
f=applied({join:true});next(f);f.after=k=>{if(k==="profile-call-intent")f.nodes[6].port.getIpAddress=()=>undefined;
    if(k==="radio-gate-call")f.nodes[6].port.getIpAddress=()=>"0.0.0.0";};
assert(next(f));stopped(f,"CONTROL_UNCERTAIN");
assert.deepEqual(f.log["profile-end"].unread,["gate-call/6/ipState"]);
// The route must hold after the query, for the lease and for the absence.
for(const o of [{join:true},{}])for(const change of [g=>g.nodes[8].port.isPortUp=()=>false,
    g=>g.nodes[8].port.isProtocolUp=undefined,g=>g.nodes[8].port.getIpAddress=()=>"10.250.77.2",
    g=>g.nodes[0].wired.isPortUp=()=>false]){
    f=called(o);f.after=k=>{if(k==="profile-query-intent")change(f);};last(f);
    stopped(f,"OBSERVED","INCONCLUSIVE",["call"]);assert.equal(f.log["profile-end"].route,false);assert.equal(f.queries,1);
}
f=called({join:true});f.after=k=>{if(k==="profile-leases")f.custody=false;};assert.throws(()=>last(f),/CONFLICT/);
assert(f.log["profile-leases"]);assert(!f.log["profile-end"]);
// Fixed conditions, before and after the call.
const still=[
    g=>g.nodes[5].getGlobalYPhysicalWS=()=>1,
    g=>g.nodes[1].proc.getStandardChannel=()=>5,g=>g.nodes[0].proc.getNetworkType=()=>7,
    g=>g.nodes[3].proc.getRadioBand=()=>1,g=>g.nodes[0].proc.isMacFilterEnabled=()=>true,
    g=>g.nodes[1].proc.isSsidBrdCastEnabled=()=>false,g=>g.nodes[0].proc.getMacAddressCount=()=>1,
    g=>g.nodes[4].port.isPowerOn=()=>false,g=>g.nodes[0].getPower=()=>false];
const dhcp=[g=>g.nodes[5].port.isDhcpClientOn=()=>false,g=>{g.profiles[7].isDhcpEnabled=false;}];
const lost=[g=>g.nodes[4].port.isProtocolUp=()=>false,g=>g.nodes[6].port.isPortUp=undefined,
    g=>g.nodes[0].antenna.getReceiverCount=()=>undefined,g=>g.nodes[3].proc.getCurrentApMac=()=>"0000.0000.0000",
    g=>g.nodes[2].port.getIpAddress=()=>{throw Error("sensitive");}];
for(const [code,list] of [["CONSTANT_CHANGED",still],["DHCP_CHANGED",dhcp],["INELIGIBLE",lost]])for(const change of list){
    f=applied();change(f);assert(next(f));stopped(f,code);
    f=applied();next(f);change(f);assert(next(f));stopped(f,code);
    f=applied();next(f);f.after=k=>{if(k==="profile-call-intent")change(f);};
    assert(next(f));stopped(f,code);assert.equal(f.log["profile-call-cancelled"].reason,code);
    if(code==="INELIGIBLE")continue;
    f=called({join:true});change(f);last(f);stopped(f,code,"NOT_ISOLATED",["call"]);
}
// The radio of the subject may follow its AP after the call.
f=called({join:true});f.nodes[2].proc.getStandardChannel=()=>3;f.nodes[2].proc.getNetworkType=()=>3;
last(f);stopped(f,"OBSERVED","SUBJECT_LEASE",["call"]);
// Any doubt about the factory profile stops at the first cut.
const P=(k,v,i=2)=>g=>{if(v===undefined)delete g.profiles[i][k];else g.profiles[i][k]=v;};
for(const [code,change] of [
    ["NO_METHOD",g=>delete g.nodes[2].proc.setCurrentProfileStringIPs],
    ["PROFILE_COUNT",g=>g.nodes[2].proc.getProfileCount=()=>2],
    ["REFERENCE_PROFILE_COUNT",g=>g.nodes[7].proc.getProfileCount=()=>0],
    ["PROFILE_UNREADABLE",P("name","")],["PROFILE_UNREADABLE",P("name",undefined)],
    ["PROFILE_UNREADABLE",P("name","a\u0007")],["PROFILE_UNREADABLE",P("ssid",undefined)],
    ["PROFILE_UNREADABLE",P("isDhcpv6Enabled",undefined)],["PROFILE_UNREADABLE",P("isDhcpEnabled",1)],
    ["PROFILE_UNREADABLE",g=>g.nodes[2].proc.getCurrentProfile=()=>null],
    ["PROFILE_ADDRESS",P("ipAddress",undefined)],["PROFILE_ADDRESS",P("dnsServer","256.0.0.1")],
    ["PROFILE_ADDRESS",P("subnetMask",0)],["PROFILE_ADDRESS",P("defaultGateway","")],
    ["SECURITY",P("authenType",2)],["SECURITY",P("authenType",undefined)],["NETWORK_TYPE",P("networkType",0)],
    ["NETWORK_TYPE",g=>{g.profiles[2].networkType=g.profiles[7].networkType=5;}],
    ["NOT_FACTORY",P("ssid","Office")],["NOT_FACTORY",P("ipAddress","10.1.1.4")],
    ["PROFILE_PRESET",g=>{g.profiles[2].ssid=g.profiles[7].ssid="PT-PILOT-A";}],
    ["PROFILE_PRESET",g=>{g.profiles[2].ssid=g.profiles[7].ssid="PT-PILOT-B";}],
    ["DHCP_OFF",g=>{g.profiles[2].isDhcpEnabled=g.profiles[7].isDhcpEnabled=false;}],
    ["DHCP_OFF",g=>g.nodes[2].port.isDhcpClientOn=()=>false],
    ["DHCP_OFF",g=>g.nodes[2].port.isDhcpClientOn=undefined]
]){
    f=applied({before:change});assert(next(f),code);stopped(f,code);assert.equal(f.queries,1);
    if(!/PRESET|DHCP_OFF/.test(code)){f=applied();next(f);change(f);assert(next(f),code);
        stopped(f,f.nodes[2].proc.getCurrentProfile()&&f.profiles[2].isDhcpEnabled===true?code:"DHCP_CHANGED");}
}
for(const change of [g=>g.nodes[8].port.isPortUp=()=>false,g=>g.nodes[8].port.isProtocolUp=()=>false,
    g=>g.nodes[8].port.getIpAddress=()=>"10.250.77.2",g=>g.nodes[0].wired.isPortUp=()=>false])for(const n of [0,1]){
    f=applied();if(n)next(f);change(f);assert(next(f));stopped(f,"GATEWAY_NOT_READY");
    assert.equal(f.queries,0);assert.equal(f.log["profile-leases"].code,"SKIPPED");
}
// Two different automatic addresses after a matching first window must
// still veto the intervention, even with DHCP enabled at both endpoints.
f=applied();assert(!next(f));
for(const i of [2,7])f.ips[i]=f.profiles[i].ipAddress="169.254.11."+i;
assert(next(f));stopped(f,"NOT_FACTORY");assert(!f.log["profile-call-intent"]);
// A signal before the call means the profile was not needed.
for(const signal of [g=>g.selected[4]=0,g=>g.rx[0]=[3],g=>g.ips[6]="10.250.77.12"]){
    for(const n of [0,1]){
        f=applied();if(n)next(f);signal(f);assert(!next(f));assert(next(f,30000));stopped(f,"SIGNAL_WITHOUT_PROFILE");
    }
    f=applied();next(f);f.after=k=>{if(k==="profile-call-intent")signal(f);};
    assert(!next(f));assert(next(f,30000));stopped(f,"SIGNAL_WITHOUT_PROFILE");
}
// Authority must survive every journal write between the decision and the
// effect. A receipt already on disk never replaces it.
const damage={lease:g=>g.live=false,context:g=>g.context="D",custody:g=>g.custody=false,owner:g=>g.r.step="save",
    role:g=>g.r.role="reopen",saved:g=>g.r.filename="x",attempt:g=>g.r.fileAttempt=true,
    journal:()=>{throw Error("sensitive");}};
for(const label of ["profile-zero-intent","radio-zero-gate"]){
    f=fixture();for(let j=0;j<8;j++)f.tick();
    f.after=k=>{if(k===label)f.selected[2]=0;};
    assert(!f.tick().done);assert.equal(f.moves,0);
    assert(next(f,30000));stopped(f,"SIGNAL_WITHOUT_PROFILE");
}
f=applied();next(f);f.after=k=>{if(k==="radio-gate-call")f.selected[2]=0;};
assert(!next(f));assert(next(f,30000));stopped(f,"SIGNAL_WITHOUT_PROFILE");
f=applied();next(f);f.after=k=>{if(k==="radio-gate-call")f.networks[2]=[];};
assert(next(f));stopped(f,"NO_DETECTION_A");
f=applied();f.profiles[4].ssid="PT-PILOT-A";next(f);f.profiles[4].ssid="FactoryLabel";
assert(next(f));stopped(f,"CONTROL_UNCERTAIN");
f=applied();f.nodes[2].getGlobalXPhysicalWS=()=>1224.51001;
assert.throws(()=>next(f),/ZERO_DRIFT/);assert.throws(f.tick,/SPENT/);
assert.deepEqual([f.moves,f.effects],[1,[]]);
const entryA = {ssid:"PT-PILOT-A",macAddress:mac(0)};
for(const who of [2,7])for(const key of ["profile-zero-intent","radio-zero-gate"]){
    f=fixture();for(let j=0;j<8;j++)f.tick();
    f.after=k=>{if(k===key)f.networks[who]=[entryA];};
    assert(f.tick().done);assert.equal(f.moves,0);stopped(f,"PRIOR_NETWORK");
}
f=applied();f.networks[7]=[entryA];next(f);f.networks[7]=[];
assert(next(f));stopped(f,"CONTROL_UNCERTAIN");
for(const nets of [[],[null],[entryA,entryA],[{ssid:"PT-PILOT-A",macAddress:mac(1)},{ssid:"PT-PILOT-B",macAddress:mac(0)}]]){
    f=applied();next(f);f.networks[2]=nets;assert(next(f));stopped(f,"NO_DETECTION_A");
}
f=applied();next(f);f.after=k=>{if(k==="profile-call-intent")f.networks[2]=[];};
assert(next(f));stopped(f,"NO_DETECTION_A");
for(const hurt of [...Object.values(damage),g=>g.nodes[2].port.getMacAddress=()=>mac(9),
    g=>g.nodes[2].getGlobalXPhysicalWS=()=>22,g=>g.sim+=15000]){
    for(const label of ["profile-zero-intent","radio-zero-gate"]){
        f=fixture();for(let j=0;j<8;j++)f.tick();
        f.after=k=>{if(k===label)hurt(f);};
        assert.throws(f.tick,/CONFLICT/);assert.throws(f.tick,/SPENT/);
        assert.deepEqual([f.moves,f.effects],[0,[]]);
    }
}
for(const onZero of [g=>g.nodes[2].getGlobalXPhysicalWS=()=>1225,g=>g.custody=false,
    g=>g.nodes[2].getGlobalYPhysicalWS=()=>NaN,()=>{throw Error("failed");}]){
    f=fixture({onZero});for(let j=0;j<8;j++)f.tick();
    assert.throws(f.tick,/CONFLICT/);assert.throws(f.tick,/SPENT/);
    assert.deepEqual([f.moves,f.effects],[1,[]]);
}
for(const [kind,hurt] of Object.entries(damage)){
    for(const label of ["profile-gateway-second","profile-call-intent","radio-gate-call"]){
        f=applied();next(f);f.after=k=>{if(k===label)hurt(f);};
        assert.throws(()=>next(f),/CONFLICT/,kind+label);assert.deepEqual([f.effects,f.queries],[[],0]);
        assert(!f.log["profile-end"]);assert.throws(f.tick,/SPENT/);assert.deepEqual(f.effects,[]);
    }
    f=applied({before:P("name","")});f.after=k=>{if(k==="profile-query-intent")hurt(f);};
    assert.throws(()=>next(f),/CONFLICT/);assert.equal(f.queries,0);assert.throws(f.tick,/SPENT/);assert.equal(f.queries,0);
    f=fixture();for(let j=0;j<3;j++)f.tick();const n=f.writes.length;
    f.after=k=>{if(k==="radio-intent-"+n)hurt(f);};
    assert.throws(f.tick,/CONFLICT/);assert.equal(f.writes.length,n);
    f=applied();next(f);f.after=k=>{if(k==="profile-call-returned")hurt(f);};
    assert.throws(()=>next(f),/CONFLICT/);assert.throws(f.tick,/SPENT/);assert.deepEqual(f.effects,["call"]);assert.equal(f.queries,0);
}
for(const change of [g=>g.nodes[2].port.getMacAddress=()=>mac(9),g=>g.nodes[0].port.getMacAddress=()=>mac(9),
    g=>g.profiles[2].name="Other",g=>g.nodes[2].proc.getAuthenType=()=>2]){
    f=applied();next(f);f.after=k=>{if(k==="radio-gate-call")change(f);};
    assert.throws(()=>next(f),/CONFLICT/);assert.deepEqual(f.effects,[]);
}
// The call is never repeated. A bad answer is only observed.
for(const returns of [false,undefined,1]){f=called({returns});last(f);stopped(f,"SETTER_NOT_TRUE","INCONCLUSIVE",["call"]);}
f=applied({throws:true});next(f);assert.throws(()=>next(f),/IPC_CONFLICT/);assert.throws(f.tick,/SPENT/);
assert.deepEqual(f.effects,["call"]);assert.equal(f.queries,0);assert(!f.log["profile-end"]);
f=called();f.nodes[2].proc.getProfileCount=()=>2;last(f);stopped(f,"PROFILE_COUNT_CHANGED","INCONCLUSIVE",["call"]);
f=called();f.nodes[2].port.isDhcpClientOn=()=>false;last(f);stopped(f,"DHCP_CHANGED","NOT_ISOLATED",["call"]);
f=called();f.wall+=150000;assert(f.tick().done);stopped(f,"TIMEOUT_early","INCONCLUSIVE",["call"]);
f=applied();f.wall+=149999;assert(!f.tick().done);f.wall++;assert(f.tick().done);stopped(f,"TIMEOUT_first");
// Networks: at most two, labels only, unknown when unreadable.
f=applied();f.networks[3]=[{ssid:"Secret net",macAddress:mac(9),strength:-1,networkType:3},null,{ssid:"X"}];
f.networks[4]=[{ssid:"PT-PILOT-B",macAddress:mac(1),strength:NaN,networkType:"x"}];
f.profiles[5].ssid="PT-PILOT-A";f.nodes[6].proc.getCurrentProfile=()=>{throw Error("sensitive");};next(f);
assert.deepEqual(cell(f,"first",3).networks,[{ssid:"OTHER",bssid:"OTHER",strength:-1,type:3},
    {ssid:"UNKNOWN",bssid:"UNKNOWN",strength:null,type:null}]);
assert.deepEqual(cell(f,"first",4).networks,[{ssid:"B",bssid:"B",strength:null,type:null}]);
assert.deepEqual([3,5,6].map(i=>cell(f,"first",i).profileSsid),["DIFFERENT","MATCH","UNKNOWN"]);
assert(!JSON.stringify(f.log).includes("Secret"));
f=applied({before:P("name","")});f.queryError="IOS_IDENTITY";assert.throws(()=>next(f),/IPC_CONFLICT/);
assert.equal(f.queries,1);assert.throws(f.tick,/SPENT/);
const env=fixture().env, spec=plan.experiment, host=plan.devices[8].name;
const stations=[{name:"X",mac:"020000000002",ip:"10.250.77.11"},{name:"Y",mac:"020000000003",ip:"0.0.0.0"}];
const read=t=>JSON.parse(JSON.stringify(env.cmRadioLeases(t,host,stations,spec)));
const code=t=>read(t).code, cells=t=>read(t).rows.map(v=>v.lease);
const good=row("10.250.77.11",mac(2));
assert.deepEqual(read(HEAD),{code:"EMPTY_TABLE",header:2,odd:0,total:0,foreign:0,rows:[{name:"X",lease:"NONE"},{name:"Y",lease:"NONE"}]});
assert.deepEqual(cells(host+"#show ip dhcp binding\r\n"+(HEAD+good).replace(/\n/g,"\r\n")+host+"#"),["MATCH","NONE"]);
assert.deepEqual(cells(HEAD+row("10.250.77.11","0102.0000.0000.02")),["MATCH","NONE"]);
assert.deepEqual(cells(HEAD+row("10.250.77.12",mac(2))+row("10.250.77.13",mac(3))),["OTHER","OTHER"]);
assert.equal(read(HEAD+row("10.250.77.12",mac(7))).foreign,1);
assert.equal(code(HEAD+good),"LEASES");
for(const none of ["","\n",host+"#show ip dhcp binding\n"+host+"#"])assert.deepEqual(read(none),{code:"NO_LINES"});
const [top,sub]=HEAD.split("\n");
for(const bad of [top,sub,top+"\n"+good,sub+"\n"+top+"\n"+good,top+"\n"+top+"\n"+sub+"\n"+good,good+HEAD,HEAD+sub,
    HEAD+"User name\n"+good,HEAD+good.replace("Automatic","Manual"),HEAD+good.replace("Automatic","automatic"),
    HEAD+good.replace("Automatic",""),good,HEAD+HEAD,HEAD+good+good,HEAD+good+row("10.250.77.12",mac(2)),HEAD+"% Invalid input",
    HEAD+row("10.250.77.999",mac(2)),HEAD+row("10.250.77.11","0200.0000"),HEAD+good+"10.250.77.1",
    HEAD+" --More-- "])assert.equal(code(bad),"PARTIAL",bad);
stations[0].ip="10.250.77.5";
assert.deepEqual(cells(HEAD+row("10.250.77.5",mac(2))),["OTHER","NONE"]);
// The plan itself is fixed.
for(const change of [p=>p.links[0].type=8100,p=>p.links[0].pb="Port 1",p=>p.links[0].b=p.devices[1].name,
    p=>p.links.push(p.links[0]),p=>p.actions.pop(),p=>p.devices[8].model="2911",p=>p.experiment.subject=3,
    p=>p.devices.pop(),p=>p.experiment.settle_ms=1]){
    const other=JSON.parse(JSON.stringify(plan));change(other);
    assert.throws(()=>fixture({plan:other}),/PLAN_CONFLICT|IPC_CONFLICT/);
}
f=applied();f.r.role="reopen";assert.throws(f.tick,/OWNER/);
console.log("Profile mock checks passed");
