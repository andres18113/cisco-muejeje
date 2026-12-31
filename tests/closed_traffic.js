"use strict";
const fs = require("node:fs"), vm = require("node:vm"), assert = require("node:assert/strict");
function run(change) {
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
        const port={getOwnerDevice:()=>pc,getName:()=>"FastEthernet0",getIpAddress:()=>ip,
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
        getOwnerDevice:()=>printer,getName:()=>"FastEthernet0",isDhcpClientOn:()=>false,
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
    if(change && change!=="cold" && change!=="slow"){
        assert.throws(drive,/TRAFFIC_|LOST/);
        assert.equal(sent.length,["blocked","duplicate","printer-drift","custody","after-intent","replaced"].includes(change)?0:1);
        if(change==="timeout"||change==="partial"){
            assert.equal(records["traffic-incomplete"].echoes,change==="partial"?"0":"");
            assert.ok(clock>=180000);
        }
        assert.ok(!records["traffic-0"]);return;
    }
    drive();
    assert.equal(Object.keys(records).length,28);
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
console.log("20 synthetic traffic cases passed");
