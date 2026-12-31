"use strict";
// Whole session of the compiled radio-profile-only module, with a synthetic router.
const assert = require("node:assert/strict"), {fixture} = require("./closed_fixture.js");
const HEAD = "IP address       Client-ID/              Lease expiration        Type\n" +
    "                 Hardware address\n";
const LEASE = HEAD + "10.250.77.11     0200.0000.0002           --                     Automatic\n";
const uuid = (k, i) => "{abcd1234-1234-1234-" + k + "-00000000000" + i + "}";
function run(mode) {
    const f = fixture(undefined,1798000000000), add = f.ws.addDevice, commands = [], sent = [], calls = [];
    const read = k => JSON.parse(f.files.get(f.path(k+".json")) || "null");
    const io = f.a.files, exists = io.fileExists, contents = io.getFileContents, size = io.getFileSize;
    const watch = p => /\/watch-\d+\.txt$/.test(p);
    io.fileExists = p => watch(p) || exists(p);
    io.getFileContents = p => watch(p) ? f.a.session : contents(p);
    io.getFileSize = p => watch(p) ? f.a.session.length : size(p);
    let moves = 0, tick = 0, joined = false;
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
                    if(mode==="pager")return {first:0,second:HEAD+" --More-- "};
                    if(mode==="blank")return {first:0,second:""};
                    return {first:0,second:joined?mode==="partial"?LEASE.split("\n").slice(1).join("\n"):LEASE:HEAD};
                }
                if(c==="end")[s.mode,s.suffix]=["enable","#"];
                else if(c==="exit")[s.mode,s.suffix]=["global","(config)#"];
                else if(c.startsWith("hostname "))s.host=c.slice(9);
                else if(c.startsWith("interface "))[s.mode,s.suffix]=["intF","(config-if)#"];
                else if(c.startsWith("ip address "))[,,s.ip,s.mask]=c.split(" ");
                else if(c==="no shutdown")s.up=mode!=="down";
                else if(c.startsWith("ip dhcp pool "))[s.mode,s.suffix]=["dhcp","(dhcp-config)#"];
                return {first:0,second:mode==="reject"&&c==="no shutdown"?"% Invalid input":""};
            }});
    }
    const radios = [];
    f.ws.addDevice = (...args) => {
        const i = radios.length, name = add(...args), d = f.host.devices[i], station = i >= 2;
        if(i === 8){ router(d); return name; }
        const port = d.getPort(station ? "Wireless0" : "Port 1");
        let ssid = "Factory";
        const link = {getPort:()=>port,getObjectUuid:()=>uuid("1234",i),
            getReceiverCount:()=>joined&&!i?1:0,getReceiverAt:()=>radios[2]};
        f.host.links.push(link);
        radios.push(link);
        Object.assign(port,{link,getType:()=>station?13:9,isWirelessPort:()=>true,isPowerOn:()=>true,
            isPortUp:()=>true,isProtocolUp:()=>true,isDhcpClientOn:()=>true,getMacAddress:()=>"0200.0000.000"+i});
        if(station)Object.assign(port,{getSubnetMask:()=>"255.255.255.0",
            getIpAddress:()=>joined&&i===2?"10.250.77.11":"0.0.0.0"});
        else Object.assign(d.getPort("Port 0"),{isPortUp:()=>true,isProtocolUp:()=>true});
        const profile = {name:"Factory",ssid:"FactoryLabel",networkType:7,strength:0,macAddress:"0000.0000.0000",
            authenType:0,isDhcpEnabled:true,isDhcpv6Enabled:false,ipAddress:"0.0.0.0",subnetMask:"0.0.0.0",
            defaultGateway:"0.0.0.0",dnsServer:"0.0.0.0",get key(){throw Error("secret");}};
        const process = {getPort:()=>port,getOwnerDevice:()=>d,getAuthenType:()=>0,getEncryptType:()=>0,
            getSsid:()=>ssid,getNetworkType:()=>station?7:3,getCurrentNetworkCount:()=>i===2&&moves?1:0,
            getCurrentNetworkAt:()=>({ssid:"PT-PILOT-A",macAddress:"0200.0000.0000",strength:1,networkType:7}),getRadioBand:()=>0,getStandardChannel:()=>0,
            isSsidBrdCastEnabled:()=>true,isMacFilterEnabled:()=>false,isAccessAllowed:()=>false,getMacAddressCount:()=>0,
            getProfileCount:()=>1,
            getCurrentProfile:()=>profile,getCurrentApMac:()=>joined&&i===2?"0200.0000.0000":undefined,
            setSsid:s=>{sent.push(i);ssid=s;},
            setCurrentProfileStringIPs:(...v)=>{calls.push([i,v.length]);joined=mode==="complete"||mode==="partial";return true;}};
        Object.assign(d,{getGlobalXPhysicalWS:()=>i ? 1224 : 1260,getGlobalYPhysicalWS:()=>1230,
            moveByInPhysicalWS:(x,y)=>{assert.deepEqual([i,x,y,sent.length,moves++],[2,0,0,8,0]);return false;},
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
    if(mode==="reopen"||mode==="reject"){
        assert.equal(result.code,mode==="reopen"?"PERMIT_INVALID":"IOS_REJECTED");
        assert.deepEqual([sent,calls,shows],[[],[],[]]);
        return;
    }
    assert.equal(result.role,"deploy",JSON.stringify(result));
    assert.equal(f.saves.length,1);
    assert.equal(moves,1);
    assert.deepEqual(sent,[0,1,2,3,4,5,6,7]);
    assert.equal(read("topology").links.length,9);
    assert.equal(read("startup"),null);
    const end = read("profile-end"), leases = read("profile-leases");
    if(mode==="down"){
        assert.equal(end.reason,"GATEWAY_NOT_READY");assert.deepEqual([calls,shows],[[],[]]);return;
    }
    assert.equal(end.reason,"OBSERVED");
    assert.equal(end.outcome,{complete:"SUBJECT_LEASE",echo:"NO_EFFECT",pager:"INCONCLUSIVE",blank:"INCONCLUSIVE",partial:"INCONCLUSIVE"}[mode]);
    assert(read("radio-second").start-read("radio-applied-7").sim>=30000);
    assert.deepEqual(f.host.toggles,[]);
    assert.deepEqual(calls,[[2,15]]);
    assert.deepEqual(shows,[["show ip dhcp binding","enable"]]);
    assert.deepEqual(commands.slice(0,-1).map(v=>v[0]),[].concat(...Array.from(f.plan.actions,v=>[...v.commands,"end"])));
    assert.equal(end.route,true);assert.equal(end.gaps,0);
    if(mode==="blank")assert.equal(leases.code,"NO_LINES");
    else if(mode==="partial")assert.deepEqual([leases.code,leases.header,leases.total,end.lease,end.radio],["PARTIAL",0,1,"UNREAD","A"]);
    else if(mode==="pager")assert.deepEqual([leases.code,leases.reason],["UNOBSERVABLE","IOS_INCOMPLETE"]);
    else assert.deepEqual(leases.rows.map(v=>v.lease),[mode==="complete"?"MATCH":"NONE",...Array(5).fill("NONE")]);
    assert(read("radio-late").start-read("profile-call-returned").sim>=120000);
    for(const [path,text] of f.files)if(path.startsWith(f.a.dir)&&/\/(profile|radio)-/.test(path))
        assert(!/Automatic|Lease exp|10\.250|0200\.0000|Factory/.test(text),path);
}
for(const mode of ["complete","echo","pager","blank","partial","down","reject","reopen"])run(mode);
console.log("Profile session checks passed");
