// One runner tick. Only scalar receipts survive between ticks.
function cmRadioPilot(ipc, r, a) {
    var plan = CM_PLAN, p = r.physical, state = r.radioPilot;
    var names = ["AP-01","CAM-01","MOT-01","SMK-01","HUM-01","TMP-01","CAM-02"];
    var models = ["AccessPoint-PT","Webcam","Motion Detector","Smoke Detector",
        "Humiture Monitor","Temperature Monitor","Webcam"];
    var xs = [500,400,500,600,400,500,600], ys = [400,300,300,300,500,500,500];
    function requireRadio(ok, code) {
        if (!ok) throw new Error("RADIO_" + code + "_CONFLICT");
    }
    function ssid(i) { return i === 6 ? "PT-PILOT-OUT" : "PT-PILOT-A"; }
    function name(i) { return "PILOT-ZONE-A-" + names[i]; }
    function guard() {
        cmClosedLease(a, r);
        requireRadio(r === a.run && r.role === "deploy" && r.step === "radio" &&
            r.filename === "" && r.fileAttempt === false && r.context === cmClosedContext("") &&
            p.custody() === true && !state.poison, "OWNER");
    }
    function id(obj) {
        var v = obj && obj.getObjectUuid();
        requireRadio(typeof v === "string" &&
            /^\{[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\}$/i.test(v) &&
            /[1-9a-f]/i.test(v), "UUID");
        return v.toLowerCase();
    }
    // Some stock clients return undefined before joining. A failed call
    // still blocks configuration. An empty reading cannot verify a link.
    function emptyAssociation(value) {
        return value === undefined || value === null || value === "";
    }
    function mac(v) {
        requireRadio(typeof v === "string" &&
            /^(?:[0-9a-f]{12}|[0-9a-f]{4}(?:\.[0-9a-f]{4}){2}|[0-9a-f]{2}(?::[0-9a-f]{2}){5}|[0-9a-f]{2}(?:-[0-9a-f]{2}){5})$/i.test(v), "MAC");
        return v.replace(/[.:-]/g, "").toLowerCase();
    }
    function time() {
        var sim = ipc.simulation(), t = sim.getCurrentSimTime();
        requireRadio(sim.isSimulationMode() === false && typeof t === "number" &&
            t >= state.last && t < 9007199254740992 && t % 1 === 0, "CLOCK");
        state.last = t;
        return t;
    }
    // Probe only documented names. Null/throw means unavailable, never unassociated.
    function probe() {
        var rows = [], ready = true, seen = {};
        function inspect(i) {
            guard();
            var d = ipc.network().getDevice(name(i)), label = i ? "Wireless0" : "Port 1";
            requireRadio(p.owns(name(i), d) && d.getType() === (i ? 39 : 7) &&
                d.getModel() === models[i], "DEVICE_" + i);
            var row = {name:name(i), type:d.getType(), port:label, getters:{}};
            rows.push(row);
            function read(key, fn) {
                var v;
                try { v = fn(); }
                catch (e) { row.getters[key] = "ERROR"; return null; }
                row.getters[key] = v === null || v === undefined ? "EMPTY" : "OK";
                return v;
            }
            function number(v) {
                return typeof v === "number" && v >= 0 && v <= 65535 && v % 1 === 0 ? v : null;
            }
            function address(v) {
                try { return mac(v); } catch (e) { return ""; }
            }
            var port = read("port", function () { return d.getPort(label); });
            if (port) requireRadio(p.owns(name(i), port.getOwnerDevice()) &&
                port.getName() === label, "OWNER");
            row.portType = number(read("portType", function () { return port.getType(); }));
            var wireless = read("wireless", function () { return port.isWirelessPort(); });
            row.wireless = typeof wireless === "boolean" ? wireless : null;
            var addr = address(read("mac", function () { return port.getMacAddress(); }));
            row.validMac = !!addr && addr !== "000000000000" && !(parseInt(addr.slice(0,2),16) & 1);
            row.unique = !seen[addr];
            seen[addr] = true;
            var ant = read("link", function () { return port.getLink(); });
            var back = read("antennaPort", function () { return ant.getPort(); });
            if (back) requireRadio(id(port) === id(back) && p.owns(name(i), back.getOwnerDevice()), "OWNER");
            row.antenna = !!back;
            row.count = number(read("receiverCount", function () { return ant.getReceiverCount(); }));
            row.receiverAt = !!ant && typeof ant.getReceiverAt === "function";
            var base = i ? "WirelessClient" : "WirelessServer";
            var one = read(base, function () { return d.getProcess(base); });
            var two = read(base + "Process", function () { return d.getProcess(base + "Process"); });
            var proc = one || two;
            state.processes[i] = one ? base : base + "Process";
            var owner = read("owner", function () { return proc.getOwnerDevice(); });
            if (owner) requireRadio(p.owns(name(i), owner), "OWNER");
            var bound = read("processPort", function () { return proc.getPort(); });
            if (bound) requireRadio(port && id(port) === id(bound) &&
                p.owns(name(i), bound.getOwnerDevice()), "OWNER");
            row.auth = number(read("auth", function () { return proc.getAuthenType(); }));
            row.enc = number(read("enc", function () { return proc.getEncryptType(); }));
            var s = read("ssid", function () { return proc.getSsid(); });
            row.setter = !!proc && typeof proc.setSsid === "function";
            row.preset = s === ssid(i);
            if (i) {
                var current = read("currentAp", function () { return proc.getCurrentApMac(); });
                row.currentFormat = emptyAssociation(current) ? "EMPTY" :
                    address(current) ? "MAC" : "INVALID";
            }
            row.ready = !!(port && owner && bound && row.antenna && row.validMac && row.unique &&
                row.portType !== null && row.wireless === true &&
                (i || (row.count !== null && row.count <= 6 && row.receiverAt)) &&
                (row.auth === 0 || row.auth === 6) && row.enc === 0 &&
                typeof s === "string" && !row.preset && row.setter &&
                (!i || (row.getters.currentAp !== "ERROR" && row.currentFormat !== "INVALID")));
            if (!row.ready) ready = false;
            if (row.ready) state.pins[i] = [id(port), id(ant), addr, row.auth].join("/");
        }
        for (var k = 0; k < 7; k++) inspect(k);
        guard();
        cmClosedRecord(a, "radio-probe", {rows:rows, ready:ready, verified:false});
        return ready;
    }
    function endpoint(i) {
        var d = ipc.network().getDevice(name(i)), label = i ? "Wireless0" : "Port 1";
        requireRadio(p.owns(name(i), d) === true && d.getModel() === models[i] &&
            d.getType() === (i ? 39 : 7), "DEVICE_" + i);
        var port = d.getPort(label), proc = d.getProcess(state.processes[i]);
        requireRadio(proc && p.owns(name(i), proc.getOwnerDevice()) === true, "PROCESS_" + i);
        requireRadio(port && port.getName() === label && p.owns(name(i), port.getOwnerDevice()) &&
            id(port) === id(proc.getPort()), "PORT_" + i);
        var ant = port.getLink(), address = mac(port.getMacAddress());
        requireRadio(ant && id(ant.getPort()) === id(port), "ANTENNA_" + i);
        requireRadio(address !== "000000000000" && !(parseInt(address.slice(0,2),16) & 1), "ADDRESS_" + i);
        var auth = proc.getAuthenType(), enc = proc.getEncryptType();
        requireRadio((auth === 0 || auth === 6) && enc === 0, "SECURITY_" + i);
        var receipt = [id(port), id(ant), address, auth].join("/");
        if (state.pins[i]) requireRadio(state.pins[i] === receipt, "IDENTITY_" + i);
        else state.pins[i] = receipt;
        var current = proc.getSsid();
        requireRadio(typeof current === "string", "SSID_" + i);
        return {proc:proc, port:port, ant:ant, address:address, current:current, auth:auth};
    }
    // Receivers corroborate the client readings and never replace them. A
    // missing, failing or changing getter gives unknown, not zero. A resolved
    // receiver outside the six owned clients is still a conflict.
    function receivers(ant, ports) {
        var out = {counts:[0,0,0,0,0,0,0], getter:"getReceiverCount", index:null, foreign:false};
        try {
            var count = ant.getReceiverCount();
            if (typeof count !== "number" || count < 0 || count > 6 || count % 1 !== 0) return out;
            for (var j = 0; j < count; j++) {
                out.getter = "getReceiverAt.getPort";
                out.index = j;
                var rx = ant.getReceiverAt(j), peer = rx.getPort(), k = ports[id(peer)] - 1;
                var link = id(rx), owner = peer.getOwnerDevice();
                if (!(k > 0 && p.owns(name(k), owner) && link === state.pins[k].split("/")[1])) {
                    out.foreign = true;
                    return out;
                }
                out.counts[k]++;
            }
            out.getter = "getReceiverCount";
            out.index = null;
            if (ant.getReceiverCount() === count) out.getter = null;
        } catch (unavailable) { /* The named getter stays in the result. */ }
        return out;
    }
    function observe(stage) {
        var rows = [], seen = {}, ports = {}, i, x, ap, raw, at, unread = false;
        var start = time();
        for (i = 0; i < 7; i++) {
            x = endpoint(i);
            requireRadio(!seen[x.address] && !ports[id(x.port)], "DUPLICATE");
            seen[x.address] = true;
            ports[id(x.port)] = i + 1;
            if (!i) ap = x;
            at = "AP";
            if (i) {
                // One unusable reading must not discard those of other clients.
                try {
                    raw = x.proc.getCurrentApMac();
                    if (emptyAssociation(raw)) at = "EMPTY";
                    else {
                        raw = mac(raw);
                        at = raw === ap.address ? "MATCH" : raw === "000000000000" ? "ZERO" : "OTHER";
                    }
                } catch (unavailable) {
                    at = "UNKNOWN";
                    unread = true;
                }
            }
            rows.push({name:name(i), model:models[i], auth:x.auth, ssidMatch:x.current === ssid(i),
                current:at, receivers:0, portType:x.port.getType(), wireless:x.port.isWirelessPort()});
        }
        var side = receivers(ap.ant, ports), known = side.getter === null;
        rows.forEach(function (row, k) { row.receivers = known ? side.counts[k] : null; });
        var result = {stage:stage, start:start, end:time(), rows:rows, verified:false};
        if (!known) {
            result.receivers = "UNKNOWN";
            result.getter = side.getter;
            result.index = side.index;
        }
        // Without a complete baseline no SSID is changed.
        var complete = known && !unread;
        if (stage === "baseline" && !complete) result.code = "INCONCLUSIVE";
        guard();
        cmClosedRecord(a, "radio-" + stage, result);
        requireRadio(!side.foreign, "RECEIVER");
        return complete;
    }
    // Simulated time decides when to read. Real time only bounds the wait, and
    // an expired wait closes the pilot without a reading or another change.
    function expired(stage, limit) {
        if (Date.now() - state.wall < limit) return false;
        state.index = 9;
        guard();
        cmClosedRecord(a, "radio-" + stage, {stage:stage, code:"INCONCLUSIVE",
            reason:"TIMEOUT", verified:false});
        return true;
    }
    function tick() {
        var i, d, x, t;
        requireRadio(plan.profile === "radio-sample" && plan.devices.length === 7 &&
            !plan.modules.length && !plan.links.length && !plan.actions.length, "PLAN");
        for (i = 0; i < 7; i++) {
            d = plan.devices[i];
            requireRadio(d.name === name(i) && d.model === models[i] && d.type === (i ? 27 : 7) &&
                d.x === xs[i] && d.y === ys[i], "PLAN");
        }
        guard();
        t = time();
        if (state.index === -1) {
            // New devices need time before their one probe.
            if (state.since === null) state.since = t;
            if (expired("baseline", 120000)) return {done:true,waitMs:20};
            if (t - state.since < 10000) return {done:false,waitMs:500};
            if (!probe()) {
                state.index = 9;
                cmClosedRecord(a, "radio-baseline", {stage:"baseline", code:"INCONCLUSIVE", verified:false});
                return {done:true,waitMs:20};
            }
            if (!observe("baseline")) {
                state.index = 9;
                return {done:true,waitMs:20};
            }
            state.index = 0;
        } else if (state.index < 7) {
            i = state.index++;
            cmClosedRecord(a, "radio-intent-" + i, {name:name(i), ssid:ssid(i), sim:t});
            guard();
            x = endpoint(i);
            requireRadio(x.current !== ssid(i), "PRESET");
            cmClosedLease(a,r);
            requireRadio(r.context === cmClosedContext("") && !state.poison &&
                p.owns(name(i), x.proc.getOwnerDevice()) === true, "OWNER");
            cmClosedLease(a,r);
            x.proc.setSsid(ssid(i));
            guard();
            requireRadio(endpoint(i).current === ssid(i), "READBACK_" + i);
            state.since = time();
            state.wall = Date.now();
            cmClosedRecord(a, "radio-applied-" + i, {name:name(i), sim:state.since});
        } else {
            // Both windows count from the last SSID change.
            var stage = state.index === 7 ? "first" : "second";
            if (expired(stage, 240000)) return {done:true,waitMs:20};
            if (t - state.since < (stage === "first" ? 30000 : 60000)) return {done:false,waitMs:500};
            observe(stage);
            if (++state.index === 9) return {done:true,waitMs:20};
        }
        return {done:false,waitMs:30};
    }
    if (!state) state = r.radioPilot = {index:-1, pins:[], processes:[], since:null, wall:Date.now(), last:0};
    if (state.busy || state.poison || state.index >= 9) {
        state.poison = true;
        requireRadio(false, "SPENT");
    }
    state.busy = true;
    try { return tick(); }
    catch (e) {
        state.poison = true;
        if (e && /^RADIO_[A-Z_0-9]+_CONFLICT$/.test(e.message)) throw e;
        throw new Error("RADIO_IPC_CONFLICT");
    } finally { state.busy = false; }
}
