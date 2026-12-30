// AP-01 takes the common factory label. Then six zero requests go out, one per station.
const assert = require("node:assert/strict"), fs = require("node:fs"), vm = require("node:vm");
const read=k=>fs.readFileSync("EXTENSION/deployment/"+k+".js","ascii");
const ref=read("radio-profile-only");
const own=read("radio-six");
assert(!/\.(set|move|reset|add|delete)\w+\(/.test(own));
const source=[read("radio-pilot"),ref.slice(ref.indexOf("function cmRadioMac("),ref.indexOf("function cmRadioFactory(")),
    ref.slice(ref.indexOf("function cmProfileOnlyRow(")),read("radio-align"),read("radio-six")].join("\n");
assert(!/setCurrentProfile|addProfile|setPower|setAuthen|setEncrypt|reset\w*\(/.test(source));
const plan = JSON.parse(fs.readFileSync(0,"utf8"));
assert.equal(plan.profile,"radio-six");
const HEAD = "IP address       Client-ID/              Lease expiration        Type\n" +
    "                 Hardware address\n";
const row = (ip,mac) => ip+"      "+mac+"           --                     Automatic\n";
const mac = i => "0200.0000.000"+i, zero = "0000.0000.0000";
const CAM = "CamStockLabel", AP = "ApStockLabel";
function fixture(before) {
    const f = {moves:[],band:Array(9).fill(0),wall:10000,sim:0,live:true,custody:true,context:"C",log:{},order:[],writes:[],rx:[[],[]],selected:[],
        ips:{},networks:{},table:HEAD,queries:0,profiles:{},ssids:plan.devices.map((d,i)=>i<2?AP:CAM),
        counts:Array(8).fill(1),route:true,path:{},broadcast:true,filter:false,x:Array(9).fill(1224.51),up:Array(9).fill(true),auth:Array(9).fill(0),answers:{}};
    const uuid = n => "{12345678-1000-4000-a000-"+String(n).padStart(12,"0")+"}";
    const secret = {get key(){throw Error("secret read");},get password(){throw Error("secret read");},
        get userID(){throw Error("secret read");}};
    const nodes = plan.devices.map((d,i)=>{
        const router = i===8, ap = i<2;
        const device = {getPower:()=>true,getGlobalXPhysicalWS:()=>f.x[i],getGlobalYPhysicalWS:()=>1232,
            getModel:()=>d.model,getType:()=>router?0:ap?7:39,
            moveByInPhysicalWS(dx,dy){
                assert.deepEqual([i,dx,dy,f.writes.length],[f.moves.length+2,0,0,1]);
                assert(f.log["six-request-intent-"+i]&&f.log["radio-gate-"+i]);f.moves.push(i);
                if(f.onZero)f.onZero(f,i);
                return i in f.answers?f.answers[i]:false;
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
        const proc = {getPort:()=>port,getOwnerDevice:()=>device,getAuthenType:()=>f.auth[i],getEncryptType:()=>0,
            getSsid:()=>f.ssids[i],getCurrentApMac:()=>f.selected[i]===undefined?undefined:mac(f.selected[i]),
            getRadioBand:()=>f.band[i],getStandardChannel:()=>0,getNetworkType:()=>ap?3:7,
            isSsidBrdCastEnabled:()=>f.broadcast,isMacFilterEnabled:()=>f.filter,isAccessAllowed:()=>false,getMacAddressCount:()=>0,
            getCurrentNetworkCount:()=>nets().length,getCurrentNetworkAt:j=>nets()[j],
            getProfileCount:()=>f.counts[i],getCurrentProfile:()=>f.profiles[i],
            setSsid:v=>{assert(f.log["six-write-intent"]&&f.log["radio-ready"]&&f.log["radio-intent-"+i]);
                f.writes.push([i,v]);if(!f.ignored)f.ssids[i]=v;if(f.onWrite)f.onWrite(f);}};
        return Object.assign(device,{port,wired,antenna,proc,getPort:n=>n===port.getName()?port:n==="Port 0"&&ap?wired:null,
            getProcess:n=>!router&&n===(ap?"WirelessServer":"WirelessClient")?proc:null});
    });
    const net = {getDevice:n=>nodes[plan.devices.findIndex(d=>d.name===n)]};
    const ipc = {network:()=>net,simulation:()=>({isSimulationMode:()=>false,getCurrentSimTime:()=>f.sim})};
    const r = {role:"deploy",step:"radio",filename:"",fileAttempt:false,context:"C",
        config:{_leases:n=>{assert.equal(n,plan.devices[8].name);assert(f.log["six-query-intent"]);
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
const base = f => f.log["six-baseline"];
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
const seen = (g,i,a=0) => { g.networks[i]=[{ssid:CAM,macAddress:mac(a),strength:1,networkType:7}]; };
const local = g => { for(let i=2;i<8;i++)if(!g.ips[i])g.ips[i]="169.254.1.1"+i; };
const all = g => { g.onZero=(h,i)=>join(h,i); };
const names = plan.devices.map(d=>d.name), end = f => f.log["six-end"];
const wipe = (g,i) => { g.rx[0]=g.rx[0].filter(k=>k!==i);delete g.selected[i];delete g.ips[i];delete g.networks[i]; };
function begin(before){
    const f=fixture(before);assert(!f.tick().done);assert.equal(base(f).code,"AP_DIFFERENT");
    assert.equal(f.log["six-match"].equal,true);assert.deepEqual([f.writes.length,f.moves.length,f.queries],[0,0,0]);return f;
}
function written(before){
    const f=begin(before);assert(!next(f,15000));assert.equal(f.writes.length,0);
    assert(!next(f,15000));assert.deepEqual([f.writes,f.moves],[[[0,CAM]],[]]);return f;
}
// The first request leaves in the turn of the 30 second cut. One more per turn.
const first = before => { const f=written(before);assert(!next(f,30000));return f; };
function poll(f,ms=700){f.sim+=ms;assert(!f.tick().done);}
function turn(f){
    const n=f.moves.length;
    poll(f);
    if(!end(f)&&!f.log["six-requests-held"]&&!f.log["six-response-"+(n+1)])poll(f);
    assert(f.moves.length<=n+1);
}
function asked(before,n=6){ const f=first(before);assert.deepEqual(f.moves,[2]);for(let i=1;i<n;i++){turn(f);assert.equal(f.moves.length,i+1);}
    if(n===6)turn(f);return f; }
const earlyDelay=f=>f.log["six-request-returned-7"].appliedAt+30000-f.sim;
const early=f=>next(f,earlyDelay(f));
function finish(f,moves=[2,3,4,5,6,7]){
    // The windows count from the last request, even after a held turn.
    const from=moves.length?f.log["six-request-returned-"+(moves.length+1)].appliedAt:f.sim;
    assert(!next(f,from+30000-f.sim));assert(!next(f,30000));assert(next(f,60000));
    assert.equal(f.log["radio-late"].start-from,120000);
    assert.deepEqual([f.queries,f.writes,f.moves],[1,[[0,CAM]],moves]);spent(f);clean(f);return end(f);
}
function stopped(f,reason,moves){
    const h=f.log["six-requests-held"];assert.deepEqual([h.reason,h.issued,h.next],[reason,moves.length,names[moves.length+2]]);
    const e=finish(f,moves);assert.deepEqual([e.code,e.held,e.requests],["HELD",reason,moves.length]);
    assert.deepEqual(e.clients.map(c=>c.requested),[2,3,4,5,6,7].map(i=>moves.includes(i)));return e;
}
// 1. All six join, each after its own request. Earlier joins never hold later ones.
let f=asked(all),e=finish(f);
assert.deepEqual([e.code,e.services,e.requests,e.held,e.written],["ALL_SIX",6,6,null,true]);
assert.deepEqual(e.clients[0],{name:names[2],requested:true,returned:false,beforeRequest:false,cuts:Array(3).fill("JOINED_A"),lease:"MATCH",stable:true,outcome:"SERVICE"});
assert.deepEqual(e.clients.map(c=>c.name),names.slice(2,8));
const last=f.log["six-request-returned-7"].appliedAt;
assert.deepEqual(["early","middle","late"].map(k=>f.log["radio-"+k].start-last),[30000,60000,120000]);
assert.equal(f.log["radio-aligned"].start-f.log["radio-applied-0"].sim,30000);
assert.deepEqual([f.log["radio-first"].start,f.log["radio-second"].start],[25000,40000]);
assert.equal(f.log["radio-aligned"].start,f.log["six-request-returned-2"].appliedAt);
const pair=k=>["radio-"+k,"six-"+k];
assert.deepEqual(f.order,["six-baseline","six-match","radio-baseline","six-initial",...pair("first"),...pair("second"),"six-write-intent",...pair("ready"),
    "radio-intent-0","radio-applied-0",...pair("immediate"),...pair("aligned"),
    ...[2,3,4,5,6,7].flatMap(i=>["six-request-intent-"+i,...pair("gate-"+i),"six-request-returned-"+i,...pair("response-"+i)]),
    ...pair("after"),...pair("early"),...pair("middle"),...pair("late"),"six-query-intent","six-leases","six-end"]);
for(let i=2;i<8;i++)assert.equal(f.log["six-gate-"+i].clients.filter(c=>c.associated).length,i-2);
// 2. Link-local neighbours, DHCP flags and moving states of an asked station do not hold the rest.
f=written(all);local(f);next(f,30000);for(let i=0;i<6;i++)turn(f);assert.equal(finish(f).code,"ALL_SIX");
// No timer alone releases a request. Late IP, unstable response and duplicate.
f=first();poll(f,45000);assert.deepEqual(f.moves,[2]);seen(f,2);poll(f);
assert.deepEqual(f.moves,[2]);join(f,2);poll(f);poll(f,499);assert.deepEqual(f.moves,[2]);
poll(f,1);assert.deepEqual(f.moves,[2,3]);assert.equal(f.log["six-response-2"].ready,true);
assert.equal(f.log["six-response-2"].firstSample.rows[2].current,"A");
assert(f.log["six-response-2"].firstReady+500<=f.log["radio-response-2"].start);
f=first(all);poll(f);f.ips[2]="10.250.77.91";poll(f);assert.deepEqual(f.moves,[2]);
poll(f);assert.deepEqual(f.moves,[2,3]);
for(const odd of [g=>g.up[2]=false,g=>g.protocol=2,g=>g.nodes[2].proc.getCurrentApMac=()=>{throw Error("x");},
    g=>g.nodes[2].proc.getCurrentApMac=()=>zero,g=>g.selected[2]=undefined,g=>g.ips[2]="169.254.1.9",
    g=>g.dhcp=2,g=>g.profiles[2].isDhcpEnabled=false,g=>g.rx[0]=[]]){
    f=first(all);odd(f);turn(f);assert.deepEqual(f.moves,[2]);poll(f,90000);
    assert.equal(f.log["six-requests-held"].reason,"RESPONSE_TIMEOUT");assert.deepEqual(f.moves,[2]);
}
f=first();f.wall+=120000;poll(f);stopped(f,"RESPONSE_TIMEOUT",[2]);
f=asked(all,2);f.ips[3]=f.ips[2];poll(f);stopped(f,"DUPLICATE_IP",[2,3]);
for(const k of ["six-response-2","six-request-intent-3","six-gate-3"]){
    f=first(all);f.after=n=>{if(n===k)f.ips[2]="10.250.77.90";};turn(f);
    stopped(f,"RESPONSE_CHANGED",[2]);
}
for(const action of [g=>g.dhcp=5,g=>g.profiles[5].isDhcpEnabled=false]){
    f=first(all);f.after=n=>{if(n==="six-response-2")action(f);};turn(f);
    assert(!f.log["six-request-intent-3"]);stopped(f,"UNCERTAINTY",[2]);
}
f=asked(g=>{all(g);g.after=k=>{if(k==="six-response-7")g.ips[3]="10.250.77.95";};});
f.ips[3]="10.250.77.13";assert.equal(finish(f).code,"INCONCLUSIVE");
f=asked(all);early(f);poll(f,90000);assert(f.tick().done);assert.equal(end(f).code,"INCONCLUSIVE");
f=first(all);f.after=n=>{if(n==="six-response-2")f.custody=false;};
assert.throws(()=>turn(f),/CONFLICT/);assert.deepEqual(f.moves,[2]);
f=asked(g=>g.onZero=(h,i)=>{join(h,i);h.band[i]=1;});assert.equal(finish(f).code,"ALL_SIX");
// 3. Each client is judged alone at each cut.
f=asked(all);wipe(f,4);seen(f,4);e=finish(f);
assert.deepEqual([e.code,e.services,e.clients[2].outcome],["INCONCLUSIVE",5,"DETECTED"]);
f=asked(all);wipe(f,5);early(f);join(f,5);next(f,30000);next(f,60000);e=end(f);
assert.deepEqual([e.code,e.clients[3].cuts,e.clients[3].stable],["INCONCLUSIVE",["NONE","JOINED_A","JOINED_A"],false]);
f=asked(all);early(f);next(f,30000);wipe(f,3);next(f,60000);e=end(f);
assert.deepEqual([e.code,e.clients[1].cuts,e.clients[1].outcome,e.clients[1].lease],["INCONCLUSIVE",["JOINED_A","JOINED_A","NONE"],"NONE","OTHER"]);
for(const [damage,cut] of [[g=>g.rx[0]=g.rx[0].filter(k=>k!==6),"PARTIAL"],[g=>g.ips[6]="169.254.1.1","PARTIAL"],[g=>g.selected[6]=undefined,"PARTIAL"],
    [g=>g.up[6]=false,"UNKNOWN"],[g=>g.nodes[6].proc.getCurrentNetworkCount=()=>null,"UNKNOWN"],[g=>g.profiles[6].strength=null,"UNKNOWN"],
    [g=>g.protocol=6,"UNKNOWN"],[g=>g.nodes[6].proc.getCurrentApMac=()=>{throw Error("x");},"UNKNOWN"]]){
    f=asked(all);damage(f);e=finish(f);assert.deepEqual([e.clients[4].outcome,e.code],[cut,"INCONCLUSIVE"]);
}
for(const damage of [g=>g.nodes[0].antenna.getReceiverCount=()=>null,g=>g.nodes[1].antenna.getReceiverCount=()=>null]){
    f=asked(all);damage(f);e=finish(f);assert.deepEqual([e.code,e.services],["INCONCLUSIVE",0]);}
f=asked(all);f.table=HEAD+f.table.split("\n").slice(3).join("\n");e=finish(f);assert.deepEqual([e.code,e.clients[0].outcome,e.clients[0].lease],["SOME","PARTIAL","NONE"]);
f=asked(all);f.queryError="IOS_INCOMPLETE";e=finish(f);assert.deepEqual([e.code,e.services,e.clients[0].outcome,e.clients[0].lease],["INCONCLUSIVE",0,"UNKNOWN","UNKNOWN"]);
f=asked(all);f.queryError="OTHER";early(f);next(f,30000);assert.throws(()=>next(f,60000),/IPC_CONFLICT/);assert.equal(f.queries,1);spent(f);
f=asked(all);early(f);next(f,30000);f.route=false;next(f,60000);assert.equal(end(f).code,"INCONCLUSIVE");
f=asked(g=>{all(g);g.answers={2:true,3:undefined,4:"x"};});assert.deepEqual(finish(f).clients.map(c=>c.returned),[true,null,null,false,false,false]);
// Full credit requires a complete, exclusive table and continuous observed routing.
f=asked(all);f.table+=row("10.250.77.22",mac(9));assert.equal(finish(f).code,"INCONCLUSIVE");
f=asked(all);f.after=k=>{if(k==="six-leases")f.route=false;};assert.equal(finish(f).code,"INCONCLUSIVE");
f=asked(all);f.route=false;early(f);f.route=true;next(f,30000);next(f,60000);
assert.equal(end(f).code,"INCONCLUSIVE");
for(const ap of [0,1])for(const ms of [0,1,2]){
    f=asked(all);
    [earlyDelay(f),30000,60000].forEach((t,i)=>{f.protocol=i===ms?ap:null;next(f,t);});
    assert.equal(end(f).code,"INCONCLUSIVE");
}
// 4. AP-02 is the control. Any contact with it stops later requests and full credit.
const other=[["OUTSIDE_A",g=>g.selected[2]=1],["OUTSIDE_A",g=>g.rx[1]=[2]],["OUTSIDE_A",g=>g.rx[1]=[7]],["OUTSIDE_A",g=>g.ips[2]="10.9.9.9"],
    ["OUTSIDE_A",g=>g.nodes[2].proc.getCurrentApMac=()=>"0200.0000.00ff"],["CONTROL_CHANGED",g=>g.band[1]=1],["CONTROL_CHANGED",g=>g.band[0]=1],["CONTROL_CHANGED",g=>g.band[7]=1],
    ["CONTROL_CHANGED",g=>g.nodes[1].proc.getStandardChannel=()=>3],["CONTROL_CHANGED",g=>g.nodes[1].proc.getNetworkType=()=>5]];
const wait=[["UNCERTAINTY",g=>g.dhcp=7],["UNCERTAINTY",g=>g.profiles[7].isDhcpEnabled=false],["UNCERTAINTY",g=>g.nodes[7].port.getIpAddress=()=>{throw Error("missing");}],["ASSOCIATION",g=>g.selected[7]=0],["ASSOCIATION",g=>g.rx[0]=[...g.rx[0],6]],["ASSOCIATION",g=>g.ips[7]="10.250.77.90"],["UNCERTAINTY",g=>g.route=false],["UNCERTAINTY",g=>g.filter=true],
    ["UNCERTAINTY",g=>g.up[7]=false],["UNCERTAINTY",g=>g.up[1]=false],["UNCERTAINTY",g=>g.protocol=0],["UNCERTAINTY",g=>g.nodes[6].proc.getCurrentNetworkCount=()=>null],
    ["UNCERTAINTY",g=>g.nodes[0].antenna.getReceiverCount=()=>null],["UNCERTAINTY",g=>g.nodes[1].antenna.getReceiverCount=()=>null],["UNCERTAINTY",g=>g.profiles[7].strength=null],["UNCERTAINTY",g=>g.nodes[7].proc.getCurrentApMac=()=>{throw Error("x");}]];
for(const [reason,action] of [...other,...wait])for(const k of ["six-request-returned-3","six-request-intent-4","six-gate-4"]){
    f=first(all);f.after=n=>{if(n===k)action(f);};turn(f);turn(f);assert(!f.log["six-request-returned-4"]);
    assert.equal(!!f.log["six-request-intent-4"],k!=="six-request-returned-3");stopped(f,reason,[2,3]);
}
// The hold is final even when its cause goes away.
f=asked(all,2);f.up[7]=false;turn(f);f.up[7]=true;stopped(f,"UNCERTAINTY",[2,3]);
f=asked(all);f.after=k=>{if(k==="six-early")f.selected[7]=1;if(k==="six-middle")f.selected[7]=0;};assert.equal(finish(f).code,"CONTROL_CHANGED");
f=asked(all);f.band[1]=2;assert.equal(finish(f).code,"CONTROL_CHANGED");
f=asked(all);early(f);f.rx[1]=[3];next(f,30000);next(f,60000);e=end(f);assert.deepEqual([e.code,e.clients[1].outcome],["CONTROL_CHANGED","FOREIGN"]);
// 5. A station that joins on the match alone withholds every request, as before.
f=written(g=>g.onWrite=h=>join(h,5));next(f,30000);assert(!f.log["six-request-intent-2"]);
assert.equal(f.log["six-requests-held"].anchor,f.log["radio-aligned"].start);e=stopped(f,"ASSOCIATION",[]);
assert.deepEqual([e.clients[3].beforeRequest,e.clients[3].outcome,e.clients[3].requested,e.services],[true,"SERVICE",false,1]);
f=written(g=>g.onWrite=h=>h.selected[4]=0);f.selected[4]=undefined;next(f,30000);stopped(f,"ASSOCIATION",[]);
for(const [reason,action] of [...wait,["CONTROL_CHANGED",g=>g.band[1]=1]])for(const k of ["","six-request-intent-2","six-gate-2"]){
    f=written(all);if(k)f.after=n=>{if(n===k)action(f);};else action(f);next(f,30000);stopped(f,reason,[]);
}
// Detection alone does not withhold anything.
f=written(all);seen(f,2);seen(f,6);next(f,30000);for(let i=0;i<6;i++)turn(f);assert.equal(finish(f).code,"ALL_SIX");
// 6. All six must hold the same usable profile and mode before any write.
for(const [reason,action] of [["STATION_DIFFERENT",g=>g.ssids[4]=AP],["STATION_DIFFERENT",g=>g.profiles[7].ssid="Third"],["STATION_DIFFERENT",g=>g.ssids[3]=g.profiles[3].ssid="Third"],
    ["STATION_DIFFERENT",g=>g.auth[5]=6],["STATION_DIFFERENT",g=>g.counts[6]=2],["STATION_UNREAD",g=>g.profiles[5].ssid=null],
    ["STATION_UNREAD",g=>g.nodes[7].proc.getProfileCount=()=>{throw Error("x");}],["STATION_DIFFERENT",g=>{g.profiles[3].ssid=null;g.auth[7]=6;}]]){
    f=fixture(action);assert(f.tick().done,reason);assert.deepEqual([end(f).reason,end(f).written,end(f).requests,end(f).code],[reason,false,0,"NOT_APPLIED"]);
    assert.deepEqual([f.log["six-match"].equal,f.writes.length,f.moves.length,f.queries],[false,0,0,0]);spent(f);clean(f);
}
f=fixture(g=>g.auth[5]=6);f.tick();assert.deepEqual(f.log["six-match"].rows.map(v=>[v.mode,v.equal]),[2,3,4,5,6,7].map(i=>[i!==5,i!==5]));
for(const [code,action] of [["MODE_MISMATCH",g=>g.auth[2]=6],["ALIGNED",g=>g.ssids[0]=CAM],["CONTROL_NOT_DISTINCT",g=>g.ssids[1]=CAM],["PROFILE_COUNT",g=>g.counts[2]=2],["PROBE",g=>g.auth[0]=1]]){
    f=fixture(action);assert(f.tick().done);assert.equal(base(f).code,code);assert.deepEqual([f.order,f.writes.length],[["six-baseline"],0]);spent(f);
}
for(const action of [g=>g.selected[3]=0,g=>g.route=false,g=>g.up[6]=false,g=>g.networks[7]=[null]]){
    f=begin();action(f);next(f,15000);assert(next(f,15000));assert.deepEqual([end(f).reason,f.writes.length,f.moves.length,f.queries],["NOT_APPLIED",0,0,0]);spent(f);
}
// 7. Drift, lost authority or an uncertain request ends the session without another call.
const damage=[g=>g.live=false,g=>g.custody=false,g=>g.context="D",()=>{throw Error("journal");},g=>g.ssids[1]="Drift",g=>g.ssids[1]=CAM,g=>g.ssids[0]=AP,
    g=>g.ssids[2]="Drift",g=>g.ssids[6]="Drift",g=>g.profiles[2].ssid="Drift",g=>g.profiles[7].ssid="Drift",g=>g.profiles[4].ssid=null,g=>g.counts[5]=2,
    g=>g.x[0]=1,g=>g.x[1]=1,g=>g.x[2]=1,g=>g.x[4]+=0.0001,g=>g.x[7]=1,g=>g.auth[7]=6,g=>g.nodes[7].port.getMacAddress=()=>mac(9)];
for(const action of damage)for(const [k,n] of [["six-request-intent-2",0],["six-gate-2",0],["six-request-returned-3",2],["six-request-intent-4",2],["six-gate-4",2]]){
    f=written(all);f.after=v=>{if(v===k)action(f);};
    assert.throws(()=>{next(f,30000);turn(f);turn(f);},/CONFLICT/,k);spent(f);assert.equal(f.moves.length,n,k);assert.equal(f.queries,0);
}
for(const action of [g=>g.live=false,g=>g.custody=false,(g,i)=>g.x[i]=1,()=>{throw Error("native");}])for(const at of [2,5,7]){
    f=written(g=>g.onZero=(h,i)=>{join(h,i);if(i===at)action(h,i);});
    assert.throws(()=>{next(f,30000);for(let i=0;i<6;i++)turn(f);},/CONFLICT/);spent(f);assert.equal(f.moves.length,at-1);
}
f=written(g=>g.onZero=(h,i)=>{if(i===2)h.x[5]=1;});assert.throws(()=>{next(f,30000);turn(f);},/POSITION|DRIFT/);assert.deepEqual(f.moves,[2]);
f=first(all);delete f.nodes[3].moveByInPhysicalWS;assert.throws(()=>turn(f),/ALIGN_API/);spent(f);assert.deepEqual(f.moves,[2]);
f=first(all);f.wall+=119999;turn(f);assert.equal(f.moves.length,2);f.wall++;turn(f);assert.equal(f.moves.length,3);
f=written();f.wall+=180000;assert.throws(f.tick,/SIX_TIMEOUT/);f=asked(all);f.wall+=180000;assert.throws(f.tick,/SIX_TIMEOUT/);
f=asked(all);early(f);f.x[6]=1;assert.throws(()=>next(f,30000),/POSITION/);
f=asked(all);f.after=k=>{if(k==="six-leases")f.ssids[1]="Drift";};early(f);next(f,30000);assert.throws(()=>next(f,60000),/ALIGN_ACCESS_POINT/);assert(!end(f));
// 8. Only the reviewed plan is accepted.
for(const edit of [p=>p.experiment.requested=[2,3,4,5,6],p=>p.experiment.requested=[7,6,5,4,3,2],p=>delete p.experiment.requested,p=>p.experiment.written=[0,1],p=>p.experiment.aligned_ms=1,
    p=>p.experiment.post_ms=[1],p=>p.experiment.zero_delta=[1,0],p=>p.experiment.control_ap=2]){
    const p=JSON.parse(JSON.stringify(plan));edit(p);assert.throws(()=>fixture(g=>{g.env.CM_PLAN=p;}),/PLAN/);
}
console.log("Six checks passed");
