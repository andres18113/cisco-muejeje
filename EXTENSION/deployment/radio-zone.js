// Loaded only for the pinned radio-zone plan: the MLS3 zone of the full plan, with
// its AP, four stations, MLS3, MLS7 and Router0. The only effects are one AP SSID
// write and one zero displacement request per station. Nothing here is a proof.
var CM_ZONE_PIN = "7c71a9cfb70d279cef6d04b01f672e935c9d64b6f9b1188fc3bf71dda08b6dd1";

// Typed reads of the wired path. No console, command or write. A missing or
// failing getter stays null and is never a positive reading.
function cmZoneNetwork(ipc, plan, r, check) {
    var spec = plan.experiment, models = {};
    plan.devices.forEach(function (d) { models["@" + d.name] = d.model; });
    function device(name) {
        var d = ipc.network().getDevice(name);
        check(d && r.physical.owns(name, d) === true && d.getModel() === models["@" + name], "NETWORK_DEVICE");
        return d;
    }
    function read(fn, type) {
        try {
            var v = fn();
            return typeof v === type ? v : null;
        } catch (unavailable) { return null; }
    }
    function end(name, label) {
        var p = device(name).getPort(label);
        check(p && p.getName() === label && r.physical.owns(name, p.getOwnerDevice()) === true, "NETWORK_PORT");
        var row = {name:name, port:label, up:read(function () { return p.isPortUp(); }, "boolean"),
            protocol:read(function () { return p.isProtocolUp(); }, "boolean")};
        if (models["@" + name] === "3650-24PS") {
            // Documented values: 0 off, 1 amber, 2 green, 3 blink.
            var light = read(function () { return p.getLightStatus(); }, "number");
            row.light = [0, 1, 2, 3].indexOf(light) < 0 ? null : light;
        }
        return row;
    }
    // Both ends of the three cables and the VLAN 30 gateway. An amber or dark
    // switch port is not ready. An unread light is recorded and not a green one.
    function path() {
        var rows = [], gateway = device(spec.router).getPort(spec.port), address = null;
        plan.links.forEach(function (e) { rows.push(end(e.a, e.pa), end(e.b, e.pb)); });
        if (gateway) {
            check(gateway.getName() === spec.port &&
                r.physical.owns(spec.router, gateway.getOwnerDevice()) === true, "NETWORK_PORT");
            address = read(function () {
                return String(gateway.getIpAddress()) === spec.address &&
                    String(gateway.getSubnetMask()) === spec.mask;
            }, "boolean");
        }
        var lights = rows.filter(function (row) { return row.light !== undefined; });
        return {rows:rows, addressMatch:address,
            green:lights.every(function (row) { return row.light === 2; }),
            ready:address === true && rows.every(function (row) {
                return row.up === true && row.protocol === true && row.light !== 0 && row.light !== 1;
            })};
    }
    function vlan(a) {
        var id = +a.commands[0].slice(5), name = a.commands[1].slice(5), found = 0, same = false;
        try {
            var table = device(a.name).getProcess("VlanManager"), n = table.getVlanCount();
            if (r.physical.owns(a.name, table.getOwnerDevice()) !== true ||
                typeof n !== "number" || n < 1 || n > 4094 || n % 1 !== 0) return "UNOBSERVABLE";
            for (var i = 0; i < n; i++) {
                var row = table.getVlanAt(i);
                if (row.getVlanNumber() !== id) continue;
                found++;
                same = row.getName() === name;
            }
        } catch (unavailable) { return "UNOBSERVABLE"; }
        return found === 1 && same ? "MATCH" : "DRIFT";
    }
    // Compare every setting that has a typed getter. The others were accepted by
    // IOS when sent and stay named as such: pool, trunk VLAN list and STP lines.
    function compare() {
        var wanted = {configure_hostname:"MATCH", create_vlan:"MATCH", configure_access_port:"MATCH",
            configure_trunk:"TRUNK_MODE_ONLY", configure_subinterface:"IP_MASK_ONLY"};
        var different = 0, unread = 0, rows = plan.actions.map(function (a) {
            var code = !wanted[a.kind] ? "ACCEPTED_ONLY" :
                a.kind === "create_vlan" ? vlan(a) : r.config.observe(a).code;
            if (code === "DRIFT") different++;
            else if (wanted[a.kind] && code !== wanted[a.kind]) unread++;
            return {id:a.id, kind:a.kind, code:code};
        });
        return {code:different ? "DIFFERENT" : unread ? "UNREAD" : "MATCH", rows:rows};
    }
    return {path:path, compare:compare};
}

