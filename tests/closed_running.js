// Adversarial and canonical cases against one synthetic EXEC response per host.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const vmContext = vm.createContext({}, {codeGeneration:{strings:false, wasm:false}});
for (const file of ["running", "configuration"]) {
    vm.runInContext(fs.readFileSync("EXTENSION/deployment/" + file + ".js", "utf8"), vmContext);
}
const match = (lines, commands, kind = "sample") => {
    const result = vmContext.cmClosedRunning(lines.join("\r\n"), "Core",
        [{id:"target", kind, commands}], (ok, code) => { if (!ok) throw Error(code); });
    assert.equal(result.verified,false);
    assert.equal(result.actions[0].verified,false);
    assert.doesNotMatch(JSON.stringify(result),/secret-value|172\.16|0200\.|Core|Ethernet/);
    return JSON.parse(JSON.stringify(result.actions[0]));
};
function compare(actual, expected, kind) {
    return match(["Building configuration...", "!", "description secret-value", ...actual,
        "!", "end", "Core#"], expected, kind);
}
const port = "interface FastEthernet0/1";
const trunk = [port, "switchport mode trunk", "switchport trunk allowed vlan 10,11,12,20", "exit"];
const entrance = [port, " switchport mode trunk"];
const allowed = " switchport trunk allowed vlan ";
const formatted = compare([...entrance, allowed + "20,10-12"], trunk);
assert.equal(formatted.state,"MATCH");
assert.equal(formatted.code,"PARTIAL"); // Equivalent values, different lexical form.
for (const [v,state] of [
    ["10-12,20,21","DRIFT"], ["10-12","DRIFT"], ["20,10-12,10","AMBIGUOUS"],
    ["10,11,12,20,","AMBIGUOUS"], ["1-4095","AMBIGUOUS"], ["add 10-12,20","AMBIGUOUS"]
]) assert.equal(compare([...entrance,allowed+v],trunk).state,state);
for (const extra of [" switchport mode access", " switchport mode trunk",
    " no switchport mode trunk", " no switchport", "!", "   switchport mode trunk"]) {
    const dup = compare([...entrance, allowed+"10-12,20",extra,...(extra==="!"?[port]:[])],trunk);
    assert.equal(dup.state,"AMBIGUOUS");
}
const access = [port, "switchport mode access", "switchport access vlan 10", "exit"];
const wrong = compare([port," switchport mode access","!","interface FastEthernet0/10",
    " switchport access vlan 10"], access);
assert.equal(wrong.state,"PARTIAL");
assert.deepEqual(wrong.missing,["switchport_access_vlan"]);
assert.equal(compare(["vlan 10"," name Sales"],["vlan 10","name sales","exit"]).state,"DRIFT");
const stp = ["spanning-tree mode pvst", "spanning-tree vlan 10 priority 24576",
    "spanning-tree vlan 20 priority 24576"];
assert.equal(compare([stp[0],"spanning-tree vlan 20,10 priority 24576"],stp).state,"MATCH");
assert.equal(compare([...stp,"spanning-tree vlan 20 priority 28672"],stp).state,"AMBIGUOUS");
const parent = "interface FastEthernet0/0";
const sub = [parent, "no shutdown", "exit", parent+".10", "encapsulation dot1Q 10",
    "ip address 172.16.10.1 255.255.255.0", "exit"];
const body = [parent+".10", " encapsulation dot1q 10", " "+sub[5]];
assert.deepEqual(compare([parent,...body],sub).missing,["shutdown"]);
assert.equal(compare([parent," shutdown",...body],sub).state,"DRIFT");
assert.equal(compare([parent," no shutdown",...body],sub).state,"MATCH");
assert.deepEqual(compare([parent," no shutdown",body[0],body[1]+" native",body[2]],sub).different,
    ["encapsulation"]);
const dhcp = ["ip dhcp excluded-address 172.16.10.1","ip dhcp pool SALES",
    "network 172.16.10.0 255.255.255.0","default-router 172.16.10.1","exit"];
const pool = [...dhcp.slice(0,2)," "+dhcp[2]," "+dhcp[3]];
assert.equal(compare(["ip dhcp excluded-address 172.16.20.1",...pool],dhcp).state,"MATCH");
assert.equal(compare([dhcp[0]+" 172.16.10.3",...pool.slice(1)],dhcp).state,"DRIFT");
assert.equal(compare([dhcp[0],"ip dhcp pool sales",...pool.slice(2)],dhcp).state,"PARTIAL");
assert.equal(compare([...pool,"ip dhcp pool OTHER"," option 150 ip 172.16.10.1"],
    [dhcp[1],"option 150 ip 172.16.10.1","exit"]).state,"PARTIAL");
const rip = ["router rip","version 2","no auto-summary","network 10.0.0.0",
    "network 172.16.0.0","passive-interface FastEthernet0/0.10","exit"];
const router = [rip[0],...rip.slice(1,-1).reverse().map(x=>" "+x)];
assert.equal(compare(router,rip).state,"MATCH");
assert.equal(compare([...router," network 192.168.1.0"],rip).state,"DRIFT");
assert.equal(compare([...router," passive-interface default"],rip).state,"DRIFT");
assert.equal(compare([...router," network 10.0.0.0"],rip).state,"AMBIGUOUS");
const bind = ["ephone 1","mac-address 0200.0000.00ab","type 7960","button 1:1","exit"];
const phone = ["ephone 1"," mac-address 02:00:00:00:00:AB"," type 7960"];
assert.equal(compare([...phone," button 1:1"],bind).state,"MATCH");
assert.equal(compare([...phone," button 1:2"],bind).state,"DRIFT");
assert.equal(compare([...phone,"ephone 11"," button 1:1"],bind).state,"PARTIAL");
assert.equal(compare(["ephone-dn 1"," number 3001","ephone-dn 11"," number 3002"],
    ["ephone-dn 1","number 3002","exit"]).state,"DRIFT");
