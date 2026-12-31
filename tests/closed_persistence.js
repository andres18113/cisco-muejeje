// Use the sequencer's typed synthetic IPC, including its real completion index.
"use strict";
const assert = require("node:assert/strict");
const compact = "Building configuration...\nCompressed configuration from 4200 bytes to 1100 bytes[OK]\n[OK]\n\n";
const ok = "Building configuration...\r\n[OK]";
module.exports = (ctx, mock, finish, compiled) => {
    function attach(plan, env, role) {
        ctx.CM_PLAN = plan;
        return ctx.cmClosedPersistence(env.ipc,plan,env.api,role);
    }
    function fixture(role="deploy", applied=true, model="2811") {
        const plan = {profile:"routing-core", devices:[{name:"R1",model,type:model==="2811" ? 0 : model==="2960-24TT" ? 1 : 16}],
            actions:[{id:"host",phase:"configuration",name:"R1",
                kind:"configure_hostname",commands:["hostname R1"]}],links:[],voice_signals:[]};
        const env = mock(plan), d = env.all.get("R1");
        if (role==="deploy" && applied) finish(env,plan.actions[0]);
        else d.host="R1";
        const calls = [];
        d.getStartupFile = () => { throw Error("unexpected vector access"); };
        d.enterCommand = (cmd,mode) => {
            calls.push([cmd,mode]);
            if (cmd==="show startup-config") {
                d.mode="enable";
                d.suffix="#";
                return d.startup ? d.startup() : [0, "!\nhostname R1\ndescription private-value\n!\nend"];
            }
            return d.response ? d.response() : [0, ok];
        };
        const api = attach(plan,env,role);
        return {plan,env,d,calls,api};
    }
    if (compiled) {
        const deployment = mock(compiled);
        if (compiled.profile === "hardware") {
            assert.throws(()=>attach(compiled,deployment,"deploy"),/PERSISTENCE_PROFILE/);
            console.log(JSON.stringify({writes:0,reads:0,actions:0}));
            return;
        }
        const steps = deployment.api.steps();
        assert.equal(deployment.api.phones(),compiled.profile==="full"?69:0);
        for (const a of steps) finish(deployment,a);
        const writer = attach(compiled,deployment,"deploy");
        const reopened = mock(compiled);
        const reader = attach(compiled,reopened,"reopen");
        const hosts = compiled.devices.filter(d=>steps.some(a=>a.commands.length && a.name===d.name));
        assert.deepEqual([...writer.names()],hosts.map(d=>d.name));
        assert.deepEqual([...reader.names()],hosts.map(d=>d.name));
        let writes = 0, reads = 0, actions = 0;
        const tables = new Map();
        for (const [i,{name}] of hosts.entries()) {
            const entry=deployment.all.get(name), copy=reopened.all.get(name);
            const blocks = new Map([["",[]]]);
            tables.set(name,steps.filter(a=>a.commands.length && a.name===name));
            for (const target of tables.get(name)) {
                let section = "";
                for (let c of target.commands) {
                    if (c==="exit") { section=""; continue; }
                    if (/^(interface |vlan |ip dhcp pool |router rip$|dial-peer voice |telephony-service$|ephone(-dn)? )/.test(c)) {
                        section=c;
                        if (!blocks.has(c)) blocks.set(c,[]);
                        continue;
                    }
                    if (target.phone) c=c.replace("{{PHONE_MAC}}",deployment.all.get(target.phone).mac);
                    // IOS prints a repeated setting once.
                    if (c!=="create cnf-files" && !blocks.get(section).includes(c)) blocks.get(section).push(c);
                }
            }
            const lines=[];
            for (const [section,body] of blocks) {
                if (section) lines.push("!",section);
                lines.push(...body.map(c=>(section?" ":"")+c));
            }
            lines.push("end");
            copy.host=entry.host;
            entry.getStartupFile=copy.getStartupFile=()=>{ throw Error("unexpected vector access"); };
            copy.enterCommand=(cmd,mode)=>{
                reads++;
                assert.equal(cmd,"show startup-config");
                assert.equal(mode,"enable");
                copy.mode="enable";
                copy.suffix="#";
                return {first:0,second:name+"#"+cmd+"\r\nUsing 5234 out of 65536 bytes\r\n"+
                    lines.join("\r\n")+"\r\n"+name+"#"};
            };
            entry.enterCommand=(cmd,mode)=>{
                if (cmd==="show startup-config") {
                    reads++;
                    assert.equal(mode,"enable");
                    return [0,lines.join("\n")];
                }
                writes++;
                assert.equal(cmd,"write memory");
                assert.equal(mode,"enable");
                if(entry.getModel()==="3650-24PS") return {first:0,second:compact};
                return i%2 ? [0,ok] : {first:0,second:ok};
            };
            const receipt = writer.write(i);
            assert.deepEqual(JSON.parse(JSON.stringify(receipt)),
                {name,result:{code:"WRITE_ACCEPTED",verified:false}});
        }
        for (const api of [writer,reader]) {
            for (const [i,{name}] of hosts.entries()) {
                const record=api.read(i);
                assert.equal(record.name,name);
                assert.equal(record.result.code,"STARTUP_LINES");
                assert.equal(record.result.verified,false);
                assert.doesNotMatch(JSON.stringify(record),/0200\.0000|hostname |switchport |172\.16\./);
                const expected=tables.get(name);
                assert.equal(expected.length,record.result.actions.length);
                for (const [k,a] of record.result.actions.entries()) {
                    const target=expected[k];
                    assert.equal(a.id,target.id);
                    assert.equal(a.state,target.kind==="generate_phone_configuration_files"?
                        "UNOBSERVABLE":"MATCH");
                    actions++;
                }
            }
        }
        assert.equal(reopened.events.length,0);
        // The startup reader applies the source rule on its own.
        if (compiled.profile === "full") {
            const site = compiled.verification.extensions.filter(e=>e.name==="Router3").map(e=>e.phone);
            const at = hosts.findIndex(h=>h.name==="Router3");
            for (const [change, code] of [
                [{names:["Switch","Vlan1","PC"]}, /STARTUP_MAC_SOURCE/],
                [{names:["Switch","PC"]}, /STARTUP_MAC_SOURCE/],
                [{names:["PC","Vlan1","Switch"], pc:reopened.all.get(site[6]).mac}, /STARTUP_MAC_SOURCE/],
                [{mac:"0000.0000.0000"}, /STARTUP_MAC_SOURCE/], [{mac:null}, /STARTUP_MAC_SOURCE/],
                [{names:["Vlan1"], mac:""}, /STARTUP_MAC_SOURCE/],
                [{mac:"", getPortCount:()=>33, limit:1}, /STARTUP_MAC_SOURCE/],
                [{mac:"0300.0000.0001"}, /STARTUP_MAC$/], [{cable:""}, /STARTUP_MAC$/],
                [{mac:{toString:()=>"0200.0099.0001"}}, /STARTUP_MAC$/],
                [{cable:reopened.all.get(site[6]).mac}, /STARTUP_MAC_SOURCE/],
                [{mac:reopened.all.get(site[0]).mac}, /STARTUP_MAC$/],
                [{mac:"0200.0099.0001"}, 1],
                [{names:["PC","Vlan1","Switch"], pc:"0000.0000.0000"}, 0]
            ]) {
                const env = mock(compiled), before = reads;
                for (const {name} of hosts) {
                    const d = env.all.get(name), copy = reopened.all.get(name);
                    d.host = copy.host;
                    d.getStartupFile = copy.getStartupFile;
                    d.enterCommand = (...args) => {
                        [d.mode, d.suffix] = ["enable", "#"];
                        return copy.enterCommand(...args);
                    };
                }
                const api = attach(compiled,env,"reopen");
                const last = env.all.get(site[6]), at0 = last.getPortAt;
                Object.assign(last,change);
                if (change.limit) last.getPortAt = i => i < change.limit ? at0(i) : assert.fail();
                const run = () => Array.from({length:at+1},(_,i)=>api.read(i)).pop();
                if (typeof code !== "number") assert.throws(run,code,JSON.stringify(change));
                else assert.equal(run().result.actions.filter(a=>a.state==="DRIFT").length,code);
                reads = before;
            }
        }
        console.log(JSON.stringify({writes,reads,actions}));
        return;
    }
    assert.equal(compact.length, 91);
    assert.equal(compact.split("\n").length, 5);
    for (const text of [compact, compact.replace("[OK]", ""), compact.replace(/\n/g, "\r\n")]) {
        const {api,d,calls}=fixture("deploy",true,"3650-24PS");
        d.response=()=>({first:0,second:text});
        assert.equal(api.write(0).result.code, "WRITE_ACCEPTED");
        assert.equal(api.read(0).result.code,"STARTUP_LINES");
        assert.deepEqual(calls,[["write memory","enable"],["show startup-config","enable"]]);
    }
    for (const [model,status,text] of [
        ["2811",0,compact], ["3560-24PS",0,compact], ["2960-24TT",0,compact],
        ["3650-24PS",2,compact], ...[
            compact.replace("\n[OK]",""), compact.replace("4200","0"), compact.replace("1100","4201"),
            compact.replace("1100","12345678"), compact.replace("bytes","bits"), compact+"[OK]",
            compact+"%", compact+"--More--", compact+"[confirm]", compact+"private-value"
        ].map(s=>["3650-24PS",0,s])
    ]) {
        const {api,d,calls}=fixture("deploy",true,model);
        d.response=()=>({first:status,second:text});
        assert.throws(()=>api.write(0),/WRITE_UNCERTAIN/);
        assert.throws(()=>api.write(0),/PERSISTENCE_BLOCKED/);
        assert.doesNotMatch(JSON.stringify(api.evidence()),/private-value|4200/);
        assert.equal(calls.length,1);
    }
    for (const response of [[0,ok], {first:0,second:"R1#write memory\n"+ok+"\r\nR1#"}]) {
        const {d,api,calls}=fixture();
        d.response=()=>response;
        api.names()[0]="foreign";
        assert.equal(api.write(0).result.code,"WRITE_ACCEPTED");
        assert.equal(api.evidence(),null);
        const record=api.read(0);
        assert.equal(api.evidence(),null);
        assert.equal(record.name,"R1");
        assert.equal(record.result.actions[0].state,"MATCH");
        assert.doesNotMatch(JSON.stringify(record),/private-value|Core/);
        assert.throws(()=>api.write(0),/PERSISTENCE_ORDER/);
        assert.deepEqual(calls,[["write memory","enable"],["show startup-config","enable"]]);
    }
    {
        const {env,plan,api,calls}=fixture();
        api.write(0);
        assert.throws(()=>attach(plan,env,"deploy"),/PERSISTENCE_DUPLICATE/);
        assert.equal(calls.length,1);
    }
    {
        const {api,calls}=fixture();
        assert.throws(()=>api.write(0,"external"),/PERSISTENCE_ORDER/);
        assert.equal(calls.length,0);
    }
    for (const response of [null,undefined,true,0,[0,""],[1,ok],[false,ok],["0",ok],[0,ok,1],
        Object.assign([0,ok],{error:true}),
        {first:0,second:ok,error:true}, {first:0,second:5}, [0,"[OK]"],[0,ok+"\n[OK]"],
        [0,ok+"\n[confirm]"],[0,"Continue? [yes/no]\n"+ok], [0,ok+"\nOther#"],
        [0,ok+"\n% invalid input"],[0,ok+"\n--More--"],[0,ok+"\n\x1b"],[0," ".repeat(4097)+ok]]) {
        const {api,d,calls}=fixture();
        d.response=()=>response;
        assert.throws(()=>api.write(0),/WRITE_UNCERTAIN/);
        assert.throws(()=>api.write(0),/PERSISTENCE_BLOCKED/);
        assert.equal(calls.length,1);
    }
    for (const status of [0,2,4,5,NaN,1.5,-2,"0","private-value",false]) {
        const {api,d,calls}=fixture();
        d.response=()=>[status,"private-value"];
        assert.throws(()=>api.write(0),/WRITE_UNCERTAIN/);
        const evidence=api.evidence();
        assert.equal(evidence.form,"ARRAY");
        assert.equal(evidence.status,[0,2,4].includes(status)?status:null);
        assert.equal(evidence.chars,13);
        assert.doesNotMatch(JSON.stringify(evidence),/private-value|Core|R1/);
        evidence.stage="changed";
        assert.equal(api.evidence().stage,"RESPONSE");
        assert.equal(calls.length,1);
    }
    for (const change of [
        d=>d.getObjectUuid=()=>"replacement",
        d=>{const line=d.getIpcTerminalLine();d.getIpcTerminalLine=()=>({...line,
            getOwnerDevice:()=>({...d,getObjectUuid:()=>"replacement"})});},
        d=>d.mode="user",d=>d.suffix=">",d=>d.input="pending",d=>d.host="Wrong",
        d=>d.boot=true,d=>d.getPower=()=>false,d=>d.getName=()=>"foreign",
        d=>d.getModel=()=>"2911",d=>d.getType=()=>"0",d=>d.getEnableSecret=()=>"set",
        d=>d.getStartupFile=undefined,d=>d.getConsoleLine=()=>({
            getOwnerDevice:()=>d,getCommandInput:()=>"pending"}),
        d=>{const line=d.getIpcTerminalLine();d.getIpcTerminalLine=()=>({...line,getOutput:()=>"[confirm]"});}
    ]) {
        for (const before of [true,false]) {
            const {d,calls,api}=fixture();
            if (before) change(d);
            else d.response=()=>{change(d);return [0,ok];};
            assert.throws(()=>api.write(0),/PERSISTENCE_/);
            assert.throws(()=>api.write(0),/PERSISTENCE_BLOCKED/);
            assert.equal(calls.length,before?0:1);
            assert.equal(api.evidence().stage,before?"PREFLIGHT":"POSTCHECK");
        }
    }
    const body="!\nversion 15.1\nhostname R1\n!\nend";
    for (const text of [body, body.replace(/\n/g,"\r\n"), "hostname R1\nend",
        "show startup-config\n"+body+"\nR1#","R1#show startup-config\n"+body+"\nR1#",
        "Using 200 bytes\n"+body,
        "Using 200 out of 400 bytes, uncompressed size = 700 bytes\n"+body,
        "Using 200 bytes out of 400 bytes\n"+body, "Using 200 out of 400 bytes\n"+body+"\nR1#"]) {
        const {api,d,calls}=fixture("reopen");
        d.startup=()=>[0,text];
        assert.equal(api.read(0).result.actions[0].state,"MATCH");
        assert.throws(()=>api.write(0),/PERSISTENCE_READ_ONLY/);
        assert.deepEqual(calls,[["show startup-config","enable"]]);
    }
    for (const reply of [null,["0",body],[2,body],[0,""],[0,{}], ...[
        "hostname R1","hostname R1\n--More--\nend", "hostname R1\nend\nend",
        "show startup-config\n"+body, "show running-config\n"+body, "Current configuration : 123 bytes\n"+body,
        "Using 200\n"+body, "Using 200 bytes extra\n"+body,
        "Using 200 out of 199 bytes, uncompressed size = 700 bytes\n"+body,
        "Using 0 bytes\n"+body, "Using 200 bytes\nUsing 200 bytes\n"+body,
        "Using 200 out of 400 bytes, uncompressed size = 0 bytes\n"+body,
        "Using 500 out of 400 bytes\n"+body,"!\nend",body+"\nOther#",body+"\nprivate-value",
        "!\n% Invalid input\n"+body,"[confirm]\n"+body,"\x1b"+body,
        "!\n"+"x".repeat(4097)+"\n"+body,"\n".repeat(8193)+body,"!".repeat(262145)
    ].map(text=>[0,text])]) {
        const {d,api,calls}=fixture("reopen");
        d.startup=()=>reply;
        const result=api.read(0).result;
        assert.equal(result.code,"UNOBSERVABLE");
        assert.equal(result.verified,false);
        assert.equal(result.actions,undefined);
        assert.doesNotMatch(JSON.stringify(result),/R1|private-value|hostname R1|--More--/);
        assert.throws(()=>api.read(0),/PERSISTENCE_BLOCKED/);
        assert.deepEqual(calls,[["show startup-config","enable"]]);
    }
    for (const mode of ["target","changed","during-error","foreign","duplicate","native"]) {
        const {d,api,calls}=fixture("reopen");
        if (mode==="target") d.host="Other";
        d.startup=()=>{
            if (mode==="native") throw Error("private-value");
            if (mode==="foreign") return [0,"hostname Other\nend"];
            if (mode==="duplicate") return [0,"hostname R1\nhostname R1\nend"];
            d.getObjectUuid=()=>"{00000002-0000-0000-0000-000000000002}";
            return [0,mode==="during-error"?"--More--":body];
        };
        assert.throws(()=>api.read(0),/PERSISTENCE_DEVICE|PERSISTENCE_UNCERTAIN|IOS_HOST_CHANGED/);
        assert.throws(()=>api.read(0),/PERSISTENCE_BLOCKED/);
        assert.equal(calls.length,mode==="target"?0:1);
    }
    for (const mode of ["reopen","pending","changed","read-first","index","exception","plan","role"]) {
        const {api,plan,d,calls,env}=fixture(mode==="reopen"?"reopen":"deploy",mode!=="pending");
        if (mode==="changed") plan.actions[0].commands[0]="hostname Wrong";
        if (mode==="plan") ctx.CM_PLAN={...plan};
        if (mode==="exception") d.response=()=>{throw Error("sensitive CLI text");};
        if (mode==="role") assert.throws(()=>attach(plan,env,"write"),/PERSISTENCE_PROFILE/);
        else if (mode==="read-first") assert.throws(()=>api.read(0),/PERSISTENCE_ORDER/);
        else assert.throws(()=>api.write(mode==="index"?"0":0),/PERSISTENCE_/);
        assert.equal(calls.length,mode==="exception"?1:0);
        if (mode==="exception") assert.deepEqual(JSON.parse(JSON.stringify(api.evidence())),
            {operation:"WRITE",stage:"CALL"});
    }
    console.log("closed persistence checks passed");
};
