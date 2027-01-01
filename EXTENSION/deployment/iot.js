// Full profile only. Resolve intended receivers from the sealed design before
// inspecting the simulator. Same-zone lexical round robin never adopts a join.
function cmIotMap(plan) {
    var groups = {}, sites = {}, aps = [], stations = [], hosts = [];
    function requirePlan(ok) { cmRequire(ok, "IOT_PLAN"); }
    requirePlan(plan.profile === "full" && plan.devices.length === 314 && plan.links.length === 219);
    plan.actions.forEach(function (a) {
        if (a.kind !== "configure_dhcp_pool") return;
        var c = a.commands, key = c[1].split(" ")[3].split("_"), site = sites[key[0]];
        var low = c[0].split(" ").pop().split("."), first = +low.pop() + 1;
        if (!site) {
            site = sites[key[0]] = {router:a.name, stations:[]};
            hosts.push(site);
        }
        requirePlan(site.router === a.name && !site[key[1]] && c[2] === "network " + low.join(".") +
            ".0 255.255.255.0" && first >= 2 && first < 255);
        site[key[1]] = {first:low.join(".") + "." + first, last:low.join(".") + ".254"};
    });
    plan.devices.slice().sort(function (x, y) { return x.name < y.name ? -1 : x.name > y.name ? 1 : 0; })
        .forEach(function (d) {
            if (d.type !== 7 && d.type !== 27) return;
            var zone = d.name.split("-").slice(0,-2).join("-");
            var group = groups[zone] || (groups[zone] = {aps:[], clients:[]});
            var radio = {name:d.name, model:d.model};
            if (d.type === 7) {
                requirePlan(d.model === "AccessPoint-PT");
                radio.clients = [];
                group.aps.push(radio);
                aps.push(radio);
            } else group.clients.push(radio);
        });
    Object.keys(groups).forEach(function (zone) {
        var group = groups[zone], site = sites[zone.split("-").slice(0,2).join("-")];
        requirePlan(site && site.CCTV && site.DATA && site.VOICE && group.aps.length);
        group.clients.forEach(function (d, i) {
            d.ap = group.aps[i % group.aps.length];
            d.ap.clients.push(d);
            d.pool = site.CCTV;
            site.stations.push(d);
            stations.push(d);
        });
    });
    requirePlan(aps.length === 17 && stations.length === 95 && hosts.length === 3 &&
        aps.every(function (ap) { return ap.clients.length && ap.clients.length <= 10; }));
    return {aps:aps, stations:stations, hosts:hosts};
}

