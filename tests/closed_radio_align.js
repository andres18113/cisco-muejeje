"use strict";
// Whole session of the compiled radio-align or radio-six module, with a synthetic router.
const assert = require("node:assert/strict"), {fixture} = require("./closed_fixture.js");
const HEAD = "IP address       Client-ID/              Lease expiration        Type\n" +
    "                 Hardware address\n";
const lease = i => "10.250.77.1" + (i-1) + "     0200.0000.000" + i + "           --                     Automatic\n";
const uuid = (k, i) => "{abcd1234-1234-1234-" + k + "-00000000000" + i + "}";
function run(mode) {
    const f = fixture(undefined,1798000000000), add = f.ws.addDevice, commands = [], sent = [];
    const six = f.plan.profile === "radio-six", prefix = six ? "six-" : "align-", order = six ? [2,3,4,5,6,7] : [2];
    const read = k => JSON.parse(f.files.get(f.path(k+".json")) || "null");
    const io = f.a.files, exists = io.fileExists, contents = io.getFileContents, size = io.getFileSize;
    const watch = p => /\/watch-\d+\.txt$/.test(p);
    io.fileExists = p => watch(p) || exists(p);
    io.getFileContents = p => watch(p) ? f.a.session : contents(p);
    io.getFileSize = p => watch(p) ? f.a.session.length : size(p);
    let tick = 0;
    const moves = [], joined = [];
    f.ipc.simulation = () => ({isSimulationMode:()=>false,getCurrentSimTime:()=>tick+=1000});
    function router(d) {
        const s = {host:"Router",mode:"logout",suffix:"",ip:"0.0.0.0",mask:"0.0.0.0"};
        const line = () => ({getOwnerDevice:()=>d,getCommandInput:()=>"",getMode:()=>s.mode,
            getPrompt:()=>s.suffix?s.host+s.suffix:""});
        Object.assign(d.getPort("FastEthernet0/0"),{getIpAddress:()=>s.ip,getSubnetMask:()=>s.mask,
            isPortUp:()=>s.up===true,isProtocolUp:()=>s.up===true});
        Object.assign(d,{getHostName:()=>s.host,getEnablePassword:()=>"",getEnableSecret:()=>"",
            getConsoleLine:line,getIpcTerminalLine:line,
            enterCommand(c,start){
                commands.push([c,start]);
                if(start==="global")[s.mode,s.suffix]=["global","(config)#"];
                if(c==="show ip dhcp binding"){
                    [s.mode,s.suffix]=["enable","#"];
                    return {first:0,second:HEAD+joined.map(lease).join("")};
                }
                if(c==="end")[s.mode,s.suffix]=["enable","#"];
                else if(c==="exit")[s.mode,s.suffix]=["global","(config)#"];
                else if(c.startsWith("hostname "))s.host=c.slice(9);
                else if(c.startsWith("interface "))[s.mode,s.suffix]=["intF","(config-if)#"];
                else if(c.startsWith("ip address "))[,,s.ip,s.mask]=c.split(" ");
                else if(c==="no shutdown")s.up=mode!=="down";
                else if(c.startsWith("ip dhcp pool "))[s.mode,s.suffix]=["dhcp","(dhcp-config)#"];
                return {first:0,second:""};
            }});
    }
    const radios = [];
    f.ws.addDevice = (...args) => {
        const i = radios.length, name = add(...args), d = f.host.devices[i], station = i >= 2;
        if(i === 8){ router(d); return name; }
        const port = d.getPort(station ? "Wireless0" : "Port 1");
        let ssid = station || mode === "aligned" ? "StockStation" : "StockAccess";
        const link = {getPort:()=>port,getObjectUuid:()=>uuid("1234",i),
            getReceiverCount:()=>i?0:joined.length,getReceiverAt:j=>radios[joined[j]]};
        f.host.links.push(link);
        radios.push(link);
        Object.assign(port,{link,getType:()=>station?13:9,isWirelessPort:()=>true,isPowerOn:()=>true,
            isPortUp:()=>true,isProtocolUp:()=>true,isDhcpClientOn:()=>true,getMacAddress:()=>"0200.0000.000"+i});
        if(station)Object.assign(port,{getSubnetMask:()=>"255.255.255.0",
            getIpAddress:()=>joined.includes(i)?"10.250.77.1"+(i-1):"0.0.0.0"});
        else Object.assign(d.getPort("Port 0"),{isPortUp:()=>true,isProtocolUp:()=>true});
        const profile = {ssid:"StockStation",networkType:7,strength:0,macAddress:"0000.0000.0000",
            isDhcpEnabled:true,get key(){throw Error("secret");},get authenType(){throw Error("security");}};
        const process = {getPort:()=>port,getOwnerDevice:()=>d,getAuthenType:()=>0,getEncryptType:()=>0,
            getSsid:()=>ssid,getNetworkType:()=>station?7:3,getCurrentNetworkCount:()=>0,getRadioBand:()=>0,getStandardChannel:()=>0,
            isSsidBrdCastEnabled:()=>true,isMacFilterEnabled:()=>false,isAccessAllowed:()=>false,getMacAddressCount:()=>0,
            getProfileCount:()=>1,getCurrentProfile:()=>mode==="unreadable"&&i===2?undefined:profile,
            getCurrentApMac:()=>joined.includes(i)?"0200.0000.0000":undefined,
            setSsid:s=>{if(mode==="throw")throw Error("native");sent.push([i,s]);ssid=s;}};
        Object.assign(d,{getGlobalXPhysicalWS:()=>i ? 1224 : 1260,getGlobalYPhysicalWS:()=>1230,
            moveByInPhysicalWS:(x,y)=>{assert.deepEqual([i,x,y,sent.length],[order[moves.length],0,0,1]);
                moves.push(i);if(mode==="complete")joined.push(i);return false;},
            getProcess:n=>n===(station?"WirelessClient":"WirelessServer")?process:null});
        return name;
    };
    const write = io.writePlainTextToFile;
    io.writePlainTextToFile = (path, data) => {
        if(path.endsWith("/before-save.json")) f.files.set(f.path("save-watch.txt"),f.a.session+":"+f.a.run.savePending);
        return write(path,data);
    };
    const result = f.run({role:mode==="reopen"?"reopen":"deploy"});
    assert.equal(f.opens(),0);
    const shows = commands.filter(([c])=>/^(show|write|copy)/.test(c));
    if(mode==="reopen"||mode==="throw"){
        assert.equal(result.code,mode==="reopen"?"PERMIT_INVALID":"RADIO_IPC_CONFLICT");
        assert.deepEqual([sent,shows,moves,f.saves.length],[[],[],[],0]);
        return;
    }
    assert.equal(result.role,"deploy",JSON.stringify(result));
    assert.equal(f.saves.length,1);
    assert.deepEqual(f.host.toggles,[]);
    assert.equal(read("startup"),null);
    const code = read(prefix+"baseline").code, end = read(prefix+"end");
    for(const [path,text] of f.files)if(path.startsWith(f.a.dir)&&/\/(align|six|radio)-/.test(path))
        assert(!/Automatic|Lease exp|10\.250|0200\.0000|Stock(Station|Access)|"auth"/.test(text),path);
    if(mode==="aligned"||mode==="unreadable"||mode==="down"){
        assert.equal(code,{aligned:"ALIGNED",unreadable:"CLIENT_UNREADABLE",down:"AP_DIFFERENT"}[mode]);
        assert.deepEqual([sent,shows,moves],[[],[],[]]);
        assert.equal(end&&end.reason,mode==="down"?"NOT_APPLIED":null);
        return;
    }
    assert.equal(code,"AP_DIFFERENT");
    if(six && mode==="echo"){
        assert.deepEqual([moves,end.code,end.requests,end.held,shows],[[2],"HELD",1,"RESPONSE_TIMEOUT",[["show ip dhcp binding","enable"]]]);
        assert(!read("six-request-intent-3"));
        return;
    }
    if(six)for(const i of order){
        const v=read("six-response-"+i);
        assert(v.ready && v.unique && v.prefix===i-1 && v.firstSample.end<=v.firstReady);
        assert(read("radio-response-"+i).start>=v.firstReady+500);
        if(i<7)assert(read("six-request-intent-"+(i+1)).sim>=v.sim);
    }
    assert.deepEqual([sent,moves,shows],[[[0,"StockStation"]],order,[["show ip dhcp binding","enable"]]]);
    if(six)assert.deepEqual([end.written,end.requests,end.code,end.services],mode==="complete"?[true,6,"ALL_SIX",6]:[true,6,"NO_SERVICE",0]);
    else assert.deepEqual([end.written,end.zero,end.clients[0].associatedAfterZero],[true,true,mode==="complete"]);
    assert.deepEqual(read(prefix+"leases").rows.map(v=>v.lease),[2,3,4,5,6,7].map(i=>joined.includes(i)?"MATCH":"NONE"));
    assert(read("radio-late").start-read(six?"six-request-returned-7":"align-zero-returned").appliedAt>=120000);
}
for(const mode of ["complete","echo","aligned","unreadable","down","throw","reopen"])run(mode);
console.log("Align session checks passed");
