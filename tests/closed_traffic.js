"use strict";
const fs = require("node:fs"), vm = require("node:vm"), assert = require("node:assert/strict");
function run(change, integrated=false) {
    let clock = 0, sent = [], records = {}, alive = true;
    const sites = ["Router0", "Router3", "Router4"], pcs = {}, plan = {
        profile:"full", actions:[], devices:[], verification:{l3:[]}
    };
    sites.forEach((site,i)=>{
        const name="P"+i, gateway="10."+i+".1.1", ip="10."+i+".1.2";
        plan.actions.push({name,kind:"set_endpoint_dhcp",id:"a"+i,port:"FastEthernet0",prefix:24,gateway});
        plan.devices.push({name,model:"PC-PT"});
        plan.verification.l3.push({name:site,port:"FastEthernet0/0.10",address:gateway,mask:"255.255.255.0"});
        const id="{00000000-0000-0000-0000-00000000000"+(i+1)+"}";
        const pc=pcs[name]={getType:()=>8,getModel:()=>"PC-PT",getPort:()=>port,getCommandPrompt:()=>line};
        const port={getMacAddress:()=>"0011.2233.440"+i,getOwnerDevice:()=>pc,getName:()=>"FastEthernet0",getIpAddress:()=>ip,
            getSubnetMask:()=>"255.255.255.0",isDhcpClientOn:()=>true};
        let history = "Cisco Packet Tracer PC Command Line 1.0\nC:\\>";
        const line={getOwnerDevice:()=>pc,getObjectUuid:()=>id,getOutput:()=>history,
            enterCommand(inputCommand) {
                sent.push([name,inputCommand]);
                const target=inputCommand.slice(5);
                if(change==="timeout") return;
                if(change==="slow") clock+=45000;
                if(change==="partial"){
                    history+=inputCommand+"\nPinging "+target+" with 32 bytes of data:\nRequest timed out.\n";
                    return;
                }
                if(change==="lost") alive=false;
                if(change==="changed") port.getIpAddress=()=>"10.0.1.3";

                let text="Pinging "+target+" with 32 bytes of data:\r\n"+
                    ("Reply from "+target+": bytes=32 time<1ms TTL=126\r\n").repeat(4)+
                    "Ping statistics for "+target+":\nPackets: Sent = 4, Received = 4, Lost = 0 (0% loss),\n";
                if(change==="cold" && sent.length<=7) text=text.replace(/Reply from .+/, "Request timed out.")
                    .replace("Received = 4, Lost = 0 (0%", "Received = 3, Lost = 1 (25%");
                if(change==="wrong")text=text.replace("Reply from "+target,"Reply from 10.99.0.5");
                if(change==="loss")text=text.replace("Received = 4","Received = 3");
                if(change==="unreachable")text=text.replace(/Reply from .+/, "Destination host unreachable.");
                if(change==="stale") history="";
                if(change!=="noecho") history+=inputCommand+"\n";
                history+=text+(change==="error"?"Invalid\n":"")+"C:\\>";
            }};
    });
    const printer = {getType:()=>10,getModel:()=>"Printer-PT",getPort:()=>({
        getMacAddress:()=>"0011.2233.4403",getOwnerDevice:()=>printer,getName:()=>"FastEthernet0",isDhcpClientOn:()=>false,
        getSubnetMask:()=>"255.255.255.0", getIpAddress:()=>change==="printer-drift"?"10.2.30.6":"10.2.30.5"
    })};
    pcs["Printer"]=printer;
    plan.devices.push({name:"Printer",model:"Printer-PT"});
    plan.verification.l3.push({name:"Router4",address:"10.2.30.1",mask:"255.255.255.0",port:"FastEthernet0/0.30"});
    plan.actions.push({name:"Printer",id:"pr",kind:"set_endpoint_static",port:"FastEthernet0",
        address:"10.2.30.5", mask:"255.255.255.0", gateway:"10.2.30.1"});
    const ctx=vm.createContext({CM_PLAN:plan,Date:{now:()=>clock},ipc:{simulation:()=>({isSimulationMode:()=>false,getCurrentSimTime:()=>Math.floor(clock/5)}),network:()=>({getDevice:n=>pcs[n]})},
        cmRequire:(v,c)=>{if(!v)throw Error(c);},cmClosedContext:()=>1,cmClosedLease:()=>{if(!alive)throw Error("LOST");},
        cmClosedRecord:(a,k,v)=>{assert.ok(!records[k]);records[k]=v;}});
    for(const f of ["traffic","runner"])vm.runInContext(fs.readFileSync("EXTENSION/deployment/"+f+".js","utf8"),ctx);
    const r={role:change==="reopen"?"reopen":"deploy",physical:{custody:()=>change!=="custody" && (change!=="after-intent" || !records["traffic-intent-0"]),owns:(n,d)=>pcs[n]===d},
        step:"diagnose",position:0,inspection:{count:0,clearForTraffic:()=>change!=="blocked"},
        trafficAddresses:{"@10.2.30.5":"pr","@10.0.1.2":"a0","@10.1.1.2":"a1","@10.2.1.2":"a2"},
        filename:"sealed",target:"sealed",context:1};
    const queries=[];
    if(integrated) {
        for(const f of ["radio-profile-only","traffic-arp"])
            vm.runInContext(fs.readFileSync("EXTENSION/deployment/"+f+".js","utf8"),ctx);
        r.reader={_arp(name,slot) {
            queries.push([name,slot,sent.length]);
            assert.ok(records["traffic-arp-intent-"+slot]);
            const idx=+slot[0], n=idx===0?1:2, printer=idx===6;
            const prefix="10."+n+(printer?".30.":".1."), port="FastEthernet0/0."+(printer?30:10);
            if(change==="arp-fail" || (change==="arp-after" && slot==="0-after")) throw Error("TRAFFIC_REFUSED");
            if(change==="arp-drift") pcs.P1.getPort().getMacAddress=()=>"0022.1234.5577";
            const header="Protocol  Address  Age (min) Hardware Addr Type Interface\n";
            const own="Internet "+prefix+"1 - 0011.3344.5566 ARPA "+port+"\n";
            const row="Internet "+prefix+(printer?5:2)+" 0 0011.2233.440"+(printer?3:n)+" ARPA "+port+"\n";
            if(change==="arp-shape") return header+own+"ignored-raw-data\n";
            return header+own+(slot.endsWith("before")?"":row);
        }};
    }
    if(change==="duplicate")r.trafficAddresses["@10.1.1.2"]="DUPLICATE_OR_UNCONFIRMED";
    const a={run:change==="replaced"?{}:r};
    function drive(){
        for(let t=0;t<900&&r.step!=="finish";t++)clock+=ctx.cmClosedAdvance(a,r);
        assert.equal(r.step,"finish");
    }
    if(change==="reopen"){drive();assert.equal(sent.length,0);return;}
    if(change==="blocked"){
        drive();assert.equal(sent.length,0);assert.equal(records["traffic-held"].code,"TERMINAL_BLOCKED");return;
    }
    if(change && change!=="cold" && change!=="slow" && change!=="arp-shape"){
        assert.throws(drive,/TRAFFIC_|LOST/);
        assert.equal(sent.length,["arp-drift","arp-fail","blocked","duplicate","printer-drift","custody","after-intent","replaced"].includes(change)?0:1);
        if(change==="timeout"||change==="partial"){
            assert.equal(records["traffic-incomplete"].echoes,change==="partial"?"0":"");
            assert.ok(clock>=180000);
        }
        if(change==="arp-after") {
            assert.equal(records["traffic-0"].echoes,"1111");
            assert.ok(!records["traffic-arp-0-after"]);
        } else assert.ok(!records["traffic-0"]);
        return;
    }
    drive();
    assert.equal(Object.keys(records).length,integrated?40:28);
    if(integrated) {
        const expected=[];
        for(const i of [0,2,6]) for(const phase of ["before","after"]) {
            const slot=i+"-"+phase;
            expected.push([i===0?"Router3":"Router4",slot,i+(phase==="before"?0:1)]);
            const row=records["traffic-arp-"+slot];
            assert.deepEqual(Object.keys(row).slice(0,4),["label","state","at_ms","verified"]);
            if(change==="arp-shape") {
                assert.equal(row.state,"UNREADABLE");
                assert.equal(row.shape,"ROW_WIDTH");
                assert.ok(!JSON.stringify(row).includes("ignored-raw-data"));
            } else {
                assert.equal(row.state,phase==="before"?"ABSENT":"MATCH");
                assert.ok(!("shape" in row));
            }
            assert.equal(row.verified,false);
            assert.ok(!JSON.stringify(row).includes("0011"));
        }
        assert.deepEqual(queries,expected);
    }
    for(let i=0;i<14;i++) {
        const lost=change==="cold" && i<7;
        assert.equal(records["traffic-"+i].round,i<7?1:2);
        assert.equal(records["traffic-"+i].echoes,lost?"0111":"1111");
        assert.equal(records["traffic-"+i].code,lost?"ICMP_LOSS":"ICMP_ECHO");
        assert.equal(records["traffic-"+i].replies,lost?3:4);
    }
    const paths=[[0,1],[1,0],[0,2],[2,0],[1,2],[2,1]];
    const one=paths.map(([s,d])=>["P"+s,"ping 10."+d+".1.2"]);
    one.push(["P2","ping 10.2.30.5"]);
    assert.deepEqual(sent,one.concat(one));
}
for(const c of ["","custody","after-intent","replaced","slow","partial","cold","printer-drift","reopen","blocked","duplicate","wrong","loss","unreachable","error","stale","changed","noecho","timeout","lost"])run(c);
for(const c of ["cold","arp-fail","arp-drift","arp-after","arp-shape"])run(c,true);

