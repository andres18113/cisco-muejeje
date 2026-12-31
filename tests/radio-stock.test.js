// Factory AP and camera remain untouched. Only CAM-01 gets the zero call.
const assert = require("node:assert/strict"), fs = require("node:fs"), vm = require("node:vm");
const read=k=>fs.readFileSync("EXTENSION/deployment/"+k+".js","ascii");
const ref=read("radio-profile-only");
const source=[read("radio-pilot"),ref.slice(ref.indexOf("function cmRadioMac("),ref.indexOf("function cmRadioFactory(")),
    ref.slice(ref.indexOf("function cmProfileOnlyRow(")),read("radio-stock")].join("\n");
assert(!/setCurrentProfile|addProfile/.test(source));
const plan = JSON.parse(fs.readFileSync(0,"utf8"));
assert.equal(plan.profile,"radio-stock");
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
                assert.deepEqual([i,dx,dy,f.writes.length,f.moves],[2,0,0,6,0]);
                assert(f.log["stock-zero-intent"]);f.moves++;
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
        f.profiles[i] = Object.defineProperties({name:"FactoryName",ssid:"FactoryRadio",networkType:7,strength:0,
            macAddress:zero,authenType:0,isDhcpEnabled:true,isDhcpv6Enabled:false,ipAddress:"0.0.0.0",
            subnetMask:"0.0.0.0",defaultGateway:"0.0.0.0",dnsServer:"0.0.0.0"},Object.getOwnPropertyDescriptors(secret));
        const nets=()=>f.networks[i]||[];
        const proc = {getPort:()=>port,getOwnerDevice:()=>device,getAuthenType:()=>0,getEncryptType:()=>0,
            getSsid:()=>ssid,getCurrentApMac:()=>f.selected[i]===undefined?undefined:mac(f.selected[i]),
            getRadioBand:()=>0,getStandardChannel:()=>0,getNetworkType:()=>ap?3:7,
            isSsidBrdCastEnabled:()=>true,isMacFilterEnabled:()=>false,isAccessAllowed:()=>false,getMacAddressCount:()=>0,
            getCurrentNetworkCount:()=>nets().length,getCurrentNetworkAt:j=>nets()[j],
            getProfileCount:()=>1,getCurrentProfile:()=>f.profiles[i],
            setSsid:v=>{assert(f.log["radio-intent-"+i]);f.writes.push([i,v]);ssid=v;}};
        return Object.assign(device,{port,wired,antenna,proc,getPort:n=>n===port.getName()?port:n==="Port 0"&&ap?wired:null,
            getProcess:n=>!router&&n===(ap?"WirelessServer":"WirelessClient")?proc:null});
    });
    const net = {getDevice:n=>nodes[plan.devices.findIndex(d=>d.name===n)]};
    const ipc = {network:()=>net,simulation:()=>({isSimulationMode:()=>false,getCurrentSimTime:()=>f.sim})};
    const r = {role:"deploy",step:"radio",filename:"",fileAttempt:false,context:"C",
        config:{_leases:n=>{assert.equal(n,plan.devices[8].name);assert(f.log["stock-query-intent"]);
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
function applied(opts={}){
    const f=fixture(opts);
    for(let i=0;i<7;i++)assert(!f.tick().done);
    assert.deepEqual(f.writes,[1,3,4,5,6,7].map(i=>[i,"PT-PILOT-"+([1,7].includes(i)?"B":"A")]));
    assert.equal(f.log["stock-baseline"].match,true);
    assert(!f.log["radio-intent-0"]&&!f.log["radio-intent-2"]);
    return f;
}
function next(f,ms){
    f.sim+=ms-1;assert(!f.tick().done);f.sim++;return f.tick().done;
}
function finish(f){
    assert(!next(f,30000));assert(!next(f,30000));assert(next(f,60000));
    assert.equal(f.queries,1);assert.throws(f.tick,/SPENT/);
    assert(!JSON.stringify(f.log).match(/FactoryRadio|FactoryName|PT-PILOT|auth|macFilter|"enc"|0200\.0000|10\.250|secret/));
    assert.equal(f.log["stock-end"].verified,false);
}
for(const mismatch of [g=>g.profiles[2].ssid="Unknown",g=>g.nodes[0].proc.getSsid=()=>"Other",
    g=>g.nodes[2].proc.getCurrentProfile=()=>null]){
    const f=fixture({before:mismatch});assert(f.tick().done);
    assert.notEqual(f.log["stock-baseline"].match,true);
    assert.deepEqual(f.order,["stock-baseline"]);assert.deepEqual([f.moves,f.queries,f.writes.length],[0,0,0]);
}
let f=applied({onZero:g=>{
    g.rx[0]=[2];g.selected[2]=0;g.ips[2]="10.250.77.11";g.table=HEAD+row(g.ips[2],mac(2));
    g.networks[2]=[{ssid:"FactoryRadio",macAddress:mac(0),strength:1,networkType:7}];
}});
next(f,15000);next(f,15000);
assert.equal(f.moves,1);assert.equal(f.log["stock-zero-returned"].returned,false);
assert.equal(f.log["radio-immediate"].rows[2].diagnostics.networks[0].ssid,"A");
assert.equal(f.log["radio-first"].rows[3].diagnostics.factoryProfile,true);
assert.equal(f.log["radio-first"].rows[3].diagnostics.profileSsid,"DIFFERENT");
assert.equal(f.log["radio-immediate"].rows[2].receiversA,1);
finish(f);assert.equal(f.log["stock-leases"].rows[0].lease,"MATCH");
assert.deepEqual(["early","middle","late"].map(k=>f.log["radio-"+k].start-f.log["stock-zero-returned"].appliedAt),[30000,60000,120000]);
for(const action of [g=>g.selected[3]=0,g=>g.nodes[0].proc.isMacFilterEnabled=()=>true,g=>g.networks[7]=[null],g=>g.nodes[8].port.isPortUp=()=>false]){
    f=applied();action(f);next(f,15000);next(f,15000);assert.equal(f.moves,0);
    assert(f.log["stock-zero-skipped"]);finish(f);
}
f=applied();next(f,15000);f.after=k=>{if(k==="stock-zero-intent")f.selected[2]=0;};
next(f,15000);assert.equal(f.moves,0);finish(f);
for(const damage of [g=>g.live=false,g=>g.custody=false,g=>g.profiles[2].ssid="Drift",
    g=>g.nodes[7].port.getMacAddress=()=>mac(9),g=>{throw Error("journal");}]){
    f=applied();next(f,15000);f.after=k=>{if(k==="stock-zero-intent")damage(f);};
    assert.throws(()=>next(f,15000),/CONFLICT/);assert.throws(f.tick,/SPENT/);assert.equal(f.moves,0);
}
for(const action of [g=>g.nodes[2].getGlobalXPhysicalWS=()=>1,g=>g.live=false,g=>{throw Error("uncertain");}]){
    f=applied({onZero:action});next(f,15000);assert.throws(()=>next(f,15000),/CONFLICT/);
    assert.throws(f.tick,/SPENT/);assert.equal(f.moves,1);
}
f=applied();next(f,15000);next(f,15000);f.selected[4]=0;finish(f);
assert(f.log["stock-late"].controls[1].signal);
f=applied();next(f,15000);next(f,15000);f.queryError="IOS_INCOMPLETE";finish(f);
assert.equal(f.log["stock-leases"].code,"UNOBSERVABLE");
f=applied();next(f,15000);next(f,15000);
f.ips[2]="169.254.10.11";f.table=HEAD+row("10.250.77.11",mac(2));finish(f);
assert.equal(f.log["stock-leases"].rows[0].lease,"OTHER");
assert.equal(f.log["radio-late"].rows[2].diagnostics.ipState,"LINK_LOCAL");
f=fixture();f.after=k=>{if(k==="radio-intent-1")f.profiles[2].ssid="Drift";};
f.tick();assert.throws(f.tick,/FACTORY_DRIFT/);assert.equal(f.writes.length,0);
assert.throws(f.tick,/SPENT/);
console.log("Stock checks passed");
