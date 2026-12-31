// The MLS3 zone: a wired gate, one AP write, then one zero request per confirmed station.
const assert = require("node:assert/strict"), fs = require("node:fs"), vm = require("node:vm");
const read=k=>fs.readFileSync("EXTENSION/deployment/"+k+".js","ascii");
const ref=read("radio-profile-only"), own=read("radio-zone");
assert.deepEqual(own.match(/\.(?:set|move|reset|add|delete|remove)\w+\(/g),[".moveByInPhysicalWS("]);
assert(own.includes(".moveByInPhysicalWS(0, 0)"));
const source=["function cmRequire(ok,code){if(!ok)throw new Error(code);}",read("radio-pilot"),
    ref.slice(ref.indexOf("function cmRadioMac("),ref.indexOf("function cmRadioFactory(")),
    ref.slice(ref.indexOf("function cmProfileOnlyRow(")),own].join("\n");
assert(!/setCurrentProfile|addProfile|setPower|setAuthen|setEncrypt|reset\w*\(|enterCommand/.test(source));
const plan = JSON.parse(fs.readFileSync(0,"utf8")), X=plan.experiment;
assert.equal(plan.profile,"radio-zone");
const HEAD = "IP address       Client-ID/              Lease expiration        Type\n" +
    "                 Hardware address\n";
const row = (ip,mac) => ip+"      "+mac+"           --                     Automatic\n";
const mac = i => "0200.0000.000"+i, zero = "0000.0000.0000", CAM = "CamStockLabel", AP = "ApStockLabel";
const names = plan.devices.map(d=>d.name), all4=[1,2,3,4];
const wires = plan.links.flatMap(e=>[[e.a,e.pa],[e.b,e.pb]].map(v=>v.join("|")));
const UPLINK = plan.links.find(e=>e.a===X.router).pa;
const lit = wires.filter(v=>v.startsWith("MLS"));
function fixture(before) {
    const f = {moves:[],band:Array(8).fill(0),wall:10000,sim:0,live:true,custody:true,context:"C",log:{},order:[],writes:[],rx:[],selected:[],
        ips:{},networks:{},table:HEAD,queries:0,profiles:{},ssids:plan.devices.map((d,i)=>i?CAM:AP),counts:Array(8).fill(1),
        broadcast:true,filter:false,x:Array(8).fill(1224.51),up:Array(8).fill(true),auth:Array(8).fill(0),answers:{},
        down:{},silent:{},light:{},address:X.address,mask:X.mask,vlans:{},codes:{},observed:0,tables:[]};
    const uuid = n => "{12345678-1000-4000-a000-"+String(n).padStart(12,"0")+"}";
    const secret = {get key(){throw Error("secret read");},get password(){throw Error("secret read");},get userID(){throw Error("secret read");}};
    const nodes = plan.devices.map((d,i)=>{
        const radio = i<5, ap = i===0;
        const device = {getPower:()=>true,getGlobalXPhysicalWS:()=>f.x[i],getGlobalYPhysicalWS:()=>1232,
            getModel:()=>d.model,getType:()=>ap?7:radio?39:d.type,
            moveByInPhysicalWS(dx,dy){
                assert.deepEqual([i,dx,dy,f.writes.length],[f.moves.length+1,0,0,1]);
                assert(f.log["zone-request-intent-"+i]&&f.log["radio-gate-"+i]);f.moves.push(i);
                if(f.onZero)f.onZero(f,i);
                return i in f.answers?f.answers[i]:false;
            },setPower(){throw Error("power");}};
        const wired = {};
        wires.filter(v=>v.startsWith(d.name+"|")).forEach(v=>{
            wired[v.split("|")[1]]={getName:()=>v.split("|")[1],getOwnerDevice:()=>f.stolen===v?null:device,
                isPortUp:()=>f.silent[v]?undefined:f.down[v]!=="port",isProtocolUp:()=>f.down[v]!=="protocol",
                getLightStatus:()=>{if(f.light[v]==="throw")throw Error("x");return v in f.light?f.light[v]:2;}};
        });
        if(d.name===X.router)wired[UPLINK].getMacAddress=()=>f.gateway===undefined?mac(5):f.gateway;
        if(d.name===X.router)wired[X.port]={getName:()=>X.port,getOwnerDevice:()=>device,getIpAddress:()=>f.address,getSubnetMask:()=>f.mask};
        const port = {getName:()=>ap?"Port 1":"Wireless0",getOwnerDevice:()=>device,
            getType:()=>ap?9:13,isWirelessPort:()=>true,getMacAddress:()=>mac(i),isPowerOn:()=>true,
            isPortUp:()=>f.up[i],isProtocolUp:()=>f.protocol!==i,isDhcpClientOn:()=>f.dhcp!==i,
            getIpAddress:()=>f.ips[i]===undefined?"0.0.0.0":f.ips[i],getObjectUuid:()=>uuid(i+1),getLink:()=>antenna};
        const antenna = {getPort:()=>port,getReceiverCount:()=>f.rx.length,
            getReceiverAt:j=>nodes[f.rx[j]].antenna,getObjectUuid:()=>uuid(i+11)};
        f.profiles[i] = Object.defineProperties({name:"FactoryName",ssid:CAM,networkType:7,strength:0,
            macAddress:zero,authenType:0,isDhcpEnabled:true,isDhcpv6Enabled:false},Object.getOwnPropertyDescriptors(secret));
        const nets=()=>f.networks[i]||[];
        const proc = {getPort:()=>port,getOwnerDevice:()=>device,getAuthenType:()=>f.auth[i],getEncryptType:()=>0,
            getSsid:()=>f.ssids[i],getCurrentApMac:()=>f.selected[i]===undefined?undefined:mac(f.selected[i]),
            getRadioBand:()=>f.band[i],getStandardChannel:()=>0,getNetworkType:()=>ap?3:7,
            isSsidBrdCastEnabled:()=>f.broadcast,isMacFilterEnabled:()=>f.filter,isAccessAllowed:()=>false,getMacAddressCount:()=>0,
            getCurrentNetworkCount:()=>nets().length,getCurrentNetworkAt:j=>nets()[j],
            getProfileCount:()=>f.counts[i],getCurrentProfile:()=>f.profiles[i],
            setSsid:v=>{assert(f.log["zone-write-intent"]&&f.log["radio-ready"]&&f.log["radio-intent-"+i]&&f.log["zone-network"].code==="READY");
                f.writes.push([i,v]);if(!f.ignored)f.ssids[i]=v;if(f.onWrite)f.onWrite(f);}};
        const table = [[1,"default"],[10,"multilayer-branch-data"],[20,"multilayer-branch-voice"],[30,"multilayer-branch-cctv"]];
        const vlans = {getOwnerDevice:()=>f.vlanOwner===d.name?null:device,getVlanCount:()=>(f.vlans[d.name]||table).length,
            getVlanAt:j=>{const v=(f.vlans[d.name]||table)[j];const own={getVlanNumber:()=>v[0],getName:()=>v[1]};
                if(f.macs)own.getMacTable=()=>{f.tables.push([d.name,v[0],f.order[f.order.length-1]]);return f.macs(f,v);};return own;}};
        return Object.assign(device,{port,wired,antenna,proc,getPort:n=>radio&&n===port.getName()?port:wired[n]||null,
            getProcess:n=>radio&&n===(ap?"WirelessServer":"WirelessClient")?proc:!radio&&n==="VlanManager"&&f.vlanProcess!==false?vlans:null});
    });
    const net = {getDevice:n=>nodes[names.indexOf(n)]};
    const ipc = {network:()=>net,simulation:()=>({isSimulationMode:()=>!!f.mode,getCurrentSimTime:()=>f.sim})};
    const good={configure_hostname:"MATCH",configure_access_port:"MATCH",configure_trunk:"TRUNK_MODE_ONLY",configure_subinterface:"IP_MASK_ONLY"};
    const r = {role:"deploy",step:"network",filename:"",fileAttempt:false,context:"C",
        config:{observe:v=>{assert(good[v.kind],v.kind);assert(plan.actions.includes(v));assert(!f.queries);f.observed++;return {code:f.codes[v.kind+"/"+v.name]||good[v.kind]};},
            _leases:n=>{assert.equal(n,"Router0");assert(f.log["zone-query-intent"]);
            f.queries++;if(f.queryError)throw Error(f.queryError);return f.table;}},
        physical:{custody:()=>f.custody,owns:(n,d)=>!!d&&net.getDevice(n)===d&&f.lost!==n}};
    const a = {run:r};
    const env = {Date:{now:()=>f.wall},CM_PLAN:f.plan||plan,cmClosedLease:()=>{if(!f.live)throw Error("lost");},
        cmClosedContext:()=>f.context,cmClosedRecord:(a,k,v)=>{assert(!f.log[k],k);
            f.log[k]=JSON.parse(JSON.stringify(v));f.order.push(k);if(f.after)f.after(k);}};
    vm.runInNewContext(source,env);
    f.gate=()=>env.cmClosedZone(ipc,env.CM_PLAN,a,r,f.wall);
    f.tick=()=>env.cmRadioPilot(ipc,r,a);f.nodes=nodes;f.env=env;f.r=r;
    if(before)before(f);
    return f;
}
const base = f => f.log["zone-baseline"], end = f => f.log["zone-end"];
const plain = v => JSON.parse(JSON.stringify(v));
const join = (g,i) => {
    g.rx=[...g.rx,i];g.selected[i]=0;g.ips[i]="172.18.30.1"+i;g.table+=row(g.ips[i],mac(i));
    g.networks[i]=[{ssid:CAM,macAddress:mac(0),strength:1,networkType:7}];
};
const seen = (g,i) => { g.networks[i]=[{ssid:CAM,macAddress:mac(0),strength:1,networkType:7}]; };
const all = g => { g.onZero=(h,i)=>join(h,i); };
const wipe = (g,i) => { g.rx=g.rx.filter(k=>k!==i);delete g.selected[i];delete g.ips[i];delete g.networks[i]; };
function clean(f){
    assert(!JSON.stringify(f.log).match(/StockLabel|FactoryName|"auth"|macFilter|"enc"|0200\.0000|172\.18\.30|secret/));
    Object.values(f.log).forEach(v=>v.verified!==undefined&&assert.equal(v.verified,false));
}
function spent(f){assert.throws(f.tick,/SPENT/);}
// 1. The wired gate. The path must hold for 60 simulated seconds without a break.
const open = before => { const f=fixture(before);assert.equal(f.gate(),null);return f; };
const net = f => f.log["zone-network"];
let f=open();f.sim=59999;assert.equal(f.gate(),null);assert.deepEqual([f.observed,f.order],[0,[]]);
f.sim=60000;assert.deepEqual(plain(f.gate()),{ready:true});
assert.deepEqual([net(f).code,net(f).settings.code,net(f).stp,net(f).path.ready,net(f).path.addressMatch],
    ["READY","MATCH",{waited:60000,breaks:0,samples:3,basis:"TIME_AND_LIGHT"},true,true]);
assert.deepEqual(net(f).path.rows.map(v=>v.name+"|"+v.port),wires);assert.equal(wires.length,6);
assert.deepEqual(net(f).path.rows.filter(v=>"light" in v).map(v=>v.name+"|"+v.port),lit);assert.equal(lit.length,4);
const kinds={};net(f).settings.rows.forEach(v=>kinds[v.code]=(kinds[v.code]||0)+1);
assert.deepEqual(kinds,{MATCH:10,TRUNK_MODE_ONLY:3,IP_MASK_ONLY:3,ACCEPTED_ONLY:4});
assert.deepEqual(net(f).settings.rows.map(v=>v.id),plan.actions.map(v=>v.id));
assert.deepEqual(f.order,["zone-network"]);assert.throws(f.gate,/ZONE_SPENT/);clean(f);
const breaks=[...wires.flatMap(v=>[g=>g.down[v]="port",g=>g.down[v]="protocol",g=>g.silent[v]=true]),
    ...lit.flatMap(v=>[g=>g.light[v]=1,g=>g.light[v]=0]),g=>g.address="0.0.0.0",g=>g.mask="255.255.0.0",g=>g.address=undefined,
    g=>g.nodes[5].wired[X.port].getIpAddress=()=>{throw Error("x");}];
for(const action of breaks){
    f=open(action);f.sim=200000;assert.equal(f.gate(),null);f.wall+=299999;assert.equal(f.gate(),null);f.wall++;
    assert.deepEqual(plain(f.gate()),{ready:false});assert.deepEqual([net(f).code,net(f).path.ready,net(f).stp.waited],["PATH_NOT_READY",false,0]);
    assert.deepEqual([end(f).code,end(f).reason,end(f).written,end(f).requests],["NOT_APPLIED","PATH_NOT_READY",false,0]);
    assert.deepEqual([f.writes,f.moves,f.queries],[[],[],0]);assert.throws(f.gate,/SPENT/);clean(f);
}
// Any break starts the wait again.
f=open();f.sim=50000;f.light[lit[0]]=1;assert.equal(f.gate(),null);f.light={};f.sim=59000;assert.equal(f.gate(),null);
f.sim=118999;assert.equal(f.gate(),null);f.sim=119000;assert(f.gate().ready);assert.deepEqual([net(f).stp.breaks,net(f).stp.waited],[1,60000]);
f=open(g=>delete g.nodes[5].wired[X.port]);f.wall+=300000;assert.equal(f.gate().ready,false);assert.equal(net(f).path.addressMatch,null);
// An unread or blinking light never counts as green.
for(const v of ["throw","2",3,7,undefined,null]){f=open(g=>g.light[lit[1]]=v);f.sim=60000;assert(f.gate().ready);assert.equal(net(f).stp.basis,"TIME_ONLY");}
for(const [code,action] of [["SETTINGS_DIFFERENT",g=>g.codes["configure_trunk/MLS7"]="DRIFT"],["SETTINGS_DIFFERENT",g=>g.codes["configure_access_port/MLS3"]="DRIFT"],
    ["SETTINGS_DIFFERENT",g=>g.codes["configure_subinterface/Router0"]="DRIFT"],["SETTINGS_DIFFERENT",g=>g.codes["configure_hostname/MLS3"]="DRIFT"],
    ["SETTINGS_DIFFERENT",g=>g.vlans.MLS3=[[1,"default"],[10,"multilayer-branch-data"],[20,"multilayer-branch-voice"]]],
    ["SETTINGS_DIFFERENT",g=>g.vlans.MLS7=[[10,"multilayer-branch-data"],[20,"multilayer-branch-voice"],[30,"other"]]],
    ["SETTINGS_DIFFERENT",g=>g.vlans.MLS7=[[10,"multilayer-branch-data"],[20,"multilayer-branch-voice"],[30,"multilayer-branch-cctv"],[30,"multilayer-branch-cctv"]]],
    ["SETTINGS_UNREAD",g=>g.codes["configure_trunk/MLS3"]="UNOBSERVABLE"],["SETTINGS_UNREAD",g=>g.codes["configure_access_port/MLS3"]="WAIT_BOOT"],
    ["SETTINGS_UNREAD",g=>g.vlanProcess=false],["SETTINGS_UNREAD",g=>g.vlanOwner="MLS3"],["SETTINGS_UNREAD",g=>g.vlans.MLS3=[]]]){
    f=open(action);f.sim=60000;assert.equal(f.gate().ready,false);assert.deepEqual([net(f).code,end(f).reason,net(f).path.ready],[code,code,true]);clean(f);
}
for(const [error,action] of [[/NETWORK_DEVICE/,g=>g.lost="MLS7"],[/NETWORK_PORT/,g=>g.stolen=wires[1]],[/CLOCK/,g=>g.mode=true],[/CLOCK/,g=>g.sim=-1],[/CLOCK/,g=>g.sim=0.5],[/SPENT/,g=>g.wall=0]]){
    f=open();action(f);assert.throws(f.gate,error);assert.deepEqual(f.order,[]);
}
// 2. The radio flow.
function ready(before){ const f=open();f.sim=60000;assert(f.gate().ready);f.r.step="radio";f.observed=0;if(before)before(f);f.tick();f.sim+=10000;return f; }
// Exact deadline: one millisecond early must not advance.
function next(f,ms){
    const n=f.order.length;
    f.sim+=ms-1;assert(!f.tick().done);assert.equal(f.order.length,n);f.sim++;return f.tick().done;
}
function begin(before){
    const f=ready(before);assert(!f.tick().done);assert.equal(base(f).code,"AP_DIFFERENT");
    assert.equal(f.log["zone-match"].equal,true);assert.deepEqual([f.writes.length,f.moves.length,f.queries],[0,0,0]);return f;
}
function written(before){
    const f=begin(before);assert(!next(f,15000));assert.equal(f.writes.length,0);
    assert(!next(f,15000));assert.deepEqual([f.writes,f.moves],[[[0,CAM]],[]]);return f;
}
const first = before => { const f=written(before);assert(!next(f,30000));return f; };
function poll(f,ms=700){f.sim+=ms;assert(!f.tick().done);}
// Two readings confirm the last station and release the next request.
function turn(f){
    const n=f.moves.length;
    poll(f);
    if(!f.log["zone-requests-held"]&&!f.log["zone-response-"+n])poll(f);
    assert(f.moves.length<=n+1);
}
const rest=f=>{for(let i=0;i<4;i++)turn(f);};
function asked(before,n=4){ const f=first(before);assert.deepEqual(f.moves,[1]);for(let i=1;i<n;i++){turn(f);assert.equal(f.moves.length,i+1);}
    if(n===4){turn(f);assert(f.log["radio-after"]);}return f; }
const earlyDelay=f=>f.log["zone-request-returned-4"].appliedAt+30000-f.sim;
const early=f=>next(f,earlyDelay(f));
function finish(f,moves=all4){
    const from=moves.length?f.log["zone-request-returned-"+moves.length].appliedAt:f.sim;
    // After a held response some cuts are already due. Each still takes its own turn.
    for(const t of [30000,60000]){const left=from+t-f.sim;if(left>0)assert(!next(f,left));else poll(f,1);}
    assert(next(f,from+120000-f.sim));
    assert.equal(f.log["radio-late"].start-from,120000);
    assert.deepEqual([f.queries,f.writes,f.moves],[1,[[0,CAM]],moves]);spent(f);clean(f);return end(f);
}
function stopped(f,reason,moves){
    const h=f.log["zone-requests-held"];assert.deepEqual([h.reason,h.issued,h.next],[reason,moves.length,moves.length<4?names[moves.length+1]:null]);
    const e=finish(f,moves);assert.deepEqual([e.code,e.held,e.requests],["HELD",reason,moves.length]);
    assert.deepEqual(e.clients.map(c=>c.requested),all4.map(i=>moves.includes(i)));return e;
}
f=asked(all);let e=finish(f);
assert.deepEqual([e.code,e.services,e.requests,e.held,e.written,e.settings],["ALL_FOUR",4,4,null,true,"MATCH"]);
assert.deepEqual(e.clients[0],{name:names[1],requested:true,returned:false,beforeRequest:false,cuts:Array(3).fill("JOINED"),lease:"MATCH",stable:true,outcome:"SERVICE"});
assert.deepEqual(e.clients.map(c=>c.name),names.slice(1,5));
const last=f.log["zone-request-returned-4"].appliedAt;
assert.deepEqual(["early","middle","late"].map(k=>f.log["radio-"+k].start-last),[30000,60000,120000]);
assert.equal(f.log["radio-aligned"].start-f.log["radio-applied-0"].sim,30000);
assert.deepEqual([f.log["radio-first"].start,f.log["radio-second"].start],[85000,100000]);
assert.equal(f.observed,20);
const pair=k=>["radio-"+k,"zone-"+k];
assert.deepEqual(f.order,["zone-network","zone-baseline","zone-match","radio-baseline","zone-initial",...pair("first"),...pair("second"),"zone-write-intent",...pair("ready"),
    "radio-intent-0","radio-applied-0",...pair("immediate"),...pair("aligned"),
    ...all4.flatMap(i=>["zone-request-intent-"+i,...pair("gate-"+i),"zone-request-returned-"+i,...pair("response-"+i)]),
    ...pair("after"),...pair("early"),...pair("middle"),...pair("late"),"zone-query-intent","zone-leases","zone-end"]);
for(const i of all4)assert.equal(f.log["zone-gate-"+i].clients.filter(c=>c.associated).length,i-1);
assert.equal(f.log["zone-late"].path.rows.length,6);
assert.deepEqual(f.log["zone-gate-3"].clients.map(c=>c.ipChanged),[true,true,false,false]);
// A late first reading moves the second one. They are never less than 15 seconds apart.
f=begin(all);f.sim+=28000;assert(!f.tick().done);assert(f.log["radio-first"]);next(f,15000);assert.equal(f.log["radio-second"].start-f.log["radio-first"].start,15000);
// Link-local neighbours do not hold the rest.
f=written(all);all4.forEach(i=>f.ips[i]="169.254.1.1"+i);next(f,30000);rest(f);assert.equal(finish(f).code,"ALL_FOUR");
// No timer alone releases a request. A late address does, after two equal readings 500 ms apart.
f=first();poll(f,45000);assert.deepEqual(f.moves,[1]);seen(f,1);poll(f);assert.deepEqual(f.moves,[1]);
join(f,1);poll(f);poll(f,499);assert.deepEqual([f.moves,f.log["zone-response-1"]],[[1],undefined]);
poll(f,1);assert.deepEqual(f.moves,[1,2]);
const reply=f.log["zone-response-1"];
assert.deepEqual([reply.ready,reply.reason,reply.unique,reply.prefix,reply.polls,reply.firstSample.rows[1].current],[true,"READY",true,1,5,"MATCH"]);
assert.equal(f.log["radio-response-1"].start-reply.firstReady,500);assert.equal(reply.firstSample.start,reply.firstReady);
// An unstable first address starts the wait again. So does one gap.
f=first(all);poll(f);f.ips[1]="172.18.30.91";poll(f);assert.deepEqual(f.moves,[1]);poll(f);assert.deepEqual(f.moves,[1,2]);
f=first(all);poll(f);f.selected[1]=undefined;poll(f);f.selected[1]=0;poll(f);assert.deepEqual(f.moves,[1]);poll(f);assert.deepEqual(f.moves,[1,2]);
f=first(all);poll(f,89499);poll(f,500);assert.deepEqual(f.moves,[1,2]);
f=first(all);poll(f,89500);poll(f,500);stopped(f,"RESPONSE_TIMEOUT",[1]);
for(const odd of [g=>g.up[1]=false,g=>g.protocol=1,g=>g.nodes[1].proc.getCurrentApMac=()=>{throw Error("x");},g=>g.nodes[1].proc.getCurrentApMac=()=>zero,g=>g.selected[1]=undefined,
    g=>g.ips[1]="169.254.1.9",g=>g.ips[1]=null,g=>g.dhcp=1,g=>g.profiles[1].isDhcpEnabled=false,g=>g.rx=[],g=>g.nodes[1].proc.getCurrentNetworkCount=()=>null]){
    f=first(all);odd(f);turn(f);assert.deepEqual([f.moves,f.log["zone-requests-held"]],[[1],undefined]);poll(f,88599);assert(!f.log["zone-response-1"]);poll(f,1);
    const v=f.log["zone-response-1"];assert.deepEqual([v.ready,v.reason,v.firstSample,v.firstReady,v.unique,v.prefix],[false,"RESPONSE_TIMEOUT",null,null,null,0]);
    assert(!f.log["radio-response-1"]);stopped(f,"RESPONSE_TIMEOUT",[1]);
}
f=first(all);f.wall+=119999;turn(f);assert.deepEqual(f.moves,[1,2]);
f=first();f.wall+=120000;poll(f);stopped(f,"RESPONSE_TIMEOUT",[1]);
// The limit is checked before the next reading. A lost candidate leaves no first time behind.
f=first(all);f.ips[1]="169.254.1.9";poll(f);f.wall+=120000;f.up[4]=false;poll(f);assert.deepEqual([f.log["zone-response-1"].reason,f.log["zone-response-1"].polls],["RESPONSE_TIMEOUT",1]);
f=first(all);poll(f);f.selected[1]=undefined;poll(f);poll(f,90000);assert.deepEqual([f.log["zone-response-1"].firstReady,f.log["zone-response-1"].reason],[null,"RESPONSE_TIMEOUT"]);
// Each station has its own window. A limit reached while recording holds the next request.
f=first(all);for(const n of [2,3,4]){f.wall+=119999;turn(f);assert.equal(f.moves.length,n);}
for(const late of [g=>g.wall+=120000,g=>g.sim+=90000]){f=first(all);f.after=k=>{if(k==="zone-response-1")late(f);};turn(f);assert(f.log["zone-response-1"].ready);stopped(f,"RESPONSE_TIMEOUT",[1]);}
// A reading that itself crosses the limit is not an answer.
f=first(all);poll(f);f.nodes[5].wired[X.port].getIpAddress=()=>{f.wall+=120000;return X.address;};poll(f);assert.equal(f.log["zone-response-1"].reason,"RESPONSE_TIMEOUT");
// One repeated address stops the zone, also at the last station.
for(const i of [2,3,4]){f=first(all);while(f.moves.length<i)turn(f);f.ips[i]=f.ips[1];poll(f);assert.equal(f.log["zone-response-"+i].unique,null);stopped(f,"DUPLICATE_IP",all4.slice(0,i));}
// Confirmed stations must hold their address before every new effect.
const swapIp=g=>g.ips[1]="172.18.30.90";
for(const k of ["zone-response-1","zone-request-intent-2","zone-gate-2"])for(const act of [swapIp,g=>g.selected[1]=undefined,g=>g.up[1]=false,g=>g.ips[1]="169.254.1.9",g=>g.ips[1]="0.0.0.0"]){
    f=first(all);f.after=n=>{if(n===k)act(f);};turn(f);stopped(f,"RESPONSE_CHANGED",[1]);
}
f=asked(all,3);swapIp(f);poll(f);assert.equal(f.log["zone-response-3"].reason,"RESPONSE_CHANGED");stopped(f,"RESPONSE_CHANGED",[1,2,3]);
// A change between the reading and the address check is caught too.
for(const [ip,reason] of [["10.9.9.9","OUTSIDE_A"],["172.18.30.90","RESPONSE_CHANGED"]]){
    f=first(all);f.after=k=>{if(k==="zone-response-1")f.nodes[5].wired[X.port].getIpAddress=()=>{f.ips[1]=ip;return X.address;};};turn(f);stopped(f,reason,[1]);
}
for(const act of [g=>g.dhcp=3,g=>g.profiles[3].isDhcpEnabled=false]){
    f=first(all);f.after=k=>{if(k==="zone-response-1")act(f);};turn(f);assert(!f.log["zone-request-intent-2"]);stopped(f,"UNCERTAINTY",[1]);
}
for(const act of [g=>g.live=false,g=>g.custody=false,g=>g.context="D"])for(const k of ["radio-response-1","zone-response-1"]){f=first(all);f.after=n=>{if(n===k)act(f);};assert.throws(()=>turn(f),/CONFLICT/);spent(f);assert.deepEqual(f.moves,[1]);}
// A change seen only after the last request, or cuts that slipped together, never give full credit.
f=asked(g=>{all(g);g.after=k=>{if(k==="zone-response-4")g.ips[3]="172.18.30.95";};});f.ips[3]="172.18.30.13";assert.equal(finish(f).code,"INCONCLUSIVE");
for(const [a,b,code] of [[59999,60000,"ALL_FOUR"],[60000,60000,"INCONCLUSIVE"],[30000,119999,"ALL_FOUR"],[30000,120000,"INCONCLUSIVE"]]){
    f=asked(all);const at=f.log["zone-request-returned-4"].appliedAt;for(const t of [a,b])poll(f,at+t-f.sim);f.sim=at+120000;assert(f.tick().done);assert.equal(end(f).code,code);
}
f=asked(g=>g.onZero=(h,i)=>{join(h,i);h.band[i]=1;});assert.equal(finish(f).code,"ALL_FOUR");
f=asked(all);wipe(f,3);seen(f,3);e=finish(f);
assert.deepEqual([e.code,e.services,e.clients[2].outcome],["INCONCLUSIVE",3,"DETECTED"]);
f=asked(all);wipe(f,4);early(f);join(f,4);next(f,30000);next(f,60000);e=end(f);
assert.deepEqual([e.code,e.clients[3].cuts,e.clients[3].stable],["INCONCLUSIVE",["NONE","JOINED","JOINED"],false]);
f=asked(all);early(f);next(f,30000);wipe(f,2);next(f,60000);e=end(f);
assert.deepEqual([e.code,e.clients[1].cuts,e.clients[1].outcome,e.clients[1].lease],["INCONCLUSIVE",["JOINED","JOINED","NONE"],"NONE","OTHER"]);
for(const [damage,cut] of [[g=>g.rx=g.rx.filter(k=>k!==4),"PARTIAL"],[g=>g.ips[4]="169.254.1.1","PARTIAL"],[g=>g.selected[4]=undefined,"PARTIAL"],
    [g=>g.up[4]=false,"UNKNOWN"],[g=>g.nodes[4].proc.getCurrentNetworkCount=()=>null,"UNKNOWN"],[g=>g.profiles[4].strength=null,"UNKNOWN"],
    [g=>g.protocol=4,"UNKNOWN"],[g=>g.ips[4]=null,"UNKNOWN"],[g=>g.nodes[4].proc.getCurrentApMac=()=>{throw Error("x");},"UNKNOWN"]]){
    f=asked(all);damage(f);e=finish(f);assert.deepEqual([e.clients[3].outcome,e.code],[cut,"INCONCLUSIVE"]);
}
f=asked(all);f.nodes[0].antenna.getReceiverCount=()=>null;e=finish(f);assert.deepEqual([e.code,e.services],["INCONCLUSIVE",0]);
// Full credit needs an exclusive complete table, the own address and an unbroken path.
f=asked(all);f.table=HEAD+f.table.split("\n").slice(3).join("\n");e=finish(f);assert.deepEqual([e.code,e.clients[0].outcome,e.clients[0].lease],["SOME","PARTIAL","NONE"]);
for(const edit of [t=>t+row("172.18.30.22",mac(9)),t=>t.replace("Automatic","Manual"),t=>t.slice(HEAD.length),t=>""]){f=asked(all);f.table=edit(f.table);e=finish(f);assert.deepEqual([e.code,e.services],["INCONCLUSIVE",0]);}
f=asked(all);f.table=f.table.replace("172.18.30.11","172.18.30.99");assert.equal(finish(f).clients[0].lease,"OTHER");
for(const ip of ["172.18.30.4","172.18.10.5","172.18.30.1"]){f=asked(all);f.ips[1]=ip;f.table=f.table.replace("172.18.30.11",ip);e=finish(f);assert.deepEqual([e.code,e.clients[0].outcome],["CONTROL_CHANGED","FOREIGN"]);}
f=asked(all);f.nodes[2].proc.getCurrentApMac=()=>"0200.0000.00ff";e=finish(f);assert.deepEqual([e.code,e.clients[1].outcome],["CONTROL_CHANGED","FOREIGN"]);
f=asked(g=>g.onZero=(h,i)=>{join(h,i);const ip={1:"172.18.30.5",2:"172.18.30.254"}[i];if(ip){h.table=h.table.replace(h.ips[i],ip);h.ips[i]=ip;}});assert.equal(finish(f).code,"ALL_FOUR");
f=asked(all);f.queryError="IOS_INCOMPLETE";e=finish(f);assert.deepEqual([e.code,e.services,e.clients[0].outcome,e.clients[0].lease],["INCONCLUSIVE",0,"UNKNOWN","UNKNOWN"]);
f=asked(all);f.queryError="OTHER";early(f);next(f,30000);assert.throws(()=>next(f,60000),/IPC_CONFLICT/);assert.equal(f.queries,1);spent(f);
// A transient fault outside the three scheduled cuts must also be retained.
for(const fault of [g=>g.down[wires[0]]="protocol",g=>g.protocol=0]){
    f=written(g=>{all(g);g.onWrite=fault;});
    f.down={};f.protocol=null;
    next(f,30000);rest(f);
    assert.equal(finish(f).code,"INCONCLUSIVE");
    f=asked(g=>{all(g);g.after=k=>{if(k==="zone-response-4")fault(g);};});
    f.down={};f.protocol=null;
    assert.equal(finish(f).code,"INCONCLUSIVE");
    f=asked(g=>g.onZero=(h,i)=>{join(h,i);if(i===4)fault(h);});
    f.down={};f.protocol=null;
    stopped(f,"UNCERTAINTY",all4);
}
f=asked(all);f.after=k=>{if(k==="zone-leases")f.down[wires[0]]="port";};assert.equal(finish(f).code,"INCONCLUSIVE");
for(const action of [g=>g.down[wires[2]]="protocol",g=>g.light[lit[3]]=1,g=>g.address="0.0.0.0",g=>g.protocol=0])for(const at of [0,1,2]){
    f=asked(all);[earlyDelay(f),30000,60000].forEach((t,i)=>{f.down={};f.light={};f.address=X.address;f.protocol=null;if(i===at)action(f);next(f,t);});
    assert.equal(end(f).code,"INCONCLUSIVE");
}
f=asked(all);f.codes["configure_trunk/MLS3"]="DRIFT";e=finish(f);assert.deepEqual([e.code,e.settings],["INCONCLUSIVE","DIFFERENT"]);
f=asked(g=>{all(g);g.answers={1:true,2:undefined,3:"x"};});assert.deepEqual(finish(f).clients.map(c=>c.returned),[true,null,null,false]);
// 3. What holds the pending requests.
const other=[["OUTSIDE_A",g=>g.ips[1]="10.9.9.9"],["OUTSIDE_A",g=>g.nodes[1].proc.getCurrentApMac=()=>"0200.0000.00ff"],["CONTROL_CHANGED",g=>g.band[0]=1],["CONTROL_CHANGED",g=>g.band[4]=1],
    ["CONTROL_CHANGED",g=>g.nodes[0].proc.getStandardChannel=()=>3],["CONTROL_CHANGED",g=>g.nodes[0].proc.getNetworkType=()=>5]];
const wait=[["ASSOCIATION",g=>g.selected[4]=0],["ASSOCIATION",g=>g.rx=[...g.rx,3]],["ASSOCIATION",g=>g.ips[4]="172.18.30.90"],["UNCERTAINTY",g=>g.filter=true],["UNCERTAINTY",g=>g.dhcp=4],["UNCERTAINTY",g=>g.profiles[4].isDhcpEnabled=false],
    ["UNCERTAINTY",g=>g.up[4]=false],["UNCERTAINTY",g=>g.up[0]=false],["UNCERTAINTY",g=>g.protocol=0],["UNCERTAINTY",g=>g.nodes[3].proc.getCurrentNetworkCount=()=>null],
    ["UNCERTAINTY",g=>g.nodes[4].port.getIpAddress=()=>{throw Error("x");}],["UNCERTAINTY",g=>g.nodes[0].antenna.getReceiverCount=()=>null],["UNCERTAINTY",g=>g.profiles[4].strength=null],
    ["UNCERTAINTY",g=>g.nodes[4].proc.getCurrentApMac=()=>{throw Error("x");}],...wires.map(v=>["UNCERTAINTY",g=>g.down[v]="protocol"]),["UNCERTAINTY",g=>g.light[lit[2]]=1],["UNCERTAINTY",g=>g.address="1.1.1.1"]];
for(const [reason,action] of [...other,...wait])for(const k of ["zone-request-returned-2","zone-request-intent-3","zone-gate-3"]){
    f=first(all);f.after=n=>{if(n===k)action(f);};turn(f);turn(f);assert(!f.log["zone-request-returned-3"]);
    assert.equal(!!f.log["zone-request-intent-3"],k!=="zone-request-returned-2");stopped(f,reason,[1,2]);
}
f=asked(all,2);f.up[4]=false;turn(f);f.up[4]=true;stopped(f,"UNCERTAINTY",[1,2]);
f=asked(all);f.band[0]=2;assert.equal(finish(f).code,"CONTROL_CHANGED");
f=written(g=>g.onWrite=h=>join(h,4));next(f,30000);assert(!f.log["zone-request-intent-1"]);
assert.equal(f.log["zone-requests-held"].anchor,f.log["radio-aligned"].start);e=stopped(f,"ASSOCIATION",[]);
assert.deepEqual([e.clients[3].beforeRequest,e.clients[3].outcome,e.clients[3].requested,e.services],[true,"SERVICE",false,1]);
f=written(g=>g.onWrite=h=>h.selected[3]=0);f.selected[3]=undefined;next(f,30000);stopped(f,"ASSOCIATION",[]);
for(const [reason,action] of [...wait,["CONTROL_CHANGED",g=>g.band[0]=1]])for(const k of ["","zone-request-intent-1","zone-gate-1"]){
    f=written(all);if(k)f.after=n=>{if(n===k)action(f);};else action(f);next(f,30000);stopped(f,reason,[]);
}
f=written(all);seen(f,1);seen(f,4);next(f,30000);rest(f);assert.equal(finish(f).code,"ALL_FOUR");
// 4. Nothing is written without four equal stations, a quiet start, the path and the settings.
const none=f=>assert.deepEqual([end(f).written,end(f).requests,end(f).code,f.writes.length,f.moves.length,f.queries],[false,0,"NOT_APPLIED",0,0,0]);
for(const [reason,action] of [["STATION_DIFFERENT",g=>g.ssids[3]=AP],["STATION_DIFFERENT",g=>g.profiles[4].ssid="Third"],["STATION_DIFFERENT",g=>g.ssids[2]=g.profiles[2].ssid="Third"],
    ["STATION_DIFFERENT",g=>g.auth[4]=6],["STATION_DIFFERENT",g=>g.counts[3]=2],["STATION_UNREAD",g=>g.profiles[3].ssid=null],["STATION_UNREAD",g=>g.nodes[4].proc.getProfileCount=()=>{throw Error("x");}],
    ["STATION_DIFFERENT",g=>{g.profiles[2].ssid=null;g.auth[4]=6;}],["MODE_MISMATCH",g=>g.auth[0]=6],["ALIGNED",g=>g.ssids[0]=CAM],["PROFILE_COUNT",g=>g.counts[1]=2],["PROFILE_UNUSABLE",g=>g.ssids[1]=g.profiles[1].ssid=" x"],
    ["CLIENT_PROFILE_DIFFERENT",g=>g.ssids[1]="Third"],["CLIENT_UNREADABLE",g=>g.profiles[1].ssid=null],["NO_SETTER",g=>delete g.nodes[0].proc.setSsid],["PROBE",g=>g.auth[0]=1],["PROBE",g=>g.nodes[0].antenna.getReceiverCount=()=>null]]){
    f=ready(action);if(reason==="NO_SETTER"){assert(f.tick().done);assert.match(end(f).reason,/PROBE|NO_SETTER/);}else{assert(f.tick().done,reason);assert.equal(end(f).reason,reason);}none(f);spent(f);clean(f);
}
for(const action of [g=>g.selected[2]=0,g=>g.down[wires[3]]="port",g=>g.light[lit[0]]=0,g=>g.up[4]=false,g=>g.networks[4]=[null],g=>g.dhcp=2,g=>g.profiles[3].isDhcpEnabled=false,g=>g.band[2]=1,g=>g.broadcast=false,g=>g.profiles[2].strength=2])for(const k of ["","zone-second","zone-write-intent","zone-ready"]){
    f=begin();if(k)f.after=n=>{if(n===k)action(f);};else action(f);next(f,15000);assert(next(f,15000));assert.equal(end(f).reason,"PRIOR_ACTIVITY_OR_UNCERTAINTY");none(f);spent(f);
}
f=begin();f.codes["configure_trunk/MLS3"]="DRIFT";next(f,15000);assert(next(f,15000));assert.equal(end(f).reason,"SETTINGS_DIFFERENT");none(f);
// 5. Drift, lost authority or an uncertain request ends the session without another call.
const damage=[g=>g.live=false,g=>g.custody=false,g=>g.context="D",()=>{throw Error("journal");},g=>g.ssids[0]=AP,g=>g.ssids[1]="Drift",g=>g.ssids[4]="Drift",g=>g.profiles[1].ssid="Drift",
    g=>g.profiles[4].ssid="Drift",g=>g.profiles[3].ssid=null,g=>g.counts[2]=2,g=>g.x[0]=1,g=>g.x[1]=1,g=>g.x[3]+=0.0001,g=>g.auth[4]=6,g=>g.nodes[4].port.getMacAddress=()=>mac(9),g=>g.lost="MLS3",g=>g.stolen=wires[4],
    g=>g.nodes[0].getPower=()=>false,g=>g.nodes[4].getPower=()=>false,g=>g.nodes[4].port.isPowerOn=()=>false,g=>g.nodes[3].port.isWirelessPort=()=>false];
for(const action of damage)for(const [k,n] of [["zone-request-intent-1",0],["zone-gate-1",0],["zone-request-returned-2",2],["zone-request-intent-3",2],["zone-gate-3",2]]){
    f=written(all);f.after=v=>{if(v===k)action(f);};
    assert.throws(()=>{next(f,30000);turn(f);turn(f);},/CONFLICT/,k);spent(f);assert.equal(f.moves.length,n,k);assert.equal(f.queries,0);
}
for(const action of [g=>g.live=false,g=>g.custody=false,(g,i)=>g.x[i]=1,g=>g.x[4]=1,()=>{throw Error("native");}])for(const at of all4){
    f=written(g=>g.onZero=(h,i)=>{join(h,i);if(i===at)action(h,i);});
    assert.throws(()=>{next(f,30000);rest(f);},/CONFLICT/);spent(f);assert.equal(f.moves.length,at);
}
f=first(all);delete f.nodes[2].moveByInPhysicalWS;assert.throws(()=>turn(f),/ZONE_API/);spent(f);assert.deepEqual(f.moves,[1]);
f=begin(g=>g.ignored=true);next(f,15000);assert.throws(()=>next(f,15000),/READBACK_0/);spent(f);assert.equal(f.writes.length,1);
// Every stage has its own real-time limit.
f=begin();f.wall+=180000;assert.throws(f.tick,/ZONE_TIMEOUT/);
f=written();f.wall+=180000;assert.throws(f.tick,/ZONE_TIMEOUT/);
f=asked(all);for(const t of [earlyDelay(f),30000]){f.wall+=179999;next(f,t);}f.wall+=179999;assert(next(f,60000));assert.equal(end(f).code,"ALL_FOUR");
f=asked(all);f.wall+=180000;assert.throws(f.tick,/ZONE_TIMEOUT/);
// 6. Only the reviewed plan, after its gate, is accepted.
for(const edit of [p=>p.experiment.requested=[1,2,3],p=>p.experiment.requested=[4,3,2,1],p=>p.experiment.written=[0,1],p=>p.experiment.aligned_ms=1,p=>p.experiment.post_ms=[1],p=>p.experiment.zero_delta=[1,0],
    p=>p.experiment.access_point=1,p=>p.experiment.router="Router3",p=>delete p.experiment,p=>p.links.pop(),p=>p.modules.pop(),p=>p.actions.pop(),p=>p.devices.pop(),p=>p.devices[6].model="3560-24PS",p=>p.devices[4].x++]){
    const p=plain(plan);edit(p);f=open();f.sim=60000;f.gate();f.r.step="radio";f.env.CM_PLAN=p;assert.throws(f.tick,/PLAN|IPC_CONFLICT/);assert.deepEqual([f.writes,f.moves],[[],[]]);
}
f=fixture();f.r.step="radio";assert.throws(f.tick,/ZONE_PLAN/);
// 7. The switch table is optional, passive and labels only. No outcome uses it.
const APP="GigabitEthernet1/0/4", TRK="GigabitEthernet1/0/1", STRAY="0a1b.2c3d.4e5f";
const entry=(i,port,isDynamic=true)=>({macAddress:typeof i==="string"?i:mac(i),port,isDynamic});
const full=g=>[entry(5,TRK),...all4.filter(i=>g.selected[i]!==undefined).map(i=>entry(i,APP))];
const table=make=>g=>{g.macs=h=>({entries:make(h)});};
const learned=(f,k)=>f.log["zone-"+k].learned, cuts=["early","middle","late"];
const labels=v=>v.rows.map(r=>r.port), agrees=v=>v.rows.map(r=>r.agrees);
// The same session with and without the table must match in everything else.
function inert(macs,act=all,at=()=>{}){
    const [f,g]=[macs,null].map(m=>{
        const f=asked(h=>{act(h);if(m)m(h);});at(f);early(f);next(f,30000);next(f,60000);spent(f);clean(f);return f;
    });
    const bare=h=>{const log=plain(h.log);cuts.forEach(k=>{assert("learned" in log["zone-"+k]);delete log["zone-"+k].learned;});
        assert(!JSON.stringify(log).includes('"learned"'));return [log,h.order,h.writes,h.moves,h.queries,h.observed];};
    assert.deepEqual(bare(f),bare(g));assert.match(learned(g,"late").code,/^(UNAVAILABLE|NOT_OWNED)$/);assert.equal(learned(g,"late").rows,null);
    assert(!JSON.stringify(f.log).match(/0a1b|2c3d|GigabitEthernet1\/0\/24/));return f;
}
f=inert(table(full));assert.equal(end(f).code,"ALL_FOUR");
assert.deepEqual(f.tables,["radio-early","radio-middle","radio-late"].map(k=>["MLS3",30,k]));
for(const k of cuts)assert.deepEqual(learned(f,k),{code:"READ",types:{entries:"object",first:["string","string","boolean"]},entries:5,unusable:0,others:0,
    control:{name:"Router0",port:"TRUNK",dynamic:true,agrees:true},rows:all4.map(i=>({name:names[i],port:"AP_PORT",dynamic:true,agrees:true}))});
f=inert(table(g=>[entry(5,"Gig1/0/1"),entry(1,"Gi1/0/4"),...full(g).slice(2),entry(STRAY,"GigabitEthernet1/0/24")]));
assert.deepEqual([labels(learned(f,"late")),agrees(learned(f,"late")),learned(f,"late").others],[Array(4).fill("AP_PORT"),Array(4).fill(true),1]);
// The held flow and a session that never writes read it at the cuts or not at all.
f=written(g=>{table(full)(g);g.onWrite=h=>join(h,4);});next(f,30000);stopped(f,"ASSOCIATION",[]);assert.equal(f.tables.length,3);assert.deepEqual(labels(learned(f,"late")),["NONE","NONE","NONE","AP_PORT"]);
f=begin(table(full));f.selected[2]=0;next(f,15000);assert(next(f,15000));none(f);assert.deepEqual(f.tables,[]);
// Absent. A missing table never reads as a missing station.
const blank=v=>assert.deepEqual([v.entries,v.unusable,v.others,v.control,v.rows],Array(5).fill(null));
for(const m of [g=>g.macs=()=>null,g=>g.macs=()=>undefined,g=>g.macs=()=>{throw Error("x");}]){f=inert(m);for(const k of cuts){assert.equal(learned(f,k).code,"UNAVAILABLE");assert.equal(learned(f,k).types,null);blank(learned(f,k));}}
const cctv=[30,"multilayer-branch-cctv"];
for(const act of [g=>g.vlans.MLS3=[[1,"default"]],g=>g.vlans.MLS3=[cctv,cctv],g=>g.vlans.MLS3=[],g=>g.vlans.MLS3={length:4095},g=>g.vlans.MLS3={length:1.5,0:cctv,1:cctv},g=>g.vlans.MLS3={length:"1",0:cctv},g=>g.vlanProcess=false]){
    f=inert(table(full),all,act);assert.equal(learned(f,"late").code,"UNAVAILABLE");blank(learned(f,"late"));assert.deepEqual(f.tables,[]);
}
// Opaque. Only types are kept.
for(const [list,type] of [[undefined,"undefined"],[null,"null"],["abc","string"],[7,"number"],[()=>1,"function"],[{},"object"],[{length:"1"},"object"],[{length:-1},"object"],[{length:0.5},"object"],[{length:NaN},"object"],[{length:257},"object"]]){
    f=inert(table(()=>list));assert.deepEqual([learned(f,"late").code,learned(f,"late").types],["OPAQUE",{entries:type}]);blank(learned(f,"late"));
}
f=inert(g=>g.macs=()=>({get entries(){throw Error("x");}}));assert.deepEqual([learned(f,"late").code,learned(f,"late").types],["OPAQUE",null]);
f=inert(table(()=>({length:256})));assert.deepEqual([learned(f,"late").code,learned(f,"late").unusable,labels(learned(f,"late"))],["PARTIAL",256,Array(4).fill("UNKNOWN")]);
for(const odd of [null,undefined,"x",{},entry("bad",APP),entry(1,""),entry(1,4),{port:APP,isDynamic:true},{macAddress:{},port:APP},{get macAddress(){throw Error("x");}}]){
    f=inert(table(g=>[odd,...full(g).filter(e=>e.macAddress!==mac(1))]));const v=learned(f,"late");
    assert.deepEqual([v.code,v.unusable,v.control.agrees,labels(v),agrees(v)],["PARTIAL",1,null,["UNKNOWN","AP_PORT","AP_PORT","AP_PORT"],Array(4).fill(null)]);
}
f=inert(table(g=>full(g).map(e=>({macAddress:e.macAddress,port:e.port}))));assert.deepEqual([learned(f,"late").code,learned(f,"late").types.first,learned(f,"late").control.agrees,agrees(learned(f,"late"))],["READ",["string","string","undefined"],null,Array(4).fill(null)]);
// A silent or misplaced router leaves every station row without a judgement.
f=inert(table(()=>[]));assert.deepEqual([learned(f,"late").code,learned(f,"late").types,learned(f,"late").control.port,labels(learned(f,"late")),agrees(learned(f,"late"))],["READ",{entries:"object"},"NONE",Array(4).fill("NONE"),Array(4).fill(null)]);
for(const [m,port,ok] of [[g=>full(g).slice(1),"NONE",null],[g=>[entry(5,APP),...full(g).slice(1)],"AP_PORT",false],[g=>[entry(5,TRK,false),...full(g).slice(1)],"TRUNK",false],[g=>[entry(5,APP),...full(g)],"MULTIPLE",false],[g=>[entry(5,"Po1"),...full(g).slice(1)],"UNRECOGNIZED",null]]){
    f=inert(table(m));const v=learned(f,"late");assert.deepEqual([v.control.port,v.control.agrees,labels(v),agrees(v)],[port,ok,Array(4).fill("AP_PORT"),Array(4).fill(null)]);
}
for(const act of [g=>g.gateway="",g=>g.gateway=null,g=>{const p=g.nodes[5].wired[UPLINK];p.getMacAddress=()=>{throw Error("x");};}]){f=inert(table(full),all,act);assert.deepEqual([learned(f,"late").control.port,learned(f,"late").control.agrees,learned(f,"late").others],["UNKNOWN",null,1]);}
// Contradictions stay visible and still change no outcome.
const swap=(...e)=>g=>[...full(g).filter(v=>v.macAddress!==mac(1)),...e];
for(const [m,port,dynamic,ok] of [[swap(entry(1,TRK)),"TRUNK",true,false],[swap(entry(1,"GigabitEthernet1/0/24")),"OTHER_PORT",true,false],[swap(entry(1,APP),entry(1,TRK)),"MULTIPLE",true,false],
    [swap(entry(1,APP),entry(1,TRK,false)),"MULTIPLE",null,false],[swap(entry(1,APP),entry(1,"Gig1/0/4")),"AP_PORT",true,true],[swap(entry(1,APP),entry(1,APP,false)),"AP_PORT",null,null],
    [swap(entry(1,APP,false)),"AP_PORT",false,false],[swap(entry(1,APP,1)),"AP_PORT",null,null],[swap(entry(1,TRK,1)),"TRUNK",null,null],[swap(),"NONE",null,null],[swap(entry(1,"CPU")),"UNRECOGNIZED",true,null]]){
    f=inert(table(m));const v=learned(f,"late");assert.deepEqual([end(f).code,v.code,v.rows[0],agrees(v).slice(1)],["ALL_FOUR","READ",{name:names[1],port,dynamic,agrees:ok},[true,true,true]]);
}
// The client side can contradict it too. An unread client leaves no judgement.
f=inert(table(g=>[entry(5,TRK),...all4.map(i=>entry(i,APP))]),all,g=>all4.forEach(i=>wipe(g,i)));assert.deepEqual([end(f).code,agrees(learned(f,"late"))],["INCONCLUSIVE",Array(4).fill(false)]);
f=inert(table(g=>[entry(5,TRK),...all4.map(i=>entry(i,APP))]),all,g=>{g.nodes[1].proc.getCurrentApMac=()=>{throw Error("x");};});assert.deepEqual(agrees(learned(f,"late")),[null,true,true,true]);
f=asked(g=>{all(g);table(full)(g);});early(f);wipe(f,2);next(f,30000);join(f,2);next(f,60000);assert.deepEqual(cuts.map(k=>labels(learned(f,k))[1]),["AP_PORT","NONE","AP_PORT"]);
// Scope and ownership. Nothing learned from an unowned switch is kept.
f=inert(table(full),all,g=>g.vlanOwner="MLS3");assert.equal(learned(f,"late").code,"NOT_OWNED");blank(learned(f,"late"));assert.deepEqual(f.tables,[]);
for(const target of ["MLS3","Router0"]){
    f=asked(g=>{all(g);g.macs=h=>{h.lost=target;return {entries:full(h)};};});early(f);
    if(target==="MLS3"){assert.equal(learned(f,"early").code,"NOT_OWNED");blank(learned(f,"early"));}else assert.deepEqual([learned(f,"early").code,learned(f,"early").control.port],["READ","UNKNOWN"]);
    assert.throws(()=>next(f,30000),/NETWORK_DEVICE/);spent(f);
}
for(const act of [h=>h.stolen="Router0|"+UPLINK,h=>h.nodes[5].wired[UPLINK].getName=()=>"FastEthernet0/1"]){
    f=asked(g=>{all(g);g.macs=h=>{act(h);return {entries:full(h)};};});early(f);assert.deepEqual([learned(f,"early").control.port,agrees(learned(f,"early"))],["UNKNOWN",Array(4).fill(null)]);
    assert.throws(()=>next(f,30000),/NETWORK_PORT/);spent(f);
}
f=inert(table(full),all,g=>g.vlans.MLS3=[cctv]);assert.equal(learned(f,"late").code,"READ");
for(const edit of [a=>a.name="MLS7",a=>a.commands[0]="interface "+TRK]){
    f=asked(g=>{all(g);table(full)(g);});const p=plain(plan);edit(p.actions.find(a=>a.kind==="configure_access_port"));f.env.CM_PLAN=p;f.r.config.observe=()=>({code:"MATCH"});
    early(f);assert.equal(learned(f,"early").code,"UNAVAILABLE");assert.deepEqual(f.tables,[]);
}
console.log("Zone checks passed");