// Exercise the real guarded IOS entry point independently of the PC scheduler.
for(const fault of ["","order","busy","identity","pager","reopen"]) {
    const plan={profile:"full",devices:[{name:"Router3",type:0,model:"2811"}],actions:[],links:[]};
    const ctx=vm.createContext({CM_PLAN:plan});
    for(const file of ["traffic-arp","configuration","radio-profile-only"])
        vm.runInContext(fs.readFileSync("EXTENSION/deployment/"+file+".js","utf8"),ctx);
    let calls=0;
    const line={getOwnerDevice:()=>d,getCommandInput:()=>fault==="busy"?"x":"",
        getMode:()=>"enable",getPrompt:()=>"Router3#"};
    const d={getName:()=>"Router3",getType:()=>0,getModel:()=>"2811",getPower:()=>true,
        isBooting:()=>false,getHostName:()=>"Router3",getEnablePassword:()=>"",getEnableSecret:()=>"",
        getObjectUuid:()=>"{00000000-0000-0000-0000-00000000000"+(fault==="identity"&&calls?2:1)+"}",
        getConsoleLine:()=>line,getIpcTerminalLine:()=>line,
        enterCommand(cmd,mode) {
            calls++;
            assert.equal(cmd,"show arp");
            assert.equal(mode,"enable");
            return [0,fault==="pager"?"--More--":"ok"];
        }};
    const reader=ctx.cmClosedConfiguration({network:()=>({getDevice:()=>d})},plan,
        fault==="reopen"?null:(name,device)=>device===d);
    const send=()=>reader._arp("Router3",fault==="order"?"0-after":"0-before");
    if(fault) assert.throws(send,/IOS_(BUSY|READ_ORDER|IDENTITY|INCOMPLETE)/);
    else {
        assert.equal(send(),"ok");
        assert.throws(send,/IOS_READ_ORDER/);
    }
    assert.throws(send,/CONFIG_BLOCKED/);
    assert.equal(calls,["busy","order","reopen"].includes(fault)?0:1);

    const parse=rows=>ctx.cmTrafficArpState("Protocol Address Age (min) Hardware Addr Type Interface\n"+rows,
        {action:{gateway:"10.1.1.1"},ip:"10.1.1.2",mac:"001122334401"},"FastEthernet0/0.10");
    const own="Internet 10.1.1.1 - 0000.1234.5678 ARPA FastEthernet0/0.10\n";
    const bad="Internet 10.1.1.2 0 0011.ffff.ff01 ARPA FastEthernet0/0.10\n";
    assert.equal(parse(own+bad),"CONFLICT");
    for(const rows of [bad,own+bad+bad,own+"truncated",own+"--More--"])
        assert.equal(parse(rows),"UNREADABLE");
}

