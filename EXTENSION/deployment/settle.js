// One advisory observation window in an owned full deployment. Never use
// these counts as proof of leases, forwarding, power, or registration.
function cmClosedSettle(ipc, plan, owns, wiredOnly, shortWindow, endMissing, finalWindow) {
    var models = {}, phones = {}, gateways = {}, targets = [], seen = {};
    var started = null, previous = null, next = null, first = null, last = null;
    var samples = 0, busy = false, done = false, fault, missing = [];
    var candidate = null, addresses = null, collisions = [];
    var clockLost = false, previousSim = 0;
    function check(ok, code) {
        if (!ok) {
            fault = new Error(code);
            throw fault;
        }
    }
    function valid(ip) {
        return typeof ip === "string" && /^\d{1,3}(\.\d{1,3}){3}$/.test(ip) &&
            ip.split(".").every(function (n) { return String(+n) === n && +n <= 255; });
    }
    function target(name, gateway, voice) {
        var model = models["@" + name];
        check(!seen["@" + name] && valid(gateway) && /\.1$/.test(gateway) &&
            (voice ? model === "7960" : model === "PC-PT" || model === "Laptop-PT"), "SETTLE_PLAN");
        seen["@" + name] = true;
        targets.push({name:name, model:model, voice:voice, prefix:gateway.slice(0, -1)});
    }
    check(plan.profile === "full" && typeof owns === "function" &&
        !(wiredOnly && endMissing) && !(finalWindow && (wiredOnly || shortWindow || endMissing)), "SETTLE_PLAN");
    plan.devices.forEach(function (d) {
        check(!models["@" + d.name], "SETTLE_PLAN");
        models["@" + d.name] = d.model;
    });
    plan.verification.l3.forEach(function (entry) {
        if (entry.port !== "FastEthernet0/0.20") return;
        check(!gateways["@" + entry.name] && models["@" + entry.name] === "2811" &&
            entry.mask === "255.255.255.0", "SETTLE_PLAN");
        gateways["@" + entry.name] = entry.address;
    });
    plan.actions.forEach(function (a) {
        if (a.kind === "bind_phone_to_extension") {
            check(!phones["@" + a.phone] && a.phone_port === "Switch", "SETTLE_PLAN");
            phones["@" + a.phone] = a;
        }
    });
    plan.verification.extensions.forEach(function (b) {
        var a = phones["@" + b.phone];
        check(a && a.name === b.name && a.directory_index === b.directory_index &&
            a.extension === b.extension, "SETTLE_PLAN");
        target(b.phone, gateways["@" + b.name], true);
    });
    check(targets.length === 69 && Object.keys(phones).length === 69 &&
        Object.keys(gateways).length === 3, "SETTLE_PLAN");
    plan.actions.forEach(function (a) {
        if (a.kind !== "set_endpoint_dhcp") return;
        check(a.port === "FastEthernet0" && a.prefix === 24 && a.mask === "255.255.255.0" &&
            valid(a.network) && a.network === a.gateway.slice(0, -1) + "0", "SETTLE_PLAN");
        target(a.name, a.gateway, false);
    });
    check(targets.length === 176, "SETTLE_PLAN");
    // Clients behind a phone start after the phone cables. The first window
    // precedes both, so it cannot include them.
    var held = {}, cables = 0;
    plan.links.forEach(function (e) {
        var client = models["@" + e.a] === "7960" && e.pa === "PC" ? e.b :
            models["@" + e.b] === "7960" && e.pb === "PC" ? e.a : null;
        if (client !== null) {
            held["@" + client] = true;
            cables++;
        }
    });
    check(cables === 2, "SETTLE_PLAN");
    if (wiredOnly) {
        targets = targets.filter(function (t) { return t.voice || !held["@" + t.name]; });
        check(targets.length === 174, "SETTLE_PLAN");
    }
    var wired = wiredOnly ? 105 : 107;

    function owned(t, d) {
        check(d && owns(t.name, d) === true && d.getModel() === t.model, "SETTLE_OWNER_CHANGED");
    }
    function read(t, view) {
        var d = ipc.network().getDevice(t.name), p = null;
        owned(t, d);
        if (t.voice) {
            var n = d.getPortCount(), uplink = false;
            check(typeof n === "number" && n % 1 === 0 && n > 0 && n <= 32, "SETTLE_PORTS");
            for (var i = 0; i < n; ++i) {
                var port = d.getPortAt(i), label = port.getName();
                owned(t, port.getOwnerDevice());
                if (label === "Switch") {
                    check(!uplink, "SETTLE_PORTS");
                    uplink = true;
                } else if (label === "Vlan20") {
                    check(!p, "SETTLE_PORTS");
                    p = port;
                }
            }
            check(uplink && n === d.getPortCount(), "SETTLE_PORTS");
            if (p) view.svi++;
        } else {
            p = d.getPort("FastEthernet0");
            check(p && p.getName() === "FastEthernet0", "SETTLE_PORTS");
            owned(t, p.getOwnerDevice());
        }
        var flag = p && typeof p.isDhcpClientOn === "function" ? p.isDhcpClientOn() : null;
        var ip = p && typeof p.getIpAddress === "function" ? String(p.getIpAddress()) : "";
        if (p) owned(t, p.getOwnerDevice());
        owned(t, d);
        if (flag === true) view[t.voice ? "phones_dhcp" : "wired_dhcp"]++;
        if (typeof flag !== "boolean" || !valid(ip)) view.unavailable++;
        if (!valid(ip) || ip === "0.0.0.0") return null;
        if (/^169\.254\./.test(ip)) view.link_local++;
        return ip;
    }
    function simulatedTime() {
        try {
            var sim = ipc.simulation(), value = sim.getCurrentSimTime();
            if (sim.isSimulationMode() === false && typeof value === "number" &&
                    value >= 0 && value < 9007199254740992 && value % 1 === 0) return value;
        } catch (ignored) { /* Advisory only. Do not change the simulator mode. */ }
        return null;
    }
    function snapshot() {
        var view = {sim_ms:simulatedTime(), svi:0, phones_dhcp:0, phones_ipv4:0, wired_dhcp:0,
            wired_ipv4:0, link_local:0, duplicates:0, unavailable:0};
        var counts = {};
        var values = targets.map(function (t) {
            var ip = read(t, view);
            if (ip) counts[ip] = (counts[ip] || 0) + 1;
            return ip;
        });
        values.forEach(function (ip, i) {
            if (!ip) return;
            if (counts[ip] > 1) { view.duplicates++; return; }
            var t = targets[i], id = Number(ip.split(".")[3]);
            if (ip.indexOf(t.prefix) === 0 && id > 1 && id < 255 && !/^169\.254\./.test(ip)) {
                view[t.voice ? "phones_ipv4" : "wired_ipv4"]++;
            }
        });
        if (finalWindow) {
            if (view.duplicates) {
                var byIp = {}, groups = [];
                values.forEach(function (ip, i) {
                    if (!ip || counts[ip] < 2) return;
                    if (!byIp[ip]) {
                        byIp[ip] = [];
                        groups.push({link_local:/^169[.]254[.]/.test(ip), members:byIp[ip]});
                    }
                    byIp[ip].push(i + 1);
                });
                collisions.push({sample:samples + 1, groups:groups});
            }
            if (view.sim_ms === null || view.sim_ms < previousSim) clockLost = true;
            previousSim = view.sim_ms;
            // Plan order fixes the correspondence with each freshly owned
            // endpoint. Never persist an address or a native wrapper.
            addresses = values;
        }
        return view;
    }
    // Every wired client holds its own lease and no phone has a voice
    // interface. The 69 unavailable readings are then exactly those phones.
    function voiceless(view) {
        return view.svi === 0 && view.phones_dhcp === 0 && view.phones_ipv4 === 0 &&
            view.wired_dhcp === 107 && view.wired_ipv4 === 107 && view.link_local === 0 &&
            view.duplicates === 0 && view.unavailable === 69;
    }
    // Reserve the longest window for the final survey before saving.
    // Bound earlier waits separately to limit peak simulator memory.
    var limit = wiredOnly ? 120000 : shortWindow ? 180000 : 300000;
    function expired(elapsed) {
        if (elapsed < 120000) return false;
        if (elapsed >= limit || !last || first.sim_ms === null || last.sim_ms === null) return true;
        return last.sim_ms - first.sim_ms >= 90000;
    }
    function poll(now) {
        check(!done && !busy, "SETTLE_CLOSED");
        busy = true;
        try {
            check(typeof now === "number" && now >= 0 && now % 1 === 0 &&
                (previous === null || now >= previous), "SETTLE_CLOCK");
            previous = now;
            if (started === null) started = next = now;
            var elapsed = now - started, code = "TIMEOUT";
            // No new read once the window has expired. The enclosing
            // runner checks the lease and context again after each poll.
            if (!expired(elapsed)) {
                if (now < next) return null;
                next = now + 10000;
                last = snapshot();
                if (!samples++) first = last;
                if (endMissing) {
                    // Four in a row end a late window. Any other sample restarts the count.
                    if (voiceless(last)) missing.push({sample:samples, elapsed_ms:elapsed, view:last});
                    else missing = [];
                    if (missing.length === 4) {
                        done = true;
                        return {code:"VOICE_MISSING", verified:false, elapsed_ms:elapsed,
                            samples:samples, first:first, last:last, missing:missing};
                    }
                }
                if (last.wired_dhcp !== wired || last.wired_ipv4 !== wired ||
                        (!wiredOnly && (last.svi !== 69 || last.phones_dhcp !== 69 ||
                        last.phones_ipv4 !== 69))) {
                    candidate = null;
                    return null;
                }
                if (finalWindow) {
                    var prior = candidate;
                    candidate = clockLost ? null :
                        {elapsed:elapsed, view:last, addresses:addresses};
                    if (!prior || !candidate || last.sim_ms - prior.view.sim_ms < 500 ||
                            !addresses.every(function (ip, i) { return ip === prior.addresses[i]; })) {
                        return null;
                    }
                }
                code = "OBSERVED";
            }
            done = true;
            var result = {code:code, verified:false, elapsed_ms:elapsed, samples:samples, first:first, last:last};
            if (finalWindow) {
                result.duplicate_samples = collisions.length;
                result.collisions = collisions;
                if (code === "OBSERVED") {
                    result.stable = {prior:prior.view, elapsed_ms:prior.elapsed, matched:addresses.length};
                }
                candidate = addresses = null;
            }
            return result;
        } catch (error) {
            done = true;
            if (error && error === fault) throw error;
            throw new Error("SETTLE_IPC");
        } finally { busy = false; }
    }
    return {poll:poll};
}