// One poll per runner turn after the last command. No radio is read or written
// before this gate. The path must hold for stp_ms of simulated time without a
// break. That covers two forward delays and one maximum age. No typed getter
// gives the STP state of a port in one VLAN, so this is time and light only.
function cmClosedZone(ipc, plan, a, r, now) {
    var spec = plan.experiment, z = r.zone;
    var net = cmZoneNetwork(ipc, plan, r, function (ok, code) { cmRequire(ok, "ZONE_" + code); });
    if (!z) z = r.zone = {wall:now, last:0, since:null, breaks:0, samples:0};
    cmRequire(!z.done && now >= z.wall, "ZONE_SPENT");
    var sim = ipc.simulation(), t = sim.getCurrentSimTime();
    cmRequire(sim.isSimulationMode() === false && typeof t === "number" && t >= z.last &&
        t < 9007199254740992 && t % 1 === 0, "ZONE_CLOCK");
    z.last = t;
    z.samples++;
    var path = net.path();
    if (!path.ready) {
        if (z.since !== null) z.breaks++;
        z.since = null;
    } else if (z.since === null) z.since = t;
    var waited = z.since === null ? 0 : t - z.since, settled = z.since !== null && waited >= spec.stp_ms;
    if (!settled && now - z.wall < 300000) return null;
    z.done = true;
    var settings = net.compare();
    var code = !settled ? "PATH_NOT_READY" : settings.code === "MATCH" ? "READY" : "SETTINGS_" + settings.code;
    cmClosedRecord(a, "zone-network", {experiment:CM_ZONE_PIN, sim:t, code:code, path:path, settings:settings,
        stp:{waited:waited, breaks:z.breaks, samples:z.samples,
            basis:path.green ? "TIME_AND_LIGHT" : "TIME_ONLY"}, verified:false});
    if (code !== "READY") cmClosedRecord(a, "zone-end", {experiment:CM_ZONE_PIN, sim:t, written:false,
        requests:0, code:"NOT_APPLIED", reason:code, verified:false});
    return {ready:code === "READY"};
}

