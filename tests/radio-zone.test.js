// The MLS3 zone: a wired gate, one AP write, then one zero request per station.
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
const lit = wires.filter(v=>v.startsWith("MLS"));
function fixture(before) {
    const f = {moves:[],band:Array(8).fill(0),wall:10000,sim:0,live:true,custody:true,context:"C",log:{},order:[],writes:[],rx:[],selected:[],
        ips:{},networks:{},table:HEAD,queries:0,profiles:{},ssids:plan.devices.map((d,i)=>i?CAM:AP),counts:Array(8).fill(1),
        broadcast:true,filter:false,x:Array(8).fill(1224.51),up:Array(8).fill(true),auth:Array(8).fill(0),answers:{},
        down:{},silent:{},light:{},address:X.address,mask:X.mask,vlans:{},codes:{},observed:0};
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
            getVlanAt:j=>{const v=(f.vlans[d.name]||table)[j];return {getVlanNumber:()=>v[0],getName:()=>v[1]};}};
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
function turn(f){ const n=f.moves.length;f.sim+=700;assert(!f.tick().done);assert(f.moves.length<=n+1); }
function asked(before,n=4){ const f=first(before);assert.deepEqual(f.moves,[1]);while(f.moves.length<n)turn(f);return f; }
function finish(f,moves=all4){
    const from=moves.length?f.log["zone-request-returned-"+moves.length].appliedAt:f.sim;
    assert(!next(f,from+30000-f.sim));assert(!next(f,30000));assert(next(f,60000));
    assert.equal(f.log["radio-late"].start-from,120000);
    assert.deepEqual([f.queries,f.writes,f.moves],[1,[[0,CAM]],moves]);spent(f);clean(f);return end(f);
}
function stopped(f,reason,moves){
    const h=f.log["zone-requests-held"];assert.deepEqual([h.reason,h.issued,h.next],[reason,moves.length,names[moves.length+1]]);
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
    ...all4.flatMap(i=>["zone-request-intent-"+i,...pair("gate-"+i),"zone-request-returned-"+i]),
    ...pair("after"),...pair("early"),...pair("middle"),...pair("late"),"zone-query-intent","zone-leases","zone-end"]);
