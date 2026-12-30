// AP-01 takes the factory profile label of CAM-01. No station is ever written.
const assert = require("node:assert/strict"), fs = require("node:fs"), vm = require("node:vm");
const read=k=>fs.readFileSync("EXTENSION/deployment/"+k+".js","ascii");
const ref=read("radio-profile-only");
const source=[read("radio-pilot"),ref.slice(ref.indexOf("function cmRadioMac("),ref.indexOf("function cmRadioFactory(")),
    ref.slice(ref.indexOf("function cmProfileOnlyRow(")),read("radio-align")].join("\n");
assert(!/setCurrentProfile|addProfile|setPower|setAuthen|setEncrypt|reset\w*\(/.test(source));
const plan = JSON.parse(fs.readFileSync(0,"utf8"));
assert.equal(plan.profile,"radio-align");
const HEAD = "IP address       Client-ID/              Lease expiration        Type\n" +
    "                 Hardware address\n";
const row = (ip,mac) => ip+"      "+mac+"           --                     Automatic\n";
const mac = i => "0200.0000.000"+i, zero = "0000.0000.0000";
const CAM = "CamStockLabel", AP = "ApStockLabel";
function fixture(before) {
    const f = {moves:0,wall:10000,sim:0,live:true,custody:true,context:"C",log:{},order:[],writes:[],rx:[[],[]],selected:[],
        ips:{},networks:{},table:HEAD,queries:0,profiles:{},ssids:plan.devices.map((d,i)=>i<2?AP:CAM),
        counts:Array(8).fill(1),route:true,path:{},broadcast:true,filter:false,x:1224.51,up:Array(9).fill(true),auth:0,moveAnswer:false};
    const uuid = n => "{12345678-1000-4000-a000-"+String(n).padStart(12,"0")+"}";
    const secret = {get key(){throw Error("secret read");},get password(){throw Error("secret read");},
        get userID(){throw Error("secret read");}};
    const nodes = plan.devices.map((d,i)=>{
        const router = i===8, ap = i<2;
        const device = {getPower:()=>true,getGlobalXPhysicalWS:()=>ap?1269.51:f.x,getGlobalYPhysicalWS:()=>1232,
            getModel:()=>d.model,getType:()=>router?0:ap?7:39,
            moveByInPhysicalWS(dx,dy){
                assert.deepEqual([i,dx,dy,f.writes.length,f.moves],[2,0,0,1,0]);
                assert(f.log["align-zero-intent"]&&f.log["radio-gate"]);f.moves++;
                if(f.onZero)f.onZero(f);
                return f.moveAnswer;
            },setPower(){throw Error("power");}};
        const port = {getName:()=>router?"FastEthernet0/0":ap?"Port 1":"Wireless0",getOwnerDevice:()=>device,
            getType:()=>ap?9:13,isWirelessPort:()=>true,getMacAddress:()=>mac(i),isPowerOn:()=>true,
            isPortUp:()=>router?f.route&&!f.path.port:f.up[i],isProtocolUp:()=>router?f.route&&!f.path.protocol:f.protocol!==i,isDhcpClientOn:()=>f.dhcp!==i,
            getIpAddress:()=>router?f.path.address||"10.250.77.1":f.ips[i]||"0.0.0.0",
            getObjectUuid:()=>uuid(i+1),getLink:()=>antenna};
        const wired = {getName:()=>f.path.name||"Port 0",getOwnerDevice:()=>f.path.owner?null:device,isPortUp:()=>!f.path.up,isProtocolUp:()=>!f.path.upProtocol};
        const antenna = {getPort:()=>port,getReceiverCount:()=>ap?f.rx[i].length:0,
            getReceiverAt:j=>nodes[f.rx[i][j]].antenna,getObjectUuid:()=>uuid(i+11)};
        f.profiles[i] = Object.defineProperties({name:"FactoryName",ssid:CAM,networkType:7,strength:0,
            macAddress:zero,authenType:0,isDhcpEnabled:true,isDhcpv6Enabled:false,ipAddress:"0.0.0.0",
            subnetMask:"0.0.0.0",defaultGateway:"0.0.0.0",dnsServer:"0.0.0.0"},Object.getOwnPropertyDescriptors(secret));
        const nets=()=>f.networks[i]||[];
        const proc = {getPort:()=>port,getOwnerDevice:()=>device,getAuthenType:()=>f.auth,getEncryptType:()=>0,
            getSsid:()=>f.ssids[i],getCurrentApMac:()=>f.selected[i]===undefined?undefined:mac(f.selected[i]),
            getRadioBand:()=>0,getStandardChannel:()=>0,getNetworkType:()=>ap?3:7,
            isSsidBrdCastEnabled:()=>f.broadcast,isMacFilterEnabled:()=>f.filter,isAccessAllowed:()=>false,getMacAddressCount:()=>0,
            getCurrentNetworkCount:()=>nets().length,getCurrentNetworkAt:j=>nets()[j],
            getProfileCount:()=>f.counts[i],getCurrentProfile:()=>f.profiles[i],
            setSsid:v=>{assert(f.log["align-write-intent"]&&f.log["radio-ready"]&&f.log["radio-intent-"+i]);
                f.writes.push([i,v]);if(!f.ignored)f.ssids[i]=v;if(f.onWrite)f.onWrite(f);}};
        return Object.assign(device,{port,wired,antenna,proc,getPort:n=>n===port.getName()?port:n==="Port 0"&&ap?wired:null,
            getProcess:n=>!router&&n===(ap?"WirelessServer":"WirelessClient")?proc:null});
    });
    const net = {getDevice:n=>nodes[plan.devices.findIndex(d=>d.name===n)]};
    const ipc = {network:()=>net,simulation:()=>({isSimulationMode:()=>false,getCurrentSimTime:()=>f.sim})};
    const r = {role:"deploy",step:"radio",filename:"",fileAttempt:false,context:"C",
        config:{_leases:n=>{assert.equal(n,plan.devices[8].name);assert(f.log["align-query-intent"]);
            f.queries++;if(f.queryError)throw Error(f.queryError);return f.table;}},
        physical:{custody:()=>f.custody,owns:(n,d)=>!!d&&net.getDevice(n)===d}};
    const a = {run:r};
    const env = {Date:{now:()=>f.wall},CM_PLAN:f.plan||plan,cmClosedLease:()=>{if(!f.live)throw Error("lost");},
        cmClosedContext:()=>f.context,cmClosedRecord:(a,k,v)=>{assert(!f.log[k],k);
            f.log[k]=JSON.parse(JSON.stringify(v));f.order.push(k);if(f.after)f.after(k);}};
    vm.runInNewContext(source,env);
    f.tick=()=>env.cmRadioPilot(ipc,r,a);f.nodes=nodes;f.env=env;
    if(before)before(f);
    f.tick();f.sim=10000;
    return f;
}
const base = f => f.log["align-baseline"];
const join = (g,i,a=0) => {
    g.rx[a]=[...g.rx[a],i];g.selected[i]=a;g.ips[i]="10.250.77.1"+i;g.table+=row(g.ips[i],mac(i));
    g.networks[i]=[{ssid:CAM,macAddress:mac(a),strength:1,networkType:7}];
};
// Exact deadline: one millisecond early must not advance.
function next(f,ms){
    const n=f.order.length;
    f.sim+=ms-1;assert(!f.tick().done);assert.equal(f.order.length,n);f.sim++;return f.tick().done;
}
function clean(f){
    assert(!JSON.stringify(f.log).match(/StockLabel|FactoryName|"auth"|macFilter|"enc"|0200\.0000|10\.250|secret/));
    Object.values(f.log).forEach(v=>v.verified!==undefined&&assert.equal(v.verified,false));
}
function spent(f){assert.throws(f.tick,/SPENT/);}
function begin(before){
    const f=fixture(before);assert(!f.tick().done);
    assert.equal(base(f).code,"AP_DIFFERENT");assert.deepEqual([f.writes.length,f.moves,f.queries],[0,0,0]);
    return f;
}
function written(before){
    const f=begin(before);assert(!next(f,15000));assert.equal(f.writes.length,0);
    assert(!next(f,15000));assert.deepEqual(f.writes,[[0,CAM]]);
    assert(f.order.indexOf("align-write-intent")<f.order.indexOf("radio-ready"));
    assert(f.order.indexOf("radio-ready")<f.order.indexOf("radio-intent-0"));
    assert.equal(f.log["radio-intent-0"].ssid,undefined);
    assert.deepEqual(f.order.filter(k=>/^radio-(intent|applied)/.test(k)),["radio-intent-0","radio-applied-0"]);
    return f;
}
function finish(f){
    assert(!next(f,30000));assert(!next(f,30000));assert(next(f,60000));
    assert.equal(f.queries,1);assert.deepEqual(f.writes,[[0,CAM]]);spent(f);clean(f);
    return f.log["align-end"];
}
// 1. The matrix separates equality, unreadable parts and each inequality.
const stops = [
    ["MODE_MISMATCH",g=>g.nodes[2].proc.getAuthenType=()=>6],
    ["ALIGNED",g=>g.ssids[0]=CAM],
    ["ALIGNED",g=>g.ssids[0]=g.ssids[1]=CAM],
    ["CLIENT_PROFILE_DIFFERENT",g=>g.ssids[2]=AP],
    ["CLIENT_PROFILE_DIFFERENT",g=>g.profiles[2].ssid=AP],
    ["CLIENT_PROFILE_DIFFERENT",g=>g.profiles[2].ssid="Third"],
    ["CLIENT_UNREADABLE",g=>g.profiles[2].ssid=undefined],
    ["CLIENT_UNREADABLE",g=>g.profiles[2].ssid=7],
    ["CLIENT_UNREADABLE",g=>g.nodes[2].proc.getCurrentProfile=()=>null],
    ["CLIENT_UNREADABLE",g=>g.nodes[2].proc.getProfileCount=()=>{throw Error("x");}],
    ["PROFILE_COUNT",g=>g.counts[2]=2],["PROFILE_COUNT",g=>g.counts[2]=0],
    ["CONTROL_NOT_DISTINCT",g=>g.ssids[1]=CAM],
    ["NO_SETTER",g=>delete g.nodes[0].proc.setSsid],
];
for(const v of [""," ","Cam ", " Cam","x".repeat(33),"Cam\u00e9","a\nb"])
    stops.push(["PROFILE_UNUSABLE",g=>g.ssids[2]=g.profiles[2].ssid=v]);
for(const [code,before] of stops){
    const f=fixture(before);assert(f.tick().done,code);
    assert.equal(base(f).code,code);assert.deepEqual(f.order,["align-baseline"]);
    assert.deepEqual([f.moves,f.queries,f.writes.length],[0,0,0]);spent(f);clean(f);
}
let f=fixture(g=>{g.profiles[2].ssid=undefined;g.ssids[3]=AP;g.profiles[4].ssid=null;g.counts[5]=3;
    g.nodes[6].proc.getCurrentProfile=()=>{throw Error("x");};});
f.tick();let m=base(f).rows;
assert.deepEqual(Object.keys(m[0]),["name","ssidType","ssidFilled","equalsSubjectProfile"]);
assert.deepEqual([m[0].equalsSubjectProfile,m[2].profileType,m[2].ssidEqualsProfile,m[2].equalsAccessPoint],[null,"undefined",null,false]);
assert.deepEqual([m[3].equalsAccessPoint,m[3].ssidEqualsProfile,m[3].profileEqualsAccessPoint],[true,false,false]);
assert.deepEqual([m[4].profileType,m[4].ssidEqualsProfile,m[5].oneProfile,m[6].profileType],["null",null,false,"ERROR"]);
for(const r of m)for(const [k,v] of Object.entries(r))
    assert(k==="name"||(/Type$/.test(k)?/^(string|number|undefined|null|object|ERROR)$/.test(v):v===null||typeof v==="boolean"),k);
// An unqualified probe is described with the same matrix and without effects.
f=fixture(g=>g.auth=1);assert(f.tick().done);
assert.equal(base(f).code,"PROBE");assert.equal(base(f).components,"CLIENT_UNREADABLE");
assert.deepEqual(base(f).ready,Array(8).fill(false));assert.equal(base(f).rows[0].ssidType,"ERROR");
assert.deepEqual([f.writes.length,f.moves,f.queries],[0,0,0]);clean(f);
f=fixture(g=>g.nodes[4].proc.getCurrentApMac=()=>"bad");assert(f.tick().done);
assert.deepEqual([base(f).code,base(f).components,base(f).ready[4],base(f).ready[2]],["PROBE","AP_DIFFERENT",false,true]);
f=fixture(g=>g.custody=true);f.custody=false;assert.throws(f.tick,/OWNER/);assert(!base(f));
// A blank AP label is readable and different.
f=begin(g=>g.ssids[0]="");assert.deepEqual([base(f).rows[0].ssidFilled,base(f).rows[0].equalsSubjectProfile],[false,false]);
// 2. Match, then the single zero request, then an own lease on A.
f=written(g=>g.onZero=h=>join(h,2));
assert.equal(f.moves,0);assert.equal(f.log["align-immediate"].now.associated,false);
assert(!next(f,30000));assert.equal(f.moves,1);
let end=finish(f);
assert.deepEqual([end.written,end.zero,end.reason],[true,true,"OBSERVED"]);
assert.deepEqual(end.clients[0],{name:plan.devices[2].name,detectedBeforeZero:false,associatedBeforeZero:false,detectedAfterZero:true,associatedAfterZero:true});
assert(end.clients.slice(1).every(c=>!c.associatedAfterZero&&!c.detectedAfterZero));
assert.deepEqual(f.log["align-leases"].rows.map(v=>v.lease),["MATCH",...Array(5).fill("NONE")]);
assert.deepEqual(["early","middle","late"].map(k=>f.log["radio-"+k].start-f.log["align-zero-returned"].appliedAt),[30000,60000,120000]);
assert.equal(f.log["radio-aligned"].start-f.log["radio-applied-0"].sim,30000);
assert.deepEqual([f.log["radio-first"].start,f.log["radio-second"].start],[25000,40000]);
assert.equal(f.log["radio-late"].rows[2].diagnostics.networks[0].bssid,"A");
assert.equal(f.log["radio-aligned"].rows[0].ssidMatch,true);
assert(f.log["align-late"].clients.every(c=>!c.profileChanged)&&!f.log["align-late"].controlAp);
const pair=k=>["radio-"+k,"align-"+k];
assert.deepEqual(f.order,["align-baseline","radio-baseline","align-initial",...pair("first"),...pair("second"),"align-write-intent",...pair("ready"),
    "radio-intent-0","radio-applied-0",...pair("immediate"),...pair("aligned"),"align-zero-intent",...pair("gate"),"align-zero-returned",
    ...pair("after"),...pair("early"),...pair("middle"),...pair("late"),"align-query-intent","align-leases","align-end"]);
// 3. The match alone is enough. The zero request is withheld.
f=written(g=>g.onWrite=h=>{join(h,2);join(h,5);});next(f,30000);
assert.equal(f.moves,0);assert.equal(f.log["align-zero-skipped"].reason,"ASSOCIATION");assert(!f.log["align-zero-intent"]);
end=finish(f);assert.deepEqual(end.clients.map(c=>c.associatedBeforeZero),[true,false,false,true,false,false]);assert.equal(end.zero,false);
// Association lost before the decision still withholds the request.
f=written(g=>g.onWrite=h=>h.selected[4]=0);f.selected[4]=undefined;next(f,30000);
assert.equal(f.log["align-zero-skipped"].reason,"ASSOCIATION");
// 4. Detection without association still allows the refresh.
f=written();f.networks[2]=[{ssid:CAM,macAddress:mac(0),strength:1,networkType:7}];f.profiles[3].strength=5;next(f,30000);
assert.equal(f.moves,1);end=finish(f);
assert.deepEqual([end.clients[0].detectedBeforeZero,end.clients[0].associatedAfterZero,end.clients[1].detectedBeforeZero],[true,false,true]);
// 5. The untouched AP-02 is reported separately.
f=written();next(f,30000);join(f,6,1);finish(f);assert.equal(f.log["align-late"].controlAp,true);
// 6. Prior activity, a gap or a bad path before the write leaves AP-01 alone.
const prior=[g=>g.selected[3]=0,g=>g.rx[1]=[7],g=>g.networks[7]=[null],g=>g.profiles[5].strength=3,g=>g.ips[4]="10.250.77.20",
    g=>g.route=false,g=>g.filter=true,g=>g.broadcast=false,g=>g.up[6]=false,g=>g.nodes[5].proc.getCurrentApMac=()=>{throw Error("x");},
    g=>g.path.port=1,g=>g.path.protocol=1,g=>g.path.address="10.250.77.9",g=>g.path.up=1,g=>g.path.upProtocol=1,
    g=>g.protocol=4,g=>g.protocol=1,g=>g.dhcp=6,g=>g.ips[3]="bad",g=>g.counts[4]=2,g=>g.profiles[6].ssid=null,g=>g.profiles[6].strength=null,
    g=>g.nodes[0].antenna.getReceiverCount=()=>null,g=>g.nodes[3].proc.getCurrentNetworkCount=()=>null,g=>g.profiles[7].isDhcpEnabled=null,g=>g.nodes[1].antenna.getReceiverCount=()=>null];
for(const action of prior)for(const at of ["baseline","first","intent"]){
    f=at==="baseline"?fixture(action):begin();
    if(at==="baseline"&&/PROBE/.test((f.tick(),base(f).code)))continue;
    if(at==="first")action(f);
    next(f,15000);
    if(at==="intent")f.after=k=>{if(k==="align-write-intent")action(f);};
    assert(next(f,15000),at);assert.deepEqual([f.writes.length,f.moves,f.queries],[0,0,0]);
    assert.deepEqual([f.log["align-end"].reason,f.log["align-end"].written,f.log["align-end"].zero],["NOT_APPLIED",false,false]);assert(f.log["align-write-skipped"]);
    assert.equal(!!f.log["align-write-intent"],at==="intent");spent(f);clean(f);
}
// Activity that already ended is still a prior signal.
f=begin(g=>g.after=k=>{if(k==="align-baseline")g.selected[3]=0;});f.after=null;f.selected[3]=undefined;
next(f,15000);assert(next(f,15000));assert.equal(f.writes.length,0);
// The final recheck has no record of its own.
f=begin();next(f,15000);f.after=k=>{if(k==="align-ready")f.selected[3]=0;};assert(next(f,15000));assert.equal(f.writes.length,0);
// 7. A gap or a joined station at the gate withholds only the zero request.
for(const [k,action,reason] of [["align-zero-intent",g=>g.selected[3]=0,"ASSOCIATION"],["align-gate",g=>g.selected[3]=0,"ASSOCIATION"],
    ["align-zero-intent",g=>g.route=false,"UNCERTAINTY"],["align-gate",g=>g.up[4]=false,"UNCERTAINTY"],["align-immediate",g=>g.filter=true,"UNCERTAINTY"]]){
    f=written();f.after=n=>{if(n===k)action(f);};if(k==="align-immediate")action(f);
    next(f,30000);assert.equal(f.moves,0);assert.equal(f.log["align-zero-skipped"].reason,reason);finish(f);
}
f=written();f.up[4]=false;f.sim+=10;f.tick();f.up[4]=true;next(f,29990);assert.equal(f.moves,1);
// 8. Drift, lost authority or an uncertain effect stops everything for good.
const damage=[g=>g.live=false,g=>g.custody=false,g=>g.context="D",g=>g.profiles[2].ssid="Drift",g=>g.ssids[2]="Drift",
    g=>g.counts[2]=2,g=>g.ssids[1]="Drift",g=>g.ssids[1]=CAM,g=>g.ssids[5]="Drift",g=>g.x=1,
    g=>g.nodes[7].port.getMacAddress=()=>mac(9),()=>{throw Error("journal");}];
for(const action of [...damage,g=>g.ssids[0]="Drift"])for(const k of ["align-write-intent","radio-ready"]){
    f=begin();next(f,15000);f.after=n=>{if(n===k)action(f);};
    assert.throws(()=>next(f,15000),/CONFLICT/);spent(f);assert.deepEqual([f.writes.length,f.moves,f.queries],[0,0,0]);
}
for(const action of [g=>g.live=false,g=>g.custody=false,g=>g.context="D",g=>g.profiles[2].ssid="Drift",g=>g.ssids[2]="Drift",g=>g.counts[2]=2,
    g=>g.ssids[0]=CAM,g=>g.ssids[0]="Drift",g=>g.ssids[1]="Drift",g=>g.ssids[1]=CAM,()=>{throw Error("journal");}]){
    f=begin();next(f,15000);f.after=n=>{if(n==="radio-intent-0")action(f);};
    assert.throws(()=>next(f,15000),/CONFLICT/);spent(f);assert.equal(f.writes.length,0);
}
for(const action of [...damage,g=>g.ssids[0]=AP])for(const k of ["radio-applied-0","align-zero-intent","align-gate"]){
    f=begin();next(f,15000);f.after=n=>{if(n===k)action(f);};
    assert.throws(()=>{next(f,15000);next(f,30000);},/CONFLICT/);spent(f);assert.deepEqual([f.writes.length,f.moves],[1,0]);
}
for(const [action,code] of [[g=>g.ignored=true,/READBACK_0/],[g=>g.onWrite=()=>{throw Error("native");},/IPC_CONFLICT/],[g=>g.onWrite=h=>h.live=false,/CONFLICT/]]){
    f=begin(action);next(f,15000);assert.throws(()=>next(f,15000),code);spent(f);
    assert.equal(f.writes.length,1);assert(!f.log["radio-applied-0"]);
}
for(const action of [g=>g.x=1,g=>g.live=false,()=>{throw Error("uncertain");}]){
    f=written(g=>g.onZero=action);assert.throws(()=>next(f,30000),/CONFLICT/);spent(f);assert.equal(f.moves,1);
}
f=written();next(f,30000);f.x=1;assert.throws(()=>next(f,30000),/ALIGN_DRIFT/);
f=written();delete f.nodes[2].moveByInPhysicalWS;assert.throws(()=>next(f,30000),/ALIGN_API/);
f=begin();f.wall+=180000;assert.throws(f.tick,/ALIGN_TIMEOUT/);spent(f);
// Ownership and names of the DHCP path, position and probe order.
for(const action of [g=>g.path.name="Port 9",g=>g.path.owner=1,g=>g.nodes[8].port.getName=()=>"FastEthernet0/1",g=>g.nodes[8].port.getOwnerDevice=()=>null,
    g=>g.nodes[8].getModel=()=>"1941"])
    assert.throws(()=>fixture(action).tick(),/GATEWAY/);
for(const x of [NaN,-1,100000000,Infinity,"1",undefined]){f=fixture(g=>g.x=x);assert.throws(f.tick,/ALIGN_POSITION/);spent(f);}
f=fixture(g=>{let n=0;g.nodes[3].proc.getAuthenType=()=>n++?1:0;});assert.throws(f.tick,/SECURITY_3/);assert(!base(f));
// A late first cut still keeps 15 seconds before the second one.
f=begin();f.sim+=28000;assert(!f.tick().done);assert(f.log["align-first"]);next(f,15000);assert.equal(f.writes.length,1);
f=written();next(f,30000);f.after=k=>{if(k==="align-leases")f.ssids[0]="Drift";};
next(f,30000);next(f,30000);assert.throws(()=>next(f,60000),/ALIGN_ACCESS_POINT/);assert(!f.log["align-end"]);
for(const v of [true,false,undefined]){f=written(g=>g.moveAnswer=v);next(f,30000);assert.equal(f.log["align-zero-returned"].returned,v===undefined?null:v);}
f=written();f.selected[3]=1;f.ips[4]="169.254.1.1";next(f,30000);
assert.deepEqual([f.log["align-aligned"].controlAp,f.log["align-aligned"].clients.map(c=>c.ipChanged)],[true,[false,false,true,false,false,false]]);
// 9. The router table never fills in for the station address.
f=written();next(f,30000);f.queryError="IOS_INCOMPLETE";finish(f);assert.equal(f.log["align-leases"].code,"UNOBSERVABLE");
f=written();next(f,30000);f.queryError="OTHER";next(f,30000);next(f,30000);assert.throws(()=>next(f,60000),/IPC_CONFLICT/);assert.equal(f.queries,1);
f=written();next(f,30000);f.ips[2]="169.254.10.11";f.table=HEAD+row("10.250.77.11",mac(2));end=finish(f);
assert.deepEqual([f.log["align-leases"].rows[0].lease,end.clients[0].associatedAfterZero],["OTHER",false]);
// 10. Only the reviewed plan is accepted.
for(const edit of [p=>p.experiment.written=[0,1],p=>p.experiment.control_ap=2,p=>p.experiment.zero_delta=[1,0],p=>p.experiment.subject=3,
    p=>p.experiment.access_point=1,p=>p.experiment.pre_ms=[1,2],p=>p.experiment.aligned_ms=1,p=>p.experiment.post_ms=[1],p=>p.links[0].pb="Port 1",p=>p.actions.pop()]){
    const p=JSON.parse(JSON.stringify(plan));edit(p);assert.throws(()=>fixture(g=>{g.env.CM_PLAN=p;}),/PLAN/);
}
console.log("Align checks passed");
