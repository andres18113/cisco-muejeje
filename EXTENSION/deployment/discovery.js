// One CDP restart on each voice switch of an owned full deployment, between
// the settle-before window and the first control action. It is withheld unless
// every handset still lacks Vlan20 and every reading below is available.
// Counts only. They never prove registration, forwarding or a repaired cause.
function cmClosedDiscovery(ipc, plan, owns, config) {
    var models = {}, phones = [], groups = {}, names = {};
    function check(ok, code) {
        if (!ok) throw new Error(code);
    }
    check(plan.profile === "full" && typeof owns === "function", "DISCOVERY_PLAN");
    plan.devices.forEach(function (d) {
        models["@" + d.name] = d.model;
        if (d.model === "7960") phones.push(d.name);
    });
    var uplinks = {};
    plan.links.forEach(function (e) {
        if (models["@" + e.a] === "7960" && e.pa === "Switch") uplinks[e.b + "|" + e.pb] = e.a;
        if (models["@" + e.b] === "7960" && e.pb === "Switch") uplinks[e.a + "|" + e.pa] = e.b;
    });
    // Tie each signalled switch port to the one phone cabled to it.
    plan.voice_signals.forEach(function (signal) {
        var phone = uplinks[signal.name + "|" + signal.commands[0].slice(10)];
        check(phone && !names["@" + phone], "DISCOVERY_PLAN");
        names["@" + phone] = true;
        if (!groups["@" + signal.name]) groups["@" + signal.name] = [];
        groups["@" + signal.name].push({phone:phone, signal:signal});
    });
    check(phones.length === 69 && Object.keys(names).length === 69 &&
        plan.cdp_refresh.length === 8 && Object.keys(groups).length === 8 &&
        plan.cdp_refresh.every(function (row) { return groups["@" + row.name]; }), "DISCOVERY_PLAN");

    function owned(name, d) {
        check(d && owns(name, d) === true && d.getModel() === models["@" + name],
            "DISCOVERY_OWNER_CHANGED");
        return d;
    }
    // A missing process or getter reads as null, which withholds the restart.
    function neighbors(name, d) {
        var count = null;
        try {
            var p = d.getProcess("CdpProcess");
            if (p && p.getOwnerDevice().getObjectUuid() === d.getObjectUuid()) {
                count = p.getNeighborTable().getNeighborTableCount();
            }
        } catch (ignored) { count = null; }
        owned(name, ipc.network().getDevice(name));
        return typeof count === "number" && count % 1 === 0 && count >= 0 && count <= 1024 ? count : null;
    }
    function survey(rows) {
        var view = {phones:rows.length, vlan20:0, neighbors:0, unread:0, ports:0};
        rows.forEach(function (row) {
            var d = owned(row.phone, ipc.network().getDevice(row.phone));
            var n = d.getPortCount(), uplink = 0, voice = 0;
            check(typeof n === "number" && n % 1 === 0 && n > 0 && n <= 32, "DISCOVERY_PORTS");
            for (var i = 0; i < n; i++) {
                var p = d.getPortAt(i), label = p.getName();
                owned(row.phone, p.getOwnerDevice());
                if (label === "Switch") uplink++;
                if (label === "Vlan20") voice++;
            }
            check(uplink === 1 && voice <= 1 && d.getPortCount() === n, "DISCOVERY_PORTS");
            var seen = neighbors(row.phone, d);
            view.vlan20 += voice;
            if (seen === null) view.unread++;
            else if (seen) view.neighbors++;
            // Access mode, data VLAN 10 and voice VLAN 20, read from the port.
            var port = config.observe(row.signal);
            if (port.code === "MATCH" && port.up === true && port.protocol === true) view.ports++;
        });
        view.ready = view.vlan20 === 0 && view.neighbors === 0 && view.unread === 0 &&
            view.ports === view.phones;
        return view;
    }
    return {
        // The whole deployment decides once, before the first command.
        gate: function () {
            var all = [];
            plan.cdp_refresh.forEach(function (row) { all = all.concat(groups["@" + row.name]); });
            return survey(all);
        },
        // Later switches answer only for their own phones, because an earlier
        // restart may already have brought up voice interfaces elsewhere.
        local: function (row) {
            var view = survey(groups["@" + row.name]);
            var d = owned(row.name, ipc.network().getDevice(row.name));
            // The total includes other switches and routers, so it never decides.
            view.total = neighbors(row.name, d);
            return view;
        }
    };
}