function cmClosedIot(a, r) {
    var map = cmIotMap(CM_PLAN), aps = map.aps, clients = map.stations, physical = r.physical;
    var label, auth, pins = {}, leases = {}, index = 0, apIndex = 0, host = 0, phase = "probe";
    var limit = Math.min(Date.now() + 5400000, r.deadline - 1800000), settling, afterSave = false;
    var previous = 0, probeOnly = false, sequence = 0;
    var intent = 0, busy = false, issued = false, held, last = 0, start, wall, first, cuts = 0, matched = 0;
    function guard(inventory) {
        cmClosedLease(a, r);
        cmRequire(a.run === r && r.role === "deploy" && r.settled === "settle-after" &&
            (afterSave ? r.step === "finish" && r.filename && r.filename === r.target && r.fileAttempt === true :
                r.step === "apply" && r.filename === "" && r.fileAttempt === false) && (!inventory || physical.custody() === true) &&
            r.context === cmClosedContext(r.filename), "IOT_OWNER_CHANGED");
        cmClosedLease(a, r);
    }
    function record(key, value) {
        guard(false);
        value.seq = ++sequence;
        cmClosedRecord(a, "iot-" + key, value);
        guard(false);
    }
    function end(reason) {
        phase = "done";
        record("end", {code:reason ? "PARTIAL" : "CORROBORATED", reason:reason || null,
            aligned:apIndex, stable:index, cuts:cuts, corroborated:matched, verified:false});
        return true;
    }
    function check(ok, reason) {
        if (!ok) {
            held = new Error(reason);
            throw held;
        }
    }
    function time() {
        var sim = ipc.simulation(), t = sim.getCurrentSimTime();
        cmRequire(sim.isSimulationMode() === false && typeof t === "number" &&
            t >= last && t < 9007199254740992 && t % 1 === 0, "IOT_CLOCK");
        last = t;
        return t;
    }
    function id(x) {
        var v = x && x.getObjectUuid();
        cmRequire(typeof v === "string" && /[1-9a-f]/i.test(v) &&
            /^\{[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\}$/i.test(v),
            "IOT_IDENTITY_CHANGED");
        return v.toLowerCase();
    }
    function endpoint(d, transient) {
        var device = ipc.network().getDevice(d.name), radio = d.ap ? "Wireless0" : "Port 1";
        function owned(obj) { return physical.owns(d.name, obj.getOwnerDevice()) === true; }
        cmRequire(physical.owns(d.name, device) === true && device.getModel() === d.model &&
            device.getType() === (d.ap ? 39 : 7), "IOT_DEVICE_CHANGED");
        var port = device.getPort(radio), base = d.ap ? "WirelessClient" : "WirelessServer";
        var process = device.getProcess(base) || device.getProcess(base + "Process");
        check(port && process, "UNSUPPORTED_RADIO");
        var ant = port.getLink(), addr = port.getMacAddress(), mac = cmRadioMac(addr);
        cmRequire(owned(port) && owned(process) && port.getName() === radio && id(port) === id(process.getPort()) &&
            ant && id(ant.getPort()) === id(port) && owned(ant.getPort()), "IOT_PORT_CHANGED");
        var mode = process.getAuthenType(), x = device.getGlobalXPhysicalWS(), y = device.getGlobalYPhysicalWS();
        check(device.getPower() === true && port.isWirelessPort() === true && port.isPowerOn() === true,
            "RADIO_DOWN");
        var up = port.isPortUp() === true && port.isProtocolUp() === true;
        check(transient || up, "RADIO_DOWN");
        check((mode === 0 || mode === 6) && process.getEncryptType() === 0 &&
            (auth === undefined || auth === mode), "MODE_MISMATCH");
        auth = mode;
        check(mac && mac !== "000000000000" && !(parseInt(mac.slice(0,2),16) & 1) &&
            typeof x === "number" && typeof y === "number" && isFinite(x) && isFinite(y), "RADIO_UNREADABLE");
        var key = [id(port), id(ant), mac, x, y].join("/");
        if (!d.pin) {
            [id(port),id(ant),mac].forEach(function (v) {
                cmRequire(!pins[v], "IOT_IDENTITY_CONFLICT");
                pins[v] = d;
            });
            d.portId = id(port);
            d.antenna = id(ant);
            d.pin = key;
            d.mac = mac;
        }
        cmRequire(key === d.pin, "IOT_IDENTITY_CHANGED");
        var current = process.getSsid();
        check(typeof current === "string", "SSID_UNREADABLE");
        if (d.ap) {
            var profile = process.getCurrentProfile();
            check(process.getProfileCount() === 1 && profile && profile.isDhcpEnabled === true &&
                port.isDhcpClientOn() === true && profile.ssid === current &&
                /^[ -~]{1,32}$/.test(current) && current === current.trim() &&
                (label === undefined || label === current), "PROFILE_MISMATCH");
            label = current;
        } else {
            var wire = device.getPort("Port 0");
            check(wire && wire.getName() === "Port 0" && owned(wire) &&
                wire.isPortUp() === true && wire.isProtocolUp() === true, "UPLINK_DOWN");
            check(process.isSsidBrdCastEnabled() === true && (d.initial === undefined ||
                current === (d.aligned ? label : d.initial)),
                "AP_CHANGED");
        }
        return {up:up, device:device, port:port, ant:ant, proc:process, raw:addr, ssid:current};
    }
    // Check the entire filter, including no extra entries or duplicates, on a
    // freshly resolved receiver. Cisco exposes MAC strings on both methods.
    function filter(d, transient) {
        var x = endpoint(d, transient), p = x.proc, seen = {};
        check(p.isMacFilterEnabled() === d.enabled && p.isAccessAllowed() === d.allow &&
            p.getMacAddressCount() === d.entries, "FILTER_MISMATCH");
        for (var i = 0; i < d.entries; i++) seen[cmRadioMac(p.getMacAddressAt(i))] = true;
        for (i = 0; i < d.entries; i++) check(seen[d.clients[i].mac], "FILTER_MISMATCH");
        return x;
    }
    function probe() {
        clients.forEach(function (d) {
            var x = endpoint(d);
            check(typeof x.device.moveByInPhysicalWS === "function", "NO_DISCOVERY");
        });
        aps.forEach(function (d) {
            var x = endpoint(d), p = x.proc;
            check(["getMacAddressCount","getMacAddressAt","addToMacFilterAddrList","setAllowAccess",
                "setMacFilterEnabled","isAccessAllowed","isMacFilterEnabled","setSsid"].every(function (k) {
                return typeof p[k] === "function";
            }), "NO_FILTER_API");
            d.initial = x.ssid;
            d.allow = p.isAccessAllowed();
            d.entries = 0;
            d.enabled = false;
            check(typeof d.allow === "boolean" && d.initial !== label, "AP_PRESET");
            filter(d);
        });
        scan(null);
        phase = "align";
        return false;
    }
    // Compact walks read only current identity, association and IP. Retain
    // the full endpoint checks for targets, phase boundaries and final cuts.
    function radio(net, d) {
        var device = net.getDevice(d.name), port = device && device.getPort(d.ap ? "Wireless0" : "Port 1");
        cmRequire(port && id(port) === d.portId && physical.owns(d.name, device) === true,
            "IOT_DEVICE_CHANGED");
        return {device:device, port:port};
    }
    function receivers(net, empty) {
        var received = {};
        aps.forEach(function (ap) {
            var ant = net ? radio(net, ap).port.getLink() : filter(ap).ant;
            cmRequire(id(ant) === ap.antenna, "IOT_IDENTITY_CHANGED");
            var count = ant.getReceiverCount();
            check(typeof count === "number" && count % 1 === 0 && count >= 0 &&
                count <= ap.clients.length, "RECEIVER_COUNT");
            check(!empty || !count, "UNREQUESTED");
            for (var j = 0; j < count; j++) {
                var rx = ant.getReceiverAt(j), port = rx.getPort(), d = pins[id(port)];
                check(d && d.ap === ap && id(port) === d.portId && id(rx) === d.antenna && !received[d.name], "FOREIGN_RECEIVER");
                cmRequire(physical.owns(d.name, port.getOwnerDevice()) === true, "IOT_RECEIVER_CHANGED");
                received[d.name] = true;
            }
            check(ant.getReceiverCount() === count, "RECEIVER_CHANGED");
        });
        return received;
    }
    function address(d, x) {
        var proc = x.proc || x.device.getProcess("WirelessClient") || x.device.getProcess("WirelessClientProcess");
        check(proc, "UNSUPPORTED_RADIO");
        var raw = proc.getCurrentApMac();
        var mac = raw === undefined || raw === null || raw === "" ? "000000000000" : cmRadioMac(raw);
        var ip = cmRadioIp(String(x.port.getIpAddress())), active = mac !== "000000000000";
        check(mac && (!active || mac === d.ap.mac), "WRONG_AP");
        check(ip, "IP_UNREADABLE");
        var pool = cmRadioPool(ip,d.pool);
        check(pool || ip === "0.0.0.0" || /^169[.]254[.]/.test(ip), "OUTSIDE_POOL");
        return {ip:pool ? ip : "", active:active};
    }
    function scan(pending, compact) {
        var net = compact && ipc.network(), received = receivers(net, false), used = {}, result = "";
        clients.forEach(function (d) {
            var x = net && d !== pending ? radio(net, d) : endpoint(d, d === pending);
            if (x.up === false) return;
            var state = address(d, x), ip = state.ip, seen = !!received[d.name];
            if (ip) {
                check(!used[ip], "DUPLICATE_IP");
                used[ip] = true;
            }
            if (d.ip) check(state.active && seen && d.ip === ip, "RESPONSE_CHANGED");
            else if (d === pending) result = state.active && seen ? ip : "";
            else check(!state.active && !seen && !ip, "UNREQUESTED");
        });
        return result;
    }
    function stable() {
        cmRequire(physical.inventoryStable() === true, "IOT_OWNER_CHANGED");
        guard(false);
    }
    function begin(d, method) {
        record("intent-" + (++intent), {name:d.name, method:method,
            station:method === "entry" ? d.clients[d.entries].name : null});
        stable();
        if (method !== "discovery") receivers(ipc.network(), true);
        else {
            if (!index) guard(true);
            scan(null, index > 0);
            filter(d.ap);
        }
    }
    function align() {
        var d = aps[apIndex], station = d.clients[d.entries];
        var method = station ? "entry" : !d.allow ? "allow" : !d.enabled ? "enable" : "label";
        begin(d, method);
        var target = station && endpoint(station);
        if (station) {
            var state = address(station, target);
            check(!state.active && !state.ip, "UNREQUESTED");
        }
        var p = filter(d).proc;
        cmRequire(physical.owns(d.name, p.getOwnerDevice()) === true, "IOT_OWNER_CHANGED");
        stable();
        check(Date.now() < limit, "PHASE_TIMEOUT");
        issued = true;
        if (station) {
            p.addToMacFilterAddrList(target.raw);
            d.entries++;
        } else if (!d.allow) {
            p.setAllowAccess(true);
            d.allow = true;
        } else if (!d.enabled) {
            p.setMacFilterEnabled(true);
            d.enabled = true;
        } else {
            p.setSsid(label);
            d.aligned = true;
            apIndex++;
        }
        guard(false);
        filter(d, true);
        issued = false;
        settling = {ap:d, wall:Date.now(), sim:time()};
        record("ap-" + intent, {name:d.name, method:method, entries:d.entries, aligned:!!d.aligned});
        if (apIndex === aps.length) phase = "request";
        return false;
    }
    function timely() {
        check(time() - start < 90000 && Date.now() - wall < 120000, "RESPONSE_TIMEOUT");
    }
    function request() {
        if (index) timely();
        var d = clients[index];
        begin(d, "discovery");
        var device = endpoint(d).device;
        cmRequire(physical.owns(d.name, device) === true, "IOT_OWNER_CHANGED");
        if (index) timely();
        stable();
        check(Date.now() < limit, "PHASE_TIMEOUT");
        issued = true;
        device.moveByInPhysicalWS(0, 0);
        guard(false);
        endpoint(d, true);
        issued = false;
        start = time();
        wall = Date.now();
        first = null;
        phase = "response";
        record("request-" + index, {name:d.name, ap:d.ap.name, at:start});
        return false;
    }
    function response() {
        var d = clients[index], x = endpoint(d, true);
        timely();
        var state = x.up && address(d, x);
        if (!state || !state.active || !state.ip) {
            first = null;
            return false;
        }
        if (first && first.ip === state.ip && last - first.at < 500) return false;
        filter(d.ap);
        var ip = scan(d, true), now = time();
        timely();
        if (!ip) first = null;
        else if (!first || first.ip !== ip) first = {ip:ip, at:now};
        else if (now - first.at >= 500) {
            d.ip = ip;
            record("response-" + index, {name:d.name, ap:d.ap.name, first:first.at, second:now});
            timely();
            phase = ++index === clients.length ? "cuts" : "request";
            start = now;
            wall = Date.now();
        }
        return false;
    }
    function observe() {
        check(Date.now() - wall < 120000, "CUT_TIMEOUT");
        if (time() - start < 500) return false;
        guard(true);
        scan(null);
        start = time();
        record("cut-" + (++cuts), {stable:index, at:start});
        if (cuts === 3) {
            phase = "leases";
            return true;
        }
        return false;
    }
    function read() {
        var site = map.hosts[host];
        record("query-" + host, {router:site.router});
        guard(true);
        scan(null);
        guard(false);
        var text;
        try { text = r.reader._leases(site.router); }
        catch (e) {
            guard(false);
            if (e && /^IOS_(INCOMPLETE|REJECTED|HISTORY|NOT_IDLE|STATE|BUSY|UNAVAILABLE)$/.test(e.message))
                return end(e.message);
            throw e;
        }
        guard(false);
        var table = cmRadioLeases(text, site.router, site.stations, site.CCTV, function (ip, mac) {
            check(!leases[mac] && !leases[ip], "DUPLICATE_LEASE");
            leases[mac] = leases[ip] = true;
            return !pins[mac] && (cmRadioPool(ip,site.DATA) || cmRadioPool(ip,site.VOICE));
        });
        record("leases-" + host, {router:site.router, result:table});
        check(table.code === "LEASES" && table.foreign === 0 && table.total === site.stations.length &&
            table.rows.every(function (row) { return row.lease === "MATCH"; }), "LEASE_MISMATCH");
        matched += table.total;
        if (++host !== map.hosts.length) return false;
        scan(null);
        return end("");
    }
    var finished = false;
    function advance(now, saved) {
        cmRequire(!busy && phase !== "done", "IOT_SPENT");
        cmRequire(saved === (phase === "leases"), "IOT_ORDER");
        busy = true;
        afterSave = saved;
        try {
            guard(false);
            time();
            cmRequire(typeof now === "number" && now >= previous && now % 1 === 0, "IOT_CLOCK");
            previous = now;
            if (saved) {
                if (!r.inspection.clearForTraffic()) return end("TERMINAL_BLOCKED");
                return read();
            }
            if (Date.now() >= limit) return end("PHASE_TIMEOUT");
            if (settling) {
                check(Date.now() - settling.wall < 120000 && time() - settling.sim < 90000, "RADIO_DOWN");
                if (!filter(settling.ap, true).up) return false;
                settling = null;
            }
            if (phase === "probe") {
                guard(true);
                probeOnly = true;
                var result = probe();
                probeOnly = false;
                return result;
            }
            if (phase === "align") return align();
            if (phase === "request") return request();
            if (phase === "response") return response();
            if (phase === "cuts") return observe();
            throw new Error("IOT_ORDER");
        } catch (e) {
            phase = "done";
            if (issued) throw new Error("IOT_EFFECT_UNCERTAIN");
            if (held && e === held) return end(e.message);
            if (probeOnly && e && e.name === "TypeError") return end("UNREADABLE");
            throw e;
        } finally { busy = false; }
    }
    return {
        poll:function (now) { return advance(now, false); },
        finish:function () {
            cmRequire(!finished, "IOT_SPENT");
            finished = phase === "done" || advance(Date.now(), true);
            return finished;
        }
    };
}