// AP-01 takes the factory SSID that the four stations already hold. After 30
// seconds each station gets at most one zero displacement request, in plan order.
function cmRadioZone(s, plan, guard, endpoint, observe, time, check, record, ipc, r, assign) {
    var spec = plan.experiment, size = 5, first = 1;
    check(plan.profile === "radio-zone" && spec && spec.access_point === 0 &&
        JSON.stringify([spec.written, spec.requested, spec.zero_delta, spec.pre_ms, spec.aligned_ms, spec.post_ms]) ===
            "[[0],[1,2,3,4],[0,0],[15000,30000],30000,[30000,60000,120000]]" &&
        spec.router === plan.devices[5].name && plan.devices[5].model === "2811" &&
        plan.devices[6].model === "3650-24PS" && plan.devices[7].model === "3650-24PS" &&
        plan.links.length === 3 && plan.modules.length === 3 && plan.actions.length === 20 &&
        r.zone && r.zone.done === true, "ZONE_PLAN");
    var net = cmZoneNetwork(ipc, plan, r, check);
    function log(label, data) {
        guard();
        data.experiment = CM_ZONE_PIN;
        data.sim = time();
        data.verified = false;
        record("zone-" + label, data);
        // The write can outlast the lease or the document. Never rely on the
        // authority read before it.
        guard();
    }
    function done() {
        s.index = size + 2;
        return {done:true,waitMs:20};
    }
    function enter(stage) {
        s.stage = stage;
        s.wall = Date.now();
        return {done:false,waitMs:500};
    }
    // Type and value of one reading. The value never leaves memory.
    function sample(fn) {
        try {
            var v = fn();
            return {type:v === null ? "null" : typeof v, value:v};
        } catch (unavailable) { return {type:"ERROR"}; }
    }
    function same(a, b) {
        return a.type === "string" && b.type === "string" ? a.value === b.value : null;
    }
    // A usable profile SSID is printable, 1 to 32 characters, without padding.
    function usable(v) {
        return v.type === "string" && /^[!-~](?:[ -~]{0,30}[!-~])?$/.test(v.value);
    }
    // Compare by type and equality only. Null means that at least one side could
    // not be read. It is never an inequality.
    function survey(strict) {
        var ssids = [], labels = [], counts = [], setter = {type:"ERROR"}, i;
        function inspect(k) {
            var x = null;
            // After a complete probe an endpoint fault is a conflict, not a gap.
            try { x = endpoint(k); } catch (e) { if (strict) throw e; }
            ssids[k] = sample(function () { return x.proc.getSsid(); });
            if (!k) {
                setter = sample(function () { return x.proc.setSsid; });
                return;
            }
            counts[k] = sample(function () { return x.proc.getProfileCount(); });
            labels[k] = sample(function () { return x.proc.getCurrentProfile().ssid; });
        }
        for (i = 0; i < size; i++) inspect(i);
        var rows = ssids.map(function (v, k) {
            var row = {name:plan.devices[k].name, ssidType:v.type,
                ssidFilled:v.type === "string" ? !!v.value.trim().length : null};
            if (!k) {
                row.equalsSubjectProfile = same(v, labels[first]);
                return row;
            }
            row.oneProfile = counts[k].type === "number" ? counts[k].value === 1 : null;
            row.profileType = labels[k].type;
            row.profileUsable = labels[k].type === "string" ? usable(labels[k]) : null;
            row.ssidEqualsProfile = same(v, labels[k]);
            row.equalsAccessPoint = same(v, ssids[0]);
            row.profileEqualsSubject = same(labels[k], labels[first]);
            return row;
        });
        var own = rows[first], code = "AP_DIFFERENT";
        if (own.ssidType !== "string" || own.profileType !== "string" || own.oneProfile === null)
            code = "CLIENT_UNREADABLE";
        else if (rows[0].ssidType !== "string") code = "AP_UNREADABLE";
        else if (!own.oneProfile) code = "PROFILE_COUNT";
        else if (!own.profileUsable) code = "PROFILE_UNUSABLE";
        else if (!own.ssidEqualsProfile) code = "CLIENT_PROFILE_DIFFERENT";
        else if (rows[0].equalsSubjectProfile) code = "ALIGNED";
        else if (setter.type !== "function") code = "NO_SETTER";
        return {code:code, rows:rows, label:labels[first].value, ap:ssids[0].value};
    }
    // The probe did not qualify. Describe what is readable and change nothing.
    function stop() {
        guard();
        var m = survey(false);
        log("baseline", {code:"PROBE", components:m.code, ready:s.ready, rows:m.rows});
        log("end", {written:false, requests:0, code:"NOT_APPLIED", reason:"PROBE"});
        return done();
    }
    // Every station keeps the measured profile for the whole session.
    function validate() {
        guard();
        for (var k = first; k < size; k++) {
            var c = endpoint(k);
            var label = sample(function () { return c.proc.getCurrentProfile().ssid; });
            var count = sample(function () { return c.proc.getProfileCount(); });
            check(label.type === "string" && label.value === s.factory && c.current === s.factory &&
                count.value === 1, "ZONE_CLIENT");
        }
        var ap = endpoint(0);
        check(ap.current === s.expected[0] && (ap.current === s.factory) === !!s.written, "ZONE_ACCESS_POINT");
        guard();
    }
    function position(i) {
        var d = endpoint(i).device, xy = [d.getGlobalXPhysicalWS(),d.getGlobalYPhysicalWS()];
        check(xy.every(function (n) { return typeof n === "number" && isFinite(n) &&
            n >= 0 && n < 100000000; }), "ZONE_POSITION");
        return JSON.stringify(xy);
    }
    function still() {
        for (var i = 0; i < size; i++) check(position(i) === s.origins[i], "ZONE_POSITION");
    }
    function begin() {
        guard();
        var m = survey(true);
        // Every subsequent endpoint read rechecks the mode pinned at probe.
        if (m.code === "AP_DIFFERENT" && endpoint(0).auth !== endpoint(first).auth) m.code = "MODE_MISMATCH";
        log("baseline", {code:m.code, rows:m.rows});
        var match = [];
        if (m.code === "AP_DIFFERENT") {
            // All four must hold what the first one holds. Null is not a match.
            match = m.rows.slice(first).map(function (row, k) {
                var mode = endpoint(k + first).auth === endpoint(0).auth;
                return {name:row.name, mode:mode, equal:row.oneProfile === null || row.ssidEqualsProfile === null ||
                    row.profileEqualsSubject === null ? null :
                    mode && row.oneProfile && row.ssidEqualsProfile && row.profileEqualsSubject};
            });
            log("match", {equal:match.every(function (row) { return row.equal === true; }), rows:match});
        }
        var reason = m.code !== "AP_DIFFERENT" ? m.code :
            match.some(function (row) { return row.equal === false; }) ? "STATION_DIFFERENT" :
            match.some(function (row) { return row.equal !== true; }) ? "STATION_UNREAD" : "";
        if (reason) {
            log("end", {written:false, requests:0, code:"NOT_APPLIED", reason:reason});
            return done();
        }
        s.factory = m.label;
        s.expected = [m.ap, m.label, m.label, m.label, m.label];
        s.veto = !!s.probeSignal;
        s.origins = [];
        for (var i = 0; i < size; i++) s.origins[i] = position(i);
        s.asked = [];
        s.answers = [];
        s.before = [];
        s.cuts = [[], [], [], []];
        s.next = first;
        look("baseline");
        s.index = size;
        s.since = time();
        return enter("first");
    }
    // Detection and association stay apart. A listed network or a strength is
    // detection only. Neither an unread value nor a zero is a connection.
    function look(stage, silent) {
        still();
        validate();
        var complete = observe(stage, silent), path = net.path();
        validate();
        still();
        var now = {associated:false, detected:false, unknown:!complete, route:path.ready}, clients = [];
        s.seen = s.reading.rows.map(function (row, i) {
            var d = row.diagnostics, b = s.baseline.rows[i].diagnostics;
            check(row.ssidMatch, "ZONE_SSID");
            check(d.powered && d.portPower && row.wireless && d.x !== null && d.y !== null &&
                d.x === b.x && d.y === b.y, "ZONE_DRIFT");
            // An AP or a station not yet asked keeps its radio settings.
            if (!s.asked[i] && ["getRadioBand", "getStandardChannel", "getNetworkType"].some(function (key) {
                return d[key] !== b[key];
            })) s.changed = true;
            var gap = !d.isPortUp || !d.isProtocolUp || row.receivers === null;
            if (!i) {
                now.unknown = now.unknown || gap;
                return {gap:gap};
            }
            gap = gap || row.current === "UNKNOWN" || d.getCurrentNetworkCount === null || !d.ipKnown ||
                d.getProfileCount !== 1 || d.factoryProfile !== true || d.profileStrength === null;
            var joined = row.receivers > 0 || !/^(EMPTY|UNKNOWN)$/.test(row.current) ||
                /^(POOL|OTHER)$/.test(d.ipState);
            var detected = d.getCurrentNetworkCount > 0 || (d.profileStrength !== null && d.profileStrength !== 0);
            if (row.current === "OTHER" || d.ipState === "OTHER") s.foreign = true;
            if (joined && !s.asked[i]) s.before[i] = true;
            now.associated = now.associated || joined;
            now.detected = now.detected || detected;
            // DHCP off is a gap before the write. Later it only shows as no address.
            now.unknown = now.unknown || gap || d.dhcpPort !== true || d.dhcpProfile !== true;
            clients.push({name:row.name, associated:joined, detected:detected, unknown:gap,
                ipChanged:d.ipState !== b.ipState});
            return {gap:gap, joined:joined, detected:detected,
                foreign:row.current === "OTHER" || d.ipState === "OTHER"};
        });
        // Before the write any activity, gap or path fault is final.
        if (!s.written && (now.associated || now.detected || now.unknown || !now.route)) s.veto = true;
        if (!now.route || s.seen[0].gap) s.pathGap = true;
        s.now = now;
        if (!silent) log(stage === "baseline" ? "initial" : stage, {path:path, clients:clients, now:now});
    }
    function align() {
        check(!s.decided && !s.written, "ZONE_SPENT");
        s.decided = true;
        var settings = {code:"SKIPPED"};
        if (!s.veto) {
            log("write-intent", {name:plan.devices[0].name, method:"setSsid", source:"SUBJECT_PROFILE"});
            settings = net.compare();
            look("ready");
            look("verify", true);
        }
        if (s.veto || s.changed || settings.code !== "MATCH") {
            log("end", {written:false, requests:0, code:"NOT_APPLIED",
                reason:s.veto || s.changed ? "PRIOR_ACTIVITY_OR_UNCERTAINTY" : "SETTINGS_" + settings.code});
            return done();
        }
        // The pilot owns the single SSID call, its journal and the readback.
        assign(0, s.factory, validate);
        s.written = true;
        s.expected[0] = s.factory;
        look("immediate");
        return enter("aligned");
    }
    // A station that was already asked may join or be between states. That
    // never withholds the request of the next one. Anything else does.
    function held() {
        if (s.foreign) return "OUTSIDE_A";
        if (s.changed) return "CONTROL_CHANGED";
        for (var i = first; i < size; i++)
            if (!s.asked[i] && (s.seen[i].joined || s.before[i])) return "ASSOCIATION";
        if (s.veto || !s.now.route) return "UNCERTAINTY";
        return s.seen.some(function (row, k) { return row.gap && !s.asked[k]; }) ? "UNCERTAINTY" : "";
    }
    function settle(reason) {
        if (reason) {
            // With nothing issued the windows still need an anchor.
            if (!s.answers.length) s.since = time();
            log("requests-held", {reason:reason, next:plan.devices[s.next].name, issued:s.answers.length, anchor:s.since});
            s.held = reason;
        }
        look("after");
        return enter("early");
    }
    // One station per turn. Each index is spent before its call and never again.
    function ask() {
        var i = s.next;
        check(s.written && i >= first && i < size && !s.asked[i] && s.answers.length === i - first, "ZONE_SPENT");
        var reason = held();
        if (!reason) {
            log("request-intent-" + i, {name:plan.devices[i].name, delta:[0,0]});
            look("gate-" + i);
            reason = held();
        }
        if (!reason) {
            look("recheck-" + i, true);
            reason = held();
        }
        if (reason) return settle(reason);
        var station = endpoint(i).device;
        check(typeof station.moveByInPhysicalWS === "function", "ZONE_API");
        validate();
        s.asked[i] = true;
        var answer = station.moveByInPhysicalWS(0, 0);
        guard();
        s.since = time();
        s.answers.push(typeof answer === "boolean" ? answer : null);
        log("request-returned-" + i, {returned:s.answers[i - first], still:position(i) === s.origins[i], appliedAt:s.since});
        still();
        s.next++;
        return s.next === size ? settle("") : enter("asking");
    }
    function verdict(i) {
        var row = s.reading.rows[i], v = s.seen[i];
        if (v.gap) return "UNKNOWN";
        if (v.foreign) return "FOREIGN";
        if (row.current === "MATCH" && row.receivers === 1 && row.diagnostics.ipState === "POOL") return "JOINED";
        return v.joined ? "PARTIAL" : v.detected ? "DETECTED" : "NONE";
    }
    // One command for the whole session.
    function leases() {
        check(!s.queried, "ZONE_QUERY");
        s.queried = true;
        log("query-intent", {name:spec.router});
        var text;
        try { text = r.config._leases(spec.router); }
        catch (e) {
            if (e && /^IOS_(INCOMPLETE|REJECTED|HISTORY|NOT_IDLE|STATE|BUSY|UNAVAILABLE)$/.test(e.message))
                return {code:"UNOBSERVABLE", reason:e.message};
            throw e;
        }
        var stations = [];
        for (var i = first; i < size; i++) {
            var x = endpoint(i), ip = "";
            try { ip = String(x.port.getIpAddress()); } catch (unavailable) {}
            stations.push({name:plan.devices[i].name, mac:x.address, ip:ip});
        }
        return cmRadioLeases(text, spec.router, stations, spec);
    }
    function conclude() {
        // Configuration getters come first. A refused query closes that reader.
        var settings = net.compare(), table = leases();
        log("leases", table);
        validate();
        still();
        var known = (table.code === "LEASES" || table.code === "EMPTY_TABLE") &&
            table.foreign === 0 && table.header === 2 && table.odd === 0;
        var clients = s.cuts.map(function (cuts, k) {
            var i = k + first, lease = known ? table.rows[k].lease : "UNKNOWN", last = cuts[2];
            return {name:plan.devices[i].name, requested:!!s.asked[i],
                returned:s.answers[k] === undefined ? null : s.answers[k],
                beforeRequest:!!s.before[i], cuts:cuts, lease:lease,
                stable:cuts.every(function (v) { return v === "JOINED"; }),
                outcome:last !== "JOINED" ? last : lease === "MATCH" ? "SERVICE" : known ? "PARTIAL" : "UNKNOWN"};
        });
        var served = clients.filter(function (c) { return c.outcome === "SERVICE"; });
        var path = net.path();
        var code = s.held ? "HELD" : s.foreign || s.changed ? "CONTROL_CHANGED" :
            !known || s.pathGap || !path.ready || settings.code !== "MATCH" ||
                clients.some(function (c) { return c.outcome === "UNKNOWN"; }) ? "INCONCLUSIVE" :
            served.length === 4 && served.every(function (c) { return c.stable && !c.beforeRequest; }) ? "ALL_FOUR" :
            served.length ? "SOME" : "NO_SERVICE";
        log("end", {written:true, requests:s.answers.length, held:s.held || null, services:served.length,
            code:code, clients:clients, path:path, settings:settings.code, reason:"OBSERVED"});
        return done();
    }
    function advance(t) {
        var stage = s.stage, due = {first:spec.pre_ms[0], second:spec.pre_ms[1], aligned:spec.aligned_ms,
            asking:0, early:spec.post_ms[0], middle:spec.post_ms[1], late:spec.post_ms[2]};
        check(due[stage] !== undefined && Date.now() - s.wall < 180000, "ZONE_TIMEOUT");
        if (stage === "asking") return ask();
        if (t - s.since < due[stage] || (stage === "second" && t - s.first < spec.pre_ms[0]))
            return {done:false,waitMs:500};
        look(stage);
        if (stage === "first") {
            s.first = s.reading.start;
            return enter("second");
        }
        if (stage === "second") return align();
        if (stage === "aligned") return ask();
        s.cuts.forEach(function (cuts, k) { cuts.push(verdict(k + first)); });
        return stage === "late" ? conclude() : enter(stage === "early" ? "middle" : "late");
    }
    return {pin:CM_ZONE_PIN, begin:begin, stop:stop, advance:advance};
}
