// Simulator only. Cisco help IpcAPI/class_pc.html, class_terminal_line.html,
// scriptModules_scriptEngine.htm. Poll only the new text appended on each simulated PC.
function cmClosedTraffic(a, r) {
    var sites = ["Router0", "Router3", "Router4"], nodes = [], active = null;
    var paths = [[0,1],[1,0],[0,2],[2,0],[1,2],[2,1],[2,3]], next = 0;
    // Both rounds are scheduled before observing any reply.
    var perRound = paths.length;
    paths = paths.concat(paths);
    function guard() {
        cmRequire(a.run === r && r.role === "deploy" && CM_PLAN.profile === "full" &&
            r.filename && r.filename === r.target && r.step === "traffic" &&
            r.context === cmClosedContext(r.target), "TRAFFIC_CONTEXT");
        cmClosedLease(a, r);
    }
    function owned(n, d) {
        cmRequire(d && r.physical.owns(n.action.name, d) === true &&
            (n.printer ? d.getModel() === "Printer-PT" && d.getType() === 10 :
                d.getModel() === "PC-PT" && d.getType() === 8), "TRAFFIC_OWNER");
    }
    function read(n, pending) {
        var x = n.action, d = ipc.network().getDevice(x.name);
        owned(n, d);
        var p = d.getPort("FastEthernet0");
        owned(n, p.getOwnerDevice());
        var ip = String(p.getIpAddress());
        cmRequire(p.getName() === x.port && p.isDhcpClientOn() === !n.printer && (!n.printer || ip === x.address) &&
            String(p.getSubnetMask()) === "255.255.255.0" &&
            /^(10\.|172\.(1[6-9]|2\d|3[01])\.|192\.168\.)/.test(ip) &&
            /^\d{1,3}(\.\d{1,3}){3}$/.test(ip) && ip.split(".").every(function (v) {
                return +v < 256 && String(+v) === v;
            }) && ip.slice(0, ip.lastIndexOf(".") + 1) === x.gateway.slice(0, -1) &&
            +ip.split(".")[3] > 1 && +ip.split(".")[3] < 255 &&
            r.trafficAddresses && r.trafficAddresses["@" + ip] === x.id &&
            (!n.ip || n.ip === ip), "TRAFFIC_ADDRESS");
        n.ip = ip;
        if (!pending && typeof cmTrafficArp === "function") {
            var mac = cmRadioMac(p.getMacAddress());
            cmRequire(mac && !/^0+$/.test(mac) && !(parseInt(mac.slice(0,2),16) & 1) &&
                (!n.mac || n.mac === mac), "TRAFFIC_MAC");
            n.mac = mac;
        }
        if (n.printer) return;
        var t = d.getCommandPrompt();
        owned(n, t.getOwnerDevice());
        var id = t.getObjectUuid();
        cmRequire(typeof id === "string" && /^\{[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\}$/i.test(id) &&
            /[1-9a-f]/i.test(id) && (!n.id || n.id === id) &&
            typeof t.getOutput === "function", "TRAFFIC_TERMINAL");
        n.id = id;
        var text = String(t.getOutput()).replace(/\r/g,"");
        cmRequire(text.length <= 16384 && !/--More--|[\x00-\x08\x0b-\x1f]/.test(text),
            "TRAFFIC_HISTORY");
        if (!pending) cmRequire(/(?:^|\n)C:\\>$/.test(text) &&
            (!n.history || n.history === text), "TRAFFIC_BUSY");
        n.history = text;
        return t;
    }
    guard();
    cmRequire(r.physical.custody() === true, "TRAFFIC_CUSTODY");
    sites.forEach(function (site) {
        var x = CM_PLAN.actions.filter(function (row) {
            return row.kind === "set_endpoint_dhcp" && row.port === "FastEthernet0" &&
                row.prefix === 24 && /\.1$/.test(row.gateway) &&
                CM_PLAN.devices.some(function (d) { return d.name === row.name && d.model === "PC-PT"; }) &&
                CM_PLAN.verification.l3.some(function (l) {
                    return l.name === site && l.address === row.gateway &&
                        l.port === "FastEthernet0/0.10" && l.mask === "255.255.255.0";
                });
        })[0];
        cmRequire(x, "TRAFFIC_PLAN");
        var n = {action:x}, t = read(n);
        cmRequire(nodes.every(function (v) {
            return v.id !== n.id && v.action.name !== x.name && v.action.gateway !== x.gateway;
        }), "TRAFFIC_DUPLICATE");
        nodes.push(n);
    });
    // The first printer on Router4's CCTV VLAN is a destination only.
    var printer = CM_PLAN.actions.filter(function (row) {
        return row.kind === "set_endpoint_static" && row.port === "FastEthernet0" &&
            row.mask === "255.255.255.0" &&
            CM_PLAN.devices.some(function (d) { return d.name === row.name && d.model === "Printer-PT"; }) &&
            CM_PLAN.verification.l3.some(function (l) {
                return l.name === "Router4" && l.address === row.gateway &&
                    l.port === "FastEthernet0/0.30" && l.mask === row.mask;
            });
    })[0];
    cmRequire(printer && printer.gateway !== nodes[2].action.gateway, "TRAFFIC_PLAN");
    nodes.push({action:printer, printer:true});
    read(nodes[3]);
    function simTime() {
        var sim = ipc.simulation(), stamp = sim.getCurrentSimTime();
        cmRequire(sim.isSimulationMode() === false && typeof stamp === "number" &&
            stamp >= 0 && stamp % 1 === 0 && stamp < 9007199254740992, "TRAFFIC_CLOCK");
        return stamp;
    }
    function incomplete(code, elapsed) {
        guard();
        cmClosedRecord(a, "traffic-incomplete", {index:next, code:code,
            echoes:active.echoes || "", elapsed_ms:elapsed, verified:false});
        throw new Error(code);
    }
    function replies(q) {
        var lines = q.text.replace(/\r/g, "").split("\n").map(function (s) {
            return s.trim();
        }).filter(Boolean);
        if (lines.shift() !== q.command) return false;
        if (lines.shift() !== "Pinging " + q.to.ip + " with 32 bytes of data:") return false;
        var good = 0, echoes = "";
        for (var i = 0; i < 4; ++i) {
            if (lines[0] === "Request timed out.") { lines.shift(); echoes += "0"; q.echoes = echoes; continue; }
            var m = /^Reply from ([\d.]+): bytes=32 time[=<]\d+ms TTL=(\d{1,3})$/.exec(lines.shift());
            if (!m || m[1] !== q.to.ip || +m[2] < 1 || +m[2] > 255) return false;
            ++good; echoes += "1"; q.echoes = echoes;
        }
        if (lines.shift() !== "Ping statistics for " + q.to.ip + ":") return false;
        var lost = 4 - good;
        var counts = "Packets: Sent = 4, Received = " + good +
            ", Lost = " + lost + " (" + lost * 25 + "% loss)";
        if (lines[0] !== counts && lines[0] !== counts + ",") return false;
        lines.shift();
        if (lines[0] === "Approximate round trip times in milli-seconds:") {
            lines.shift();
            if (!/^Minimum = \d+ms, Maximum = \d+ms, Average = \d+ms$/.test(lines.shift())) return false;
        }
        return lines.length === 1 && lines[0] === "C:\\>" ? good : false;
    }
    return function () {
        guard();
        cmRequire(next < paths.length, "TRAFFIC_DONE");
        if (!active) {
            var from = nodes[paths[next][0]], to = nodes[paths[next][1]];
            var label = {round:next < perRound ? 1 : 2, source:from.action.id, destination:to.action.id};
            cmClosedRecord(a, "traffic-intent-" + next, label);
            cmRequire(r.physical.custody() === true, "TRAFFIC_CUSTODY");
            read(to);
            if (typeof cmTrafficArp === "function") cmTrafficArp(a, r, next, "before", to, guard, read);
            var t = read(from);
            guard();
            active = {from:from, to:to, command:"ping " + to.ip, text:"",
                label:label, at:Date.now(), sim:simTime(), before:from.history};
            t.enterCommand(active.command);
            return false;
        }
        var elapsed = Date.now() - active.at;
        var simulated = simTime() - active.sim;
        cmRequire(elapsed >= 0 && simulated >= 0, "TRAFFIC_CLOCK");
        if (elapsed >= 180000 || simulated >= 45000) {
            replies(active);
            incomplete("TRAFFIC_TIMEOUT", elapsed);
        }
        read(active.from, true);
        var after = active.from.history;
        cmRequire(after.indexOf(active.before) === 0, "TRAFFIC_STALE");
        active.text = after.slice(active.before.length);
        if (after === active.before || !/\nC:\\>$/.test(after)) return false;
        read(active.to);
        guard();
        var count = replies(active);
        if (count === false) incomplete("TRAFFIC_UNCONFIRMED", elapsed);
        cmClosedRecord(a, "traffic-" + next, {source:active.label.source,
            destination:active.label.destination, sent:4, replies:count,
            round:active.label.round, echoes:active.echoes, start_ms:active.at, end_ms:active.at+elapsed, sim_ms:simulated,
            code:count === 4 ? "ICMP_ECHO" : "ICMP_LOSS"});
        if (typeof cmTrafficArp === "function") cmTrafficArp(a, r, next, "after", active.to, guard, read);
        active = null;
        return ++next === paths.length;
    };
}