// A shape is a closed category for the first rejection, never terminal text.
{
    const ctx=vm.createContext({});
    for(const file of ["traffic-arp","radio-profile-only"])
        vm.runInContext(fs.readFileSync("EXTENSION/deployment/"+file+".js","utf8"),ctx);
    const header="Protocol Address Age (min) Hardware Addr Type Interface\n";
    const gateway="Internet 10.1.1.1 - 0000.1234.5678 ARPA FastEthernet0/0.10";
    const body=header+gateway;
    const target={action:{gateway:"10.1.1.1"},ip:"10.1.1.2",mac:"001122334401"};
    for(const [shape,table] of [
        ["NO_ROWS",header],["ROW_LIMIT",header+(gateway+"\n").repeat(513)],
        ["CR_ONLY",body.replace("\n","\r")],["ECHO","Router3#show arp\n"+body+"\nRouter3#"],
        ["PROMPT",body+"\nRouter3#"],["HEADER",body.replace("Protocol","custom")],
        ["HEADER_AGE",body.replace("Age (min)","Age(min)")],
        ["HEADER_HARDWARE",body.replace("Hardware Addr","Hardware Address")],
        ["BLANK",header+"\n"+gateway],["SYSLOG",body+"\n%LINK-3-UPDOWN: text"],
        ["INCOMPLETE",body+"\nInternet 10.1.1.2 0 Incomplete ARPA"],
        ["ROW_WIDTH",body+"\ntruncated"],["PROTOCOL",body.replace("Internet","other")],
        ["ADDRESS",body.replace("10.","256.")],["DUPLICATE",body+"\n"+gateway],
        ["AGE",body.replace(" - "," ? ")],["MAC",body.replace("0000","0100")],
        ["TYPE",body.replace("ARPA","other")],["INTERFACE",body.replace("FastEthernet","?")],
        ["GATEWAY_MISSING",body.replace("10.1.1.1","10.1.1.2")],
        ["GATEWAY_AGE",body.replace(" - "," 0 ")],
        ["GATEWAY_PARENT",body.replace("/0.10","/0")],
        ["GATEWAY_PORT",body.replace("FastEthernet","Fa")]
    ]) {
        const descriptor={};
        assert.equal(ctx.cmTrafficArpState(table,target,"FastEthernet0/0.10",descriptor),"UNREADABLE");
        assert.deepEqual(descriptor,{shape});
    }
}