assert.equal(compare(["telephony-service"," create cnf-files"],
    ["telephony-service","create cnf-files","exit"],"generate_phone_configuration_files").state,
    "UNOBSERVABLE");
assert.equal(match(["Core#show running-config","hostname Core","end","Core#"],
    ["hostname Core"]).state,"MATCH");
for (const input of [["hostname Wrong","end"],["hostname Core"],["end","end"],["end","Wrong#"],["end","Core#","Core#"],
    ["banner motd ^","hostname Core","^","end"],["hostname Core","--More--","end"],
    ["hostname Core","\x1b[0m","end"],["hostname Core"," end"]]) {
    assert.throws(()=>match(input,["hostname Core"]),/IOS_/);
}

// Build a complete synthetic snapshot by merging section bodies from the
// released compiler. The handwritten negatives above are independent of it.
function compiled(plan) {
    const device = new Map(), tables = new Map(), queries = [];
    for (const [i,d] of plan.devices.entries()) {
        const mac = "0200.0000."+(i+1).toString(16).padStart(4,"0");
        const obj = {
            getName:()=>d.name, getType:()=>d.type, getModel:()=>d.model,
            getPower:()=>true, isBooting:()=>false, getHostName:()=>d.name,
            getEnableSecret:()=>"", getEnablePassword:()=>"",
            getConsoleLine:()=>({getOwnerDevice:()=>obj, getCommandInput:()=>""}),
            getIpcTerminalLine:()=>({getOwnerDevice:()=>obj,getCommandInput:()=>"",
                getMode:()=>"enable",getPrompt:()=>d.name+"#"}),
            getPort:label=>({getName:()=>label,getOwnerDevice:()=>obj,
                getMacAddress:()=>label==="Vlan1"?mac:"0200.0001"+mac.slice(9)}),
            getPortAt:n=>obj.getPort(["Vlan1","Switch","PC"][n]),
            enterCommand(cmd,mode) {
                assert.equal(cmd,"show running-config");
                assert.equal(mode,"enable");
                assert.ok(!queries.includes(d.name));
                queries.push(d.name);
                const lines = [];
                for (const [s,body] of tables.get(d.name)) {
                    if (s) lines.push("!",s);
                    lines.push(...body.map(c=>(s?" ":"")+c));
                }
                return [0,[...lines,"end",d.name+"#"].join("\n")];
            }
        };
        device.set(d.name,obj);
    }
    const ipc={network:()=>({getDevice:name=>device.get(name)})};
    const reader=vmContext.cmClosedConfiguration(ipc,plan);
    const targets=new Map();
    for (const a of reader.steps()) {
        if (!a.commands.length) continue;
        targets.set(a.id,a);
        if (!tables.has(a.name)) tables.set(a.name,new Map([["",[]]]));
        const table=tables.get(a.name);
        let scope="";
        for (let c of a.commands) {
            if (c==="exit") { scope=""; continue; }
            if (/^(interface |vlan |ip dhcp pool |router rip$|dial-peer voice |telephony-service$|ephone(-dn)? )/.test(c)) {
                scope=c;
                if (!table.has(c)) table.set(c,[]);
                continue;
            }
            if (a.phone) c=c.replace("{{PHONE_MAC}}",device.get(a.phone).getPort("Vlan1").getMacAddress());
            // IOS prints a repeated setting once.
            if (c!=="create cnf-files" && !table.get(scope).includes(c)) table.get(scope).push(c);
        }
    }
    const counts={};
    for (const name of tables.keys()) {
        const report=reader.running(name);
        assert.doesNotMatch(JSON.stringify(report),/mac-address |0200\.0000|hostname |IP address/i);
        for (const row of report.actions) {
            const target=targets.get(row.id);
            assert.equal(target.name,name);
            assert.equal(row.state,target.kind==="generate_phone_configuration_files"?"UNOBSERVABLE":"MATCH",
                JSON.stringify([row,target.kind]));
            counts[row.state]=(counts[row.state]||0)+1;
            targets.delete(row.id);
        }
    }
    assert.equal(targets.size,0);
    assert.equal(queries.length,reader.status().queries);
    assert.equal(reader.status().submitted,0);
    return {counts,queries:queries.length};
}
console.log(process.argv.includes("--compiled") ?
    JSON.stringify(compiled(JSON.parse(fs.readFileSync(0,"utf8")))) : "closed running checks passed");

{
    const commands=["dial-peer voice 300 voip", "destination-pattern 30..",
        "session target ipv4:172.16.20.1", "exit"];
    const lines=[commands[0], " "+commands[1], " "+commands[2]];
    const check=rows=>compare(rows,commands,"remote_dial_peer");
    assert.equal(check(lines).state,"MATCH");
    assert.equal(check([...lines,lines[2]]).state,"AMBIGUOUS");
    assert.equal(check([...lines,commands[0]]).state,"AMBIGUOUS");
    assert.equal(check([lines[0],lines[1]," session target ipv4:172.17.20.1"]).state,"DRIFT");
    assert.equal(check([lines[0],lines[1],"dial-peer voice 400 voip",lines[2]]).state,"PARTIAL");
}
