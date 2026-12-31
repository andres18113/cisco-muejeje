"use strict";
const assert = require("node:assert/strict"), {fixture} = require("./closed_fixture.js");
function run(mode) {
    const f = fixture(undefined,1798000000000), sent = [], radios = [], add = f.ws.addDevice;
    const read = k => JSON.parse(f.files.get(f.path(k+".json")) || "null");
    const cross = f.plan.profile === "radio-cross", count = cross ? 8 : 7;
    let tick = 0;
    f.ipc.simulation = () => {
        // The supervisor renews its lease while the windows are open.
        const slot = Math.floor(f.a.run.lastClock/10000);
        for (const n of [slot,slot+1]) f.files.set(f.path("watch-"+n+".txt"),f.a.session);
        return {isSimulationMode:()=>false,getCurrentSimTime:()=>tick+=600};
    };
    f.ws.addDevice = (...args) => {
        const i = radios.length, name = add(...args), d = f.host.devices[i];
        const station = i >= (cross ? 2 : 1);
        const port = d.getPort(station ? "Wireless0" : "Port 1");
        let ssid = "Factory";
        const link = {getPort:()=>port,getObjectUuid:()=>"{abcd1234-1234-1234-1234-00000000000"+i+"}",
            getReceiverCount:()=>station||sent.length<count?0:i?1:5,getReceiverAt:j=>mode==="receiver"?null:radios[i?7:j+(cross?2:1)]};
        f.host.links.push(link);
        radios.push(link);
        Object.assign(port,{link,getType:()=>station?13:9,isWirelessPort:()=>true,getMacAddress:()=>"0200.0000.000"+i});
        const process = {getPort:()=>port,getOwnerDevice:()=>d,getAuthenType:()=>0,getEncryptType:()=>0,
            getSsid:()=>ssid,getCurrentApMac:()=>sent.length<count?undefined:
                i===count-1?(cross?"0200.0000.0001":"0000.0000.0000"):"0200.0000.0000",
            setSsid:s=>{assert.equal(read("radio-intent-"+i).ssid,s);sent.push(i);ssid=s;}};
        d.getProcess = n => mode==="missing" && i===3 ? null :
            n===(station?"WirelessClientProcess":"WirelessServerProcess") ? process : null;
        return name;
    };
    const write = f.a.files.writePlainTextToFile;
    f.a.files.writePlainTextToFile = (path, data) => {
        if(path.endsWith("/before-save.json")) f.files.set(f.path("save-watch.txt"),f.a.session+":"+f.a.run.savePending);
        if(mode==="cancel" && path.endsWith("/radio-intent-2.json"))f.files.set(f.path("cancel"),"");
        return write(path,data);
    };
    const result = f.run({role:mode==="reopen"?"reopen":"deploy"});
    assert.equal(f.opens(),0);
    if(mode==="reopen"||mode==="cancel"){
        assert.ok(read("failure"));assert.deepEqual(sent,mode==="cancel"?[0,1]:[]);
        assert.deepEqual(f.saves,[]);return;
    }
    assert.equal(result.role,"deploy",JSON.stringify(result));
    assert.equal(f.saves.length,1);
    assert.equal(read("topology").links.length,count);
    if(mode==="missing"){
        assert.deepEqual(sent,[]);assert.equal(read("radio-baseline").code,"INCONCLUSIVE");return;
    }
    assert.deepEqual(sent,Array.from({length:count},(_,i)=>i));
    assert.ok(read("radio-first").start-read("radio-applied-"+(count-1)).sim>=30000);
    assert.ok(read("radio-second").start-read("radio-applied-"+(count-1)).sim>=60000);
    if(cross) {
        for (const stage of ["radio-first","radio-second"]) {
            const v=read(stage);
            assert.equal(v.verified,false);
            assert.deepEqual(v.rows.map(x=>x.current),["AP","AP","A","A","A","A","A","B"]);
            assert.deepEqual(v.rows.slice(2).map(x=>[x.receiversA,x.receiversB]),mode==="receiver" ?
                Array(6).fill([null,null]):[...Array(5).fill([1,0]),[0,1]]);
        }
        return;
    }
    if(mode==="receiver"){
        for (const stage of ["radio-first","radio-second"]) {
            const v=read(stage);
            assert.equal(v.receivers,"UNKNOWN");
            assert.deepEqual(v.rows.slice(1).map(x=>x.current+x.receivers),
                [...Array(5).fill("MATCHnull"),"ZEROnull"]);
        }
        return;
    }
    for (const stage of ["radio-first","radio-second"]) {
        assert.deepEqual(read(stage).rows.slice(1).map(x=>x.current+x.receivers),
            ["MATCH1","MATCH1","MATCH1","MATCH1","MATCH1","ZERO0"]);
    }
}
for(const mode of ["complete","missing","receiver","cancel","reopen"])run(mode);
