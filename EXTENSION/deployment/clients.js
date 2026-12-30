// Start wired DHCP clients one at a time in simulated time. Packet Tracer has
// leased one address to two clients whose requests overlapped. A real-time
// pause does not separate them when the simulator runs slowly. Getters only.
// Nothing here enables, renews or repeats a client. Only the pending client is
// read. The later address windows read all of them again.
function cmClosedClients(ipc, plan, owns) {
    var models = {}, clients = {}, behind = {}, used = {}, proven = {}, done = {}, held = 0;
    var active = null, quiet = null, late = null, busy = false, failed = false, fault;
    function check(ok, code) {
        if (!ok) {
            fault = new Error(code);
            throw fault;
        }
    }
    check(plan.profile === "full" && typeof owns === "function", "CLIENT_PLAN");
    plan.devices.forEach(function (d) { models["@" + d.name] = d.model; });
    plan.links.forEach(function (e) {
        if (models["@" + e.a] === "7960" && e.pa === "PC") behind["@" + e.b] = true;
        if (models["@" + e.b] === "7960" && e.pb === "PC") behind["@" + e.a] = true;
    });
    plan.actions.forEach(function (a) {
        if (a.kind !== "set_endpoint_dhcp") return;
        check(!clients["@" + a.id] && a.port === "FastEthernet0" && a.prefix === 24 &&
            a.network === a.gateway.slice(0, -1) + "0", "CLIENT_PLAN");
        clients["@" + a.id] = a;
    });
    check(Object.keys(clients).length === 107 && Object.keys(behind).length === 2, "CLIENT_PLAN");

    function guarded(work, now) {
        check(!busy && !failed, "CLIENT_BLOCKED");
        busy = true;
        try {
            check(typeof now === "number" && now >= 0 && now % 1 === 0, "CLIENT_CLOCK");
            return work(now);
        } catch (error) {
            failed = true;
            if (error && error === fault) throw error;
            throw new Error("CLIENT_IPC");
        } finally { busy = false; }
    }
    function simulated() {
        var sim = ipc.simulation(), value = sim.getCurrentSimTime();
        check(sim.isSimulationMode() === false && typeof value === "number" &&
            value >= 0 && value < 9007199254740992 && value % 1 === 0, "CLIENT_CLOCK");
        return value;
    }
    function owned(a, d) {
        check(d && owns(a.name, d) === true && d.getModel() === models["@" + a.name],
            "CLIENT_OWNER_CHANGED");
    }
    function address(a) {
        var d = ipc.network().getDevice(a.name);
        owned(a, d);
        var p = d.getPort(a.port);
        check(p && p.getName() === a.port, "CLIENT_PORT");
        owned(a, p.getOwnerDevice());
        check(p.isDhcpClientOn() === true, "CLIENT_MODE");
        var ip = String(p.getIpAddress());
        check(ip === "" || (/^\d{1,3}(\.\d{1,3}){3}$/.test(ip) && ip.split(".").every(function (n) {
            return String(+n) === n && +n <= 255;
        })), "CLIENT_ADDRESS");
        return ip === "0.0.0.0" ? "" : ip;
    }
    // Two forward delays plus margin on the simulator clock, without a new
    // reading of any interface. After six real minutes the two forward delays
    // are enough, since the first client of each network must still get a lease.
    function ready(now) {
        var clock = simulated();
        if (!quiet) quiet = {real:now, sim:clock};
        check(clock >= quiet.sim && now >= quiet.real, "CLIENT_CLOCK");
        var waited = clock - quiet.sim, elapsed = now - quiet.real;
        if (waited < 50000 && elapsed < 360000) return null;
        check(waited >= 30000, "CLIENT_CLOCK_SLOW");
        return {code:waited < 50000 ? "TIMEOUT" : "NETWORK_QUIET", verified:false,
            sim_ms:waited, elapsed_ms:elapsed};
    }
    function started(now, a) {
        check(quiet && !active && clients["@" + a.id] === a && !done["@" + a.id], "CLIENT_ORDER");
        active = {action:a, real:now, sim:simulated(), polls:0, ip:"", seen:0};
        if (behind["@" + a.name] && !late) late = {real:now, sim:active.sim};
    }
    function poll(now) {
        check(active, "CLIENT_ORDER");
        var a = active.action, clock = simulated(), ip = address(a), code = "";
        check(clock >= active.sim && now >= active.real, "CLIENT_CLOCK");
        active.polls++;
        if (/^169\.254\./.test(ip)) code = "NO_LEASE";
        else if (ip) {
            var host = Number(ip.split(".")[3]);
            check(ip.slice(0, ip.lastIndexOf(".") + 1) === a.gateway.slice(0, -1) &&
                host > 1 && host < 255, "CLIENT_LEASE_INVALID");
            check(!used["@" + ip], "CLIENT_LEASE_DUPLICATE");
            // The same lease must be seen again half a simulated second later.
            if (ip !== active.ip) {
                active.ip = ip;
                active.seen = clock;
            } else if (clock - active.seen >= 500) code = "LEASED";
        } else active.ip = "";
        if (!code && behind["@" + a.name]) {
            // The two clients behind phones share one allowance for their new
            // cables. A pending one is left to the next address window.
            if (clock - late.sim < 40000 && now - late.real < 200000) return null;
            code = "PENDING";
        }
        if (!code) {
            check(clock - active.sim < 60000, "CLIENT_UNSETTLED");
            check(now - quiet.real < 900000, "CLIENT_BUDGET");
            return null;
        }
        // The first client of each network proves the path for the others.
        check(code === "LEASED" || proven["@" + a.network], "CLIENT_PATH");
        if (code === "LEASED") {
            used["@" + ip] = proven["@" + a.network] = true;
            held++;
        }
        done["@" + a.id] = true;
        var result = {id:a.id, code:code, verified:false, sim_ms:clock - active.sim,
            elapsed_ms:now - active.real, polls:active.polls, held:held};
        active = null;
        return result;
    }
    return {
        ready: function (now) { return guarded(ready, now); },
        started: function (now, a) { return guarded(function (t) { started(t, a); }, now); },
        poll: function (now) { return guarded(poll, now); }
    };
}