for(const i of all4)assert.equal(f.log["zone-gate-"+i].clients.filter(c=>c.associated).length,i-1);
assert.equal(f.log["zone-late"].path.rows.length,6);
assert.deepEqual(f.log["zone-gate-3"].clients.map(c=>c.ipChanged),[true,true,false,false]);
// A late first reading moves the second one. They are never less than 15 seconds apart.
f=begin(all);f.sim+=28000;assert(!f.tick().done);assert(f.log["radio-first"]);next(f,15000);assert.equal(f.log["radio-second"].start-f.log["radio-first"].start,15000);
// Link-local neighbours, a DHCP flag and moving states of an asked station do not hold the rest.
f=written(all);all4.forEach(i=>f.ips[i]="169.254.1.1"+i);f.dhcp=4;next(f,30000);while(f.moves.length<4)turn(f);assert.equal(finish(f).code,"ALL_FOUR");
for(const odd of [g=>g.up[1]=false,g=>g.protocol=1,g=>g.nodes[1].proc.getCurrentApMac=()=>{throw Error("x");},g=>g.nodes[1].proc.getCurrentApMac=()=>zero,g=>g.selected[1]=undefined,g=>g.ips[1]="169.254.1.9"]){
    f=asked(g=>{g.onZero=(h,i)=>{join(h,i);if(i===1)odd(h);};});e=finish(f);assert.deepEqual([e.requests,e.held,e.services],[4,null,3]);assert.match(e.clients[0].outcome,/^(UNKNOWN|PARTIAL)$/);
}
f=asked();e=finish(f);assert.deepEqual([e.code,e.services,e.clients.map(c=>c.outcome)],["NO_SERVICE",0,Array(4).fill("NONE")]);
f=asked(g=>g.onZero=(h,i)=>{join(h,i);h.band[i]=1;});assert.equal(finish(f).code,"ALL_FOUR");
f=asked(g=>g.onZero=(h,i)=>{if(i!==3)join(h,i);else seen(h,i);});e=finish(f);
assert.deepEqual([e.code,e.services,e.clients[2].outcome,e.clients[2].lease],["SOME",3,"DETECTED","NONE"]);
f=asked(g=>g.onZero=(h,i)=>{if(i!==4)join(h,i);});next(f,30000);join(f,4);next(f,30000);next(f,60000);e=end(f);
assert.deepEqual([e.code,e.services,e.clients[3].cuts,e.clients[3].stable],["SOME",4,["NONE","JOINED","JOINED"],false]);
f=asked(all);next(f,30000);next(f,30000);wipe(f,2);next(f,60000);e=end(f);
assert.deepEqual([e.code,e.clients[1].cuts,e.clients[1].outcome,e.clients[1].lease],["SOME",["JOINED","JOINED","NONE"],"NONE","OTHER"]);
for(const [damage,cut] of [[g=>g.rx=g.rx.filter(k=>k!==4),"PARTIAL"],[g=>g.ips[4]="169.254.1.1","PARTIAL"],[g=>g.selected[4]=undefined,"PARTIAL"],
    [g=>g.up[4]=false,"UNKNOWN"],[g=>g.nodes[4].proc.getCurrentNetworkCount=()=>null,"UNKNOWN"],[g=>g.profiles[4].strength=null,"UNKNOWN"],
    [g=>g.protocol=4,"UNKNOWN"],[g=>g.ips[4]=null,"UNKNOWN"],[g=>g.nodes[4].proc.getCurrentApMac=()=>{throw Error("x");},"UNKNOWN"]]){
    f=asked(all);damage(f);e=finish(f);assert.deepEqual([e.clients[3].outcome,e.code],[cut,cut==="UNKNOWN"?"INCONCLUSIVE":"SOME"]);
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
f=asked(all);f.queryError="OTHER";next(f,30000);next(f,30000);assert.throws(()=>next(f,60000),/IPC_CONFLICT/);assert.equal(f.queries,1);spent(f);
// A transient fault outside the three scheduled cuts must also be retained.
for(const fault of [g=>g.down[wires[0]]="protocol",g=>g.protocol=0]){
    f=written(g=>{all(g);g.onWrite=fault;});
    f.down={};f.protocol=null;
    next(f,30000);while(f.moves.length<4)turn(f);
    assert.equal(finish(f).code,"INCONCLUSIVE");
    f=asked(g=>g.onZero=(h,i)=>{join(h,i);if(i===4)fault(h);});
    f.down={};f.protocol=null;
    assert.equal(finish(f).code,"INCONCLUSIVE");
}
f=asked(all);f.after=k=>{if(k==="zone-leases")f.down[wires[0]]="port";};assert.equal(finish(f).code,"INCONCLUSIVE");
for(const action of [g=>g.down[wires[2]]="protocol",g=>g.light[lit[3]]=1,g=>g.address="0.0.0.0",g=>g.protocol=0])for(const at of [0,1,2]){
    f=asked(all);[30000,30000,60000].forEach((t,i)=>{f.down={};f.light={};f.address=X.address;f.protocol=null;if(i===at)action(f);next(f,t);});
    assert.equal(end(f).code,"INCONCLUSIVE");
}
f=asked(all);f.codes["configure_trunk/MLS3"]="DRIFT";e=finish(f);assert.deepEqual([e.code,e.settings],["INCONCLUSIVE","DIFFERENT"]);
f=asked(g=>{all(g);g.answers={1:true,2:undefined,3:"x"};});assert.deepEqual(finish(f).clients.map(c=>c.returned),[true,null,null,false]);
// 3. What holds the pending requests.
const other=[["OUTSIDE_A",g=>g.ips[1]="10.9.9.9"],["OUTSIDE_A",g=>g.nodes[1].proc.getCurrentApMac=()=>"0200.0000.00ff"],["CONTROL_CHANGED",g=>g.band[0]=1],["CONTROL_CHANGED",g=>g.band[4]=1],
    ["CONTROL_CHANGED",g=>g.nodes[0].proc.getStandardChannel=()=>3],["CONTROL_CHANGED",g=>g.nodes[0].proc.getNetworkType=()=>5]];
const wait=[["ASSOCIATION",g=>g.selected[4]=0],["ASSOCIATION",g=>g.rx=[...g.rx,3]],["ASSOCIATION",g=>g.ips[4]="172.18.30.90"],["UNCERTAINTY",g=>g.filter=true],
    ["UNCERTAINTY",g=>g.up[4]=false],["UNCERTAINTY",g=>g.up[0]=false],["UNCERTAINTY",g=>g.protocol=0],["UNCERTAINTY",g=>g.nodes[3].proc.getCurrentNetworkCount=()=>null],
    ["UNCERTAINTY",g=>g.nodes[4].port.getIpAddress=()=>{throw Error("x");}],["UNCERTAINTY",g=>g.nodes[0].antenna.getReceiverCount=()=>null],["UNCERTAINTY",g=>g.profiles[4].strength=null],
    ["UNCERTAINTY",g=>g.nodes[4].proc.getCurrentApMac=()=>{throw Error("x");}],...wires.map(v=>["UNCERTAINTY",g=>g.down[v]="protocol"]),["UNCERTAINTY",g=>g.light[lit[2]]=1],["UNCERTAINTY",g=>g.address="1.1.1.1"]];
for(const [reason,action] of [...other,...wait])for(const k of ["zone-request-returned-2","zone-request-intent-3","zone-gate-3"]){
    f=first(all);f.after=n=>{if(n===k)action(f);};turn(f);turn(f);assert(!f.log["zone-request-returned-3"]);
    assert.equal(!!f.log["zone-request-intent-3"],true);stopped(f,reason,[1,2]);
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
f=written(all);seen(f,1);seen(f,4);next(f,30000);while(f.moves.length<4)turn(f);assert.equal(finish(f).code,"ALL_FOUR");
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
    assert.throws(()=>{next(f,30000);while(f.moves.length<4)turn(f);turn(f);},/CONFLICT/);spent(f);assert.equal(f.moves.length,at);
}
f=first(all);delete f.nodes[2].moveByInPhysicalWS;assert.throws(()=>turn(f),/ZONE_API/);spent(f);assert.deepEqual(f.moves,[1]);
f=begin(g=>g.ignored=true);next(f,15000);assert.throws(()=>next(f,15000),/READBACK_0/);spent(f);assert.equal(f.writes.length,1);
// Every stage has its own real-time limit.
f=begin();f.wall+=180000;assert.throws(f.tick,/ZONE_TIMEOUT/);
f=written();f.wall+=180000;assert.throws(f.tick,/ZONE_TIMEOUT/);f=first(all);f.wall+=179999;turn(f);assert.equal(f.moves.length,2);f.wall+=180000;assert.throws(f.tick,/ZONE_TIMEOUT/);
f=asked(all);for(const t of [30000,30000]){f.wall+=179999;next(f,t);}f.wall+=179999;assert(next(f,60000));assert.equal(end(f).code,"ALL_FOUR");
f=asked(all);f.wall+=180000;assert.throws(f.tick,/ZONE_TIMEOUT/);
// 6. Only the reviewed plan, after its gate, is accepted.
for(const edit of [p=>p.experiment.requested=[1,2,3],p=>p.experiment.requested=[4,3,2,1],p=>p.experiment.written=[0,1],p=>p.experiment.aligned_ms=1,p=>p.experiment.post_ms=[1],p=>p.experiment.zero_delta=[1,0],
    p=>p.experiment.access_point=1,p=>p.experiment.router="Router3",p=>delete p.experiment,p=>p.links.pop(),p=>p.modules.pop(),p=>p.actions.pop(),p=>p.devices.pop(),p=>p.devices[6].model="3560-24PS",p=>p.devices[4].x++]){
    const p=plain(plan);edit(p);f=open();f.sim=60000;f.gate();f.r.step="radio";f.env.CM_PLAN=p;assert.throws(f.tick,/PLAN|IPC_CONFLICT/);assert.deepEqual([f.writes,f.moves],[[],[]]);
}
f=fixture();f.r.step="radio";assert.throws(f.tick,/ZONE_PLAN/);
console.log("Zone checks passed");
