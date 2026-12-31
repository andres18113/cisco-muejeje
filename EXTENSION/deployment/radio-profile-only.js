// Loaded only for the pinned radio-profile-only plan. One zero-delta request
// precedes the conditional profile write. No channel, power or AP change.
// Security strings are always sent empty. Never read or record existing ones.
function cmRadioProfileOnly(s, plan, guard, endpoint, observe, time, check, record, ipc, r) {
    var pin = "a70d5c3f907c177a44a1ae46ecb6597a2403453a3a5947cd568902a81c8926b9";
    var spec = plan.experiment, router = plan.devices[8], wire = plan.links[0];
    check(spec && spec.subject === 2 && spec.reference === 7 && spec.access_point === 0 &&
        JSON.stringify(spec.zero_delta) === "[0,0]" && spec.settle_ms === 15000 && router && wire && router.name === spec.router &&
        router.model === "2811" && router.type === 0 &&
        plan.links.length === 1 && plan.actions.length === 3 && wire.type === 8101 &&
        wire.a === router.name && wire.pa === "FastEthernet0/0" &&
        wire.b === plan.devices[0].name && wire.pb === "Port 0", "PROFILE_PLAN");
    // Simulated time since the call. These three stages only observe.
    var due = {confirm:30000, early:30000, middle:60000, late:120000};

    function log(label, data) {
        guard();
        data.experiment = pin;
        data.sim = time();
        data.verified = false;
        record("profile-" + label, data);
        // The write can outlast the lease or the document. Never rely on the
        // authority read before it.
        guard();
    }
    function wait(stage) {
        s.index = 8;
        s.stage = stage;
        s.wall = Date.now();
        if (stage !== "middle" && stage !== "late") s.since = time();
        return {done:false, waitMs:500};
    }
    function confirm() { return wait("confirm"); }
    function flag(fn) {
        try {
            var v = fn();
            return typeof v === "boolean" ? v : null;
        } catch (unavailable) { return null; }
    }
    function gateway() {
        var d = ipc.network().getDevice(router.name);
        check(r.physical.owns(router.name, d) === true && d.getModel() === "2811", "GATEWAY");
        var port = d.getPort(wire.pa), up = endpoint(0).device.getPort(wire.pb);
        check(port && port.getName() === wire.pa &&
            r.physical.owns(router.name, port.getOwnerDevice()) === true &&
            up && up.getName() === wire.pb &&
            r.physical.owns(wire.b, up.getOwnerDevice()) === true, "GATEWAY");
        return {
            routerUp:flag(function () { return port.isPortUp(); }),
            routerProtocol:flag(function () { return port.isProtocolUp(); }),
            addressMatch:flag(function () { return String(port.getIpAddress()) === spec.address; }),
            uplinkUp:flag(function () { return up.isPortUp(); }),
            uplinkProtocol:flag(function () { return up.isProtocolUp(); })
        };
    }
    // One command for the whole session, also after a stop without the call.
    function leases() {
        log("query-intent", {name:router.name});
        var text;
        try { text = r.config._leases(router.name); }
        catch (e) {
            if (e && /^IOS_(INCOMPLETE|REJECTED|HISTORY|NOT_IDLE|STATE|BUSY|UNAVAILABLE)$/.test(e.message))
                return {code:"UNOBSERVABLE", reason:e.message};
            throw e;
        }
        var stations = [];
        for (var i = 2; i < 8; i++) {
            var x = endpoint(i), ip = "";
            try { ip = String(x.port.getIpAddress()); } catch (unavailable) {}
            stations.push({name:plan.devices[i].name, mac:x.address, ip:ip});
        }
        return cmRadioLeases(text, router.name, stations, spec);
    }
    function signal(row) {
        return row.receiversA > 0 || row.receiversB > 0 || /^(A|B|OTHER)$/.test(row.current) ||
            /^(POOL|OTHER)$/.test(row.diagnostics.ipState);
    }
    function positive() {
        return s.reading.rows.some(function (row, i) {
            return i < 2 ? row.receiversA > 0 || row.receiversB > 0 : signal(row);
        });
    }
    // Everything that must stay still. After the call the radio fields of the
    // subject may follow its AP, so only its power and position stay fixed.
    function constants(i) {
        var keys = ["powered", "portPower", "x", "y"];
        if (i !== 2 || !s.called) keys.push("getRadioBand", "getStandardChannel", "getNetworkType");
        if (i < 2) keys.push("ssidBroadcast", "macFilter", "macFilterAllows", "macFilterCount");
        return keys;
    }
    function moved() {
        return s.reading.rows.some(function (row, i) {
            return constants(i).some(function (key) {
                return row.diagnostics[key] !== s.baseline.rows[i].diagnostics[key];
            });
        });
    }
    function readdressed() {
        return s.reading.rows.some(function (row, i) {
            var now = row.diagnostics, then = s.baseline.rows[i].diagnostics;
            return i >= 2 && (now.dhcpPort !== then.dhcpPort || now.dhcpProfile !== then.dhcpProfile);
        });
    }
    function eligible() {
        return s.reading.rows.every(function (row, i) {
            var d = row.diagnostics;
            return row.ssidMatch === true && row.wireless === true &&
                row.receiversA === 0 && row.receiversB === 0 &&
                d.powered === true && d.portPower === true &&
                d.isPortUp === true && d.isProtocolUp === true &&
                (i < 2 || row.current === "EMPTY") &&
                (i !== 2 || /^(NONE|EMPTY|LINK_LOCAL)$/.test(d.ipState));
        });
    }
    function objection() {
        return moved() ? "CONSTANT_CHANGED" : readdressed() ? "DHCP_CHANGED" :
            !eligible() ? "INELIGIBLE" : "";
    }
    // Judge every cut after the SSID changes, not only the last. An unread
    // value is a gap. It is neither a change nor a zero.
    function look(stage, recheck) {
        observe(stage, recheck);
        var t = s.trace || (s.trace = {gaps:0, unread:[], control:false, moved:false,
            dhcp:false, nearA:0, nearB:false, addressed:false, other:false});
        function gap(i, key) {
            t.gaps++;
            if (t.unread.length < 20) t.unread.push(stage + "/" + i + "/" + key);
        }
        s.reading.rows.forEach(function (row, i) {
            var d = row.diagnostics, base = s.baseline.rows[i].diagnostics;
            function same(keys, then, label) {
                keys.forEach(function (key) {
                    if (d[key] === null || d[key] === "UNKNOWN" || then[key] === null ||
                        then[key] === "UNKNOWN") gap(i, key);
                    else if ((s.called || label === "control") && d[key] !== then[key]) t[label] = true;
                });
            }
            same(constants(i), base, "moved");
            ["receiversA", "receiversB"].forEach(function (key) { if (row[key] === null) gap(i, key); });
            if (i < 2) {
                if (row.receiversA > 0 || row.receiversB > 0) t.control = true;
                return;
            }
            same(["dhcpPort", "dhcpProfile"], base, "dhcp");
            if (row.current === "UNKNOWN") gap(i, "current");
            if (d.ipKnown !== true) gap(i, "ipState");
            if (i > 2) {
                if (signal(row) || d.getCurrentNetworkCount !== 0) t.control = true;
                same(["profileSsid", "getProfileCount"],
                    s.zeroBaseline ? s.zeroBaseline.rows[i].diagnostics : d, "control");
            }
        });
        if (!s.called) {
            s.before = s.reading;
            return;
        }
        var own = s.reading.rows[2];
        if (own.receiversA > 0) t.nearA++;
        if (own.receiversB > 0) t.nearB = true;
        if (/^(B|OTHER|ZERO)$/.test(own.current)) t.other = true;
        if (/^(POOL|OTHER)$/.test(own.diagnostics.ipState)) t.addressed = true;
    }
    // Two separate readings. The AP receivers never fill in for the router
    // table, and the table never fills in for the receivers.
    function radio() {
        var t = s.trace, own = s.reading.rows[2];
        if (!s.called || own.receiversA === null || own.receiversB === null) return "UNKNOWN";
        if (t.nearB) return t.nearA ? "BOTH" : "B";
        return own.receiversA > 0 ? "A" : t.nearA ? "LOST_A" : "NONE";
    }
    function leased(table) {
        return table.code === "LEASES" || table.code === "EMPTY_TABLE" ? table.rows[0].lease : "UNREAD";
    }
    function ready(path) {
        return path.routerUp === true && path.routerProtocol === true &&
            path.addressMatch === true && path.uplinkUp === true;
    }
    // A fixed label, never a verification. An echo of the written profile or
    // the current AP of CAM-01 alone cannot reach any positive outcome.
    function outcome(reason, table, path) {
        if (!s.called) return "NOT_TESTED";
        var t = s.trace, lease = leased(table), near = radio();
        if (t.moved || t.dhcp) return "NOT_ISOLATED";
        if (t.control || (lease !== "UNREAD" && table.rows.some(function (row, i) {
            return i > 0 && row.lease !== "NONE";
        }))) return "CONTROL_CHANGED";
        if (reason !== "OBSERVED" || t.gaps || t.other || table.foreign ||
            !ready(path)) return "INCONCLUSIVE";
        if (lease === "MATCH") return near === "A" ? "SUBJECT_LEASE" :
            near === "NONE" ? "LEASE_WITHOUT_RECEIVER" : "INCONCLUSIVE";
        if (lease !== "NONE" || t.addressed) return "INCONCLUSIVE";
        return near === "A" ? "SUBJECT_RADIO_ONLY" : near === "NONE" ? "NO_EFFECT" : "INCONCLUSIVE";
    }
    function finish(reason) {
        s.index = 10;
        var table = reason === "GATEWAY_NOT_READY" ? {code:"SKIPPED"} : leases(), path = {};
        log("leases", table);
        if (s.called) {
            // The route must still hold after the only query.
            path = gateway();
            log("gateway-end", path);
        }
        var end = {reason:reason, stage:s.stage || "baseline", called:s.called === true,
            outcome:outcome(reason, table, path)};
        if (s.called) {
            end.lease = leased(table);
            end.radio = radio();
            end.route = ready(path);
        }
        if (s.trace) {
            end.gaps = s.trace.gaps;
            end.unread = s.trace.unread;
        }
        log("end", end);
        return {done:true, waitMs:20};
    }
    // The stop code, or the exact arguments in memory for this tick only. The
    // untouched CAM-02 of the same model shows what a factory profile holds.
    function subject() {
        var x = endpoint(2), twin = endpoint(7), ap = endpoint(0);
        if (typeof x.proc.setCurrentProfileStringIPs !== "function") return {skip:"NO_METHOD"};
        var own = cmRadioFactory(x.proc), other = cmRadioFactory(twin.proc);
        if (own.skip || other.skip) return {skip:own.skip || "REFERENCE_" + other.skip};
        if (JSON.stringify(own.shape) !== JSON.stringify(other.shape)) return {skip:"NOT_FACTORY"};
        if (own.ssid === x.current || own.ssid === twin.current) return {skip:"PROFILE_PRESET"};
        if (own.dhcp !== true || flag(function () { return x.port.isDhcpClientOn(); }) !== true)
            return {skip:"DHCP_OFF"};
        if (own.type !== x.proc.getNetworkType()) return {skip:"NETWORK_TYPE"};
        var bssid = ap.port.getMacAddress();
        if (cmRadioMac(bssid) !== ap.address || ap.address === endpoint(1).address)
            return {skip:"AP_MAC"};
        return {name:own.name, ssid:x.current, type:own.type, bssid:bssid, auth:own.auth,
            dhcp6:own.dhcp6, ip:own.ip};
    }
    function position() {
        var d = endpoint(2).device, xy = [d.getGlobalXPhysicalWS(), d.getGlobalYPhysicalWS()];
        check(xy.every(function (v) {
            return typeof v === "number" && isFinite(v) && v >= 0 && v <= 100000000;
        }), "ZERO_POSITION");
        return xy;
    }
    function stationary() {
        check(JSON.stringify(position()) === JSON.stringify(s.origin), "ZERO_DRIFT");
    }
    function priorNetwork() {
        return s.reading.rows.some(function (row, i) {
            return i >= 2 && row.diagnostics.getCurrentNetworkCount !== 0;
        });
    }
    function zero() {
        guard();
        check(!s.zeroIssued && !s.called && s.index === 8, "ZERO_ORDER");
        s.origin = position();
        log("zero-intent", {name:plan.devices[2].name, delta:[0,0], before:s.origin});
        guard();
        look("zero-gate");
        s.zeroBaseline = s.reading;
        stationary();
        guard();
        if (positive()) return confirm();
        if (priorNetwork()) return finish("PRIOR_NETWORK");
        var reason = objection();
        if (reason) return finish(reason);
        look("zero-recheck", true);
        stationary();
        guard();
        if (positive()) return confirm();
        if (priorNetwork()) return finish("PRIOR_NETWORK");
        reason = objection();
        if (reason) return finish(reason);
        var camera = endpoint(2).device;
        check(typeof camera.moveByInPhysicalWS === "function", "ZERO_API");
        check(time() - s.since < spec.settle_ms, "ZERO_LATE");
        guard();
        s.zeroIssued = true;
        var result = camera.moveByInPhysicalWS(0, 0);
        guard();
        s.since = time();
        var after = position();
        log("zero-returned", {returned:typeof result === "boolean" ? result : null, after:after});
        check(JSON.stringify(after) === JSON.stringify(s.origin), "ZERO_DRIFT");
        stationary();
        look("zero-immediate");
        guard();
        if (positive()) return confirm();
        reason = objection();
        if (reason) return finish(reason);
        s.zeroObserved = true;
        return {done:false, waitMs:20};
    }
    function detected() {
        var d = s.reading.rows[2].diagnostics;
        return d.getCurrentNetworkCount === 1 && d.networks.length === 1 &&
            d.networks[0].ssid === "A" && d.networks[0].bssid === "A";
    }
    function gate() {
        if (!s.zeroObserved || !detected()) return "NO_DETECTION_A";
        if (s.trace.gaps || s.trace.control) return "CONTROL_UNCERTAIN";
        if (!ready(gateway())) return "GATEWAY_NOT_READY";
        stationary();
        return "";
    }
    // Cisco's Java reference for 9.0.0.0 names these fifteen parameters in this
    // order: name, ssid, netType, macAddress, authType, encryptType, wepKey,
    // userId, password, bDHCPOn, bDHCPv6On, ipAddress, subnet, gateway, DNS.
    function associate() {
        var v = subject();
        if (v.skip) return finish(v.skip);
        var blocked = gate();
        if (blocked) return finish(blocked);
        log("call-intent", {name:plan.devices[2].name, method:"setCurrentProfileStringIPs",
            ap:"A", type:v.type, auth:v.auth, enc:0, dhcp:true, dhcp6:v.dhcp6});
        // Reread all stations after the durable intent. An intent can still be
        // cancelled and can never authorize a replay.
        look("gate-call");
        guard();
        var reason = positive() ? "SIGNAL" : objection() || gate();
        if (!reason) {
            // The journal can yield to simulation. Check again without another write.
            look("call-recheck", true);
            guard();
            reason = positive() ? "SIGNAL" : objection() || gate();
        }
        if (reason) {
            log("call-cancelled", {reason:reason});
            return reason === "SIGNAL" ? confirm() : finish(reason);
        }
        check(JSON.stringify(subject()) === JSON.stringify(v), "PROFILE_DRIFT");
        check(s.called !== true, "SPENT");
        var proc = endpoint(2).proc;
        guard();
        s.called = true;
        var returned = proc.setCurrentProfileStringIPs(v.name, v.ssid, v.type, v.bssid, v.auth, 0,
            "", "", "", true, v.dhcp6, v.ip[0], v.ip[1], v.ip[2], v.ip[3]);
        guard();
        s.accepted = returned === true;
        log("call-returned", {returned:typeof returned === "boolean" ? returned : null});
        var next = wait("early");
        look("returned"); // May only repeat what was just written.
        return next;
    }
    function advance(t) {
        var stage = s.stage || "first", elapsed = Date.now() - s.wall;
        check(elapsed >= 0, "PROFILE_CLOCK");
        if (elapsed >= 150000) return finish("TIMEOUT_" + stage);
        if (t - s.since < (due[stage] || spec.settle_ms)) return {done:false, waitMs:500};
        s.stage = stage;
        look(stage);
        if (s.zeroIssued) stationary();
        if (stage === "confirm") return finish("SIGNAL_WITHOUT_PROFILE");
        if (stage === "early") return wait("middle");
        if (stage === "middle") return wait("late");
        if (stage === "late") {
            return finish(!s.accepted ? "SETTER_NOT_TRUE" : s.trace.moved ? "CONSTANT_CHANGED" :
                s.trace.dhcp ? "DHCP_CHANGED" :
                s.reading.rows[2].diagnostics.getProfileCount !== 1 ? "PROFILE_COUNT_CHANGED" : "OBSERVED");
        }
        check((stage === "first" || stage === "second") && !s.called, "PHASE");
        if (positive()) return confirm();
        var stop = objection();
        if (stop) return finish(stop);
        var path = gateway();
        log("gateway-" + stage, path);
        if (!ready(path)) return finish("GATEWAY_NOT_READY");
        if (stage === "second") return associate();
        var early = subject();
        return early.skip ? finish(early.skip) : wait("second");
    }
    return {pin:pin, zero:zero, positive:positive, confirm:confirm, advance:advance};
}

function cmRadioMac(v) {
    return typeof v === "string" &&
        /^(?:[0-9a-f]{12}|[0-9a-f]{4}(?:\.[0-9a-f]{4}){2}|[0-9a-f]{2}(?::[0-9a-f]{2}){5}|[0-9a-f]{2}(?:-[0-9a-f]{2}){5})$/i.test(v) ?
        v.replace(/[.:-]/g, "").toLowerCase() : "";
}
function cmRadioIp(v) {
    return typeof v === "string" && /^\d{1,3}(\.\d{1,3}){3}$/.test(v) &&
        v.split(".").every(function (n) { return String(+n) === n && +n < 256; }) ? v : "";
}
function cmRadioPool(v, spec) {
    function bits(ip) {
        return ip.split(".").reduce(function (n, part) { return n * 256 + Number(part); }, 0);
    }
    return !!cmRadioIp(v) && bits(v) >= bits(spec.first) && bits(v) <= bits(spec.last);
}

// Named fields only. The struct also holds a key, a user and a password. Do
// not enumerate, copy or serialize it.
function cmRadioFactory(proc) {
    try {
        if (proc.getProfileCount() !== 1) return {skip:"PROFILE_COUNT"};
        var p = proc.getCurrentProfile();
        if (!p) return {skip:"PROFILE_UNREADABLE"};
        var out = {name:p.name, ssid:p.ssid, type:p.networkType, auth:p.authenType,
            dhcp:p.isDhcpEnabled, dhcp6:p.isDhcpv6Enabled};
        if (typeof out.name !== "string" || !/^[ -~]{1,64}$/.test(out.name) ||
            typeof out.ssid !== "string" || typeof out.dhcp !== "boolean" ||
            typeof out.dhcp6 !== "boolean") return {skip:"PROFILE_UNREADABLE"};
        if (!(out.type >= 1 && out.type <= 7 && out.type % 1 === 0)) return {skip:"NETWORK_TYPE"};
        if ((out.auth !== 0 && out.auth !== 6) || proc.getEncryptType() !== 0) return {skip:"SECURITY"};
        out.ip = [String(p.ipAddress), String(p.subnetMask), String(p.defaultGateway), String(p.dnsServer)];
        if (!out.ip.every(cmRadioIp)) return {skip:"PROFILE_ADDRESS"};
        out.shape = [out.ssid, out.type, out.auth, out.dhcp, out.dhcp6, out.ip];
        return out;
    } catch (unavailable) { return {skip:"PROFILE_UNREADABLE"}; }
}

// Labels, flags and numbers only. No address, SSID or profile name leaves here.
function cmProfileOnlyRow(x, station, a, b, labels, spec, out) {
    function read(fn, type) {
        try {
            var v = fn();
            return typeof v === type && (type !== "number" || isFinite(v)) ? v : null;
        } catch (unavailable) { return null; }
    }
    function bssid(fn) {
        var v = cmRadioMac(read(fn, "string"));
        return !v ? "UNKNOWN" : v === "000000000000" ? "ZERO" : v === a ? "A" : v === b ? "B" : "OTHER";
    }
    function label(fn) {
        var v = read(fn, "string");
        return v === null ? "UNKNOWN" : v === labels[0] ? "A" : v === labels[1] ? "B" : "OTHER";
    }
    if (!station) {
        out.ssidBroadcast = read(function () { return x.proc.isSsidBrdCastEnabled(); }, "boolean");
        out.macFilter = read(function () { return x.proc.isMacFilterEnabled(); }, "boolean");
        out.macFilterAllows = read(function () { return x.proc.isAccessAllowed(); }, "boolean");
        out.macFilterCount = read(function () { return x.proc.getMacAddressCount(); }, "number");
        return;
    }
    // Compare each current profile with the SSID just read from the same client.
    out.getProfileCount = read(function () { return x.proc.getProfileCount(); }, "number");
    var own = read(function () { return x.proc.getCurrentProfile().ssid; }, "string");
    out.profileSsid = own === null ? "UNKNOWN" : own === x.current ? "MATCH" : "DIFFERENT";
    out.profileNetworkType = read(function () { return x.proc.getCurrentProfile().networkType; }, "number");
    out.profileStrength = read(function () { return x.proc.getCurrentProfile().strength; }, "number");
    out.dhcpPort = read(function () { return x.port.isDhcpClientOn(); }, "boolean");
    out.dhcpProfile = read(function () { return x.proc.getCurrentProfile().isDhcpEnabled; }, "boolean");
    out.profileBssid = bssid(function () { return x.proc.getCurrentProfile().macAddress; });
    out.ipState = "UNKNOWN";
    out.ipKnown = false;
    try {
        var ip = x.port.getIpAddress();
        if (ip === undefined || ip === null || ip === "") out.ipState = "EMPTY";
        else if (cmRadioIp(ip = String(ip))) out.ipState = ip === "0.0.0.0" ? "NONE" :
            /^169\.254\./.test(ip) ? "LINK_LOCAL" : cmRadioPool(ip, spec) ? "POOL" : "OTHER";
        // A getter can return nothing. That is no evidence of a missing address.
        out.ipKnown = ip === "" || !!cmRadioIp(ip);
    } catch (unavailable) {}
    out.networks = [];
    for (var j = 0; j < 2 && j < out.getCurrentNetworkCount; j++) {
        var net = null;
        try { net = x.proc.getCurrentNetworkAt(j); } catch (unread) {}
        out.networks.push({
            ssid:label(function () { return net.ssid; }),
            bssid:bssid(function () { return net.macAddress; }),
            strength:read(function () { return net.strength; }, "number"),
            type:read(function () { return net.networkType; }, "number")
        });
    }
}

// Every historical 2811 capture on this build has the same two header lines,
// then one Automatic line per lease. No empty table was ever captured, so a
// reply without lines stays apart from a complete header without leases. A
// partial table keeps what it showed and never counts as a reading.
function cmRadioLeases(text, host, stations, spec, otherPool) {
    var command = "show ip dhcp binding", header = 0, rows = [], seen = {}, odd = 0, any = false;
    text.split(/\r\n?|\n/).forEach(function (raw) {
        var line = raw.trim();
        if (!line || line === command || line === host + "#" + command || line === host + "#" ||
            /^%[A-Z][A-Z0-9_]*-\d+-[A-Z0-9_]+\s*:/.test(line)) return;
        any = true;
        if (header === 0 && /^IP address\s+Client-ID\/\s+Lease expiration\s+Type$/.test(line)) { header = 1; return; }
        if (header === 1 && line === "Hardware address") { header = 2; return; }
        if (header !== 2) odd++;
        var m = /^(\d{1,3}(?:\.\d{1,3}){3})\s+([0-9a-fA-F.]+)\s+\S.*?\s+Automatic$/.exec(line);
        var id = m ? m[2].replace(/\./g, "").toLowerCase().replace(/^01(?=[0-9a-f]{12}$)/, "") : "";
        if (!m || !cmRadioIp(m[1]) || !/^[0-9a-f]{12}$/.test(id) ||
            seen["i" + m[1]] || seen["m" + id]) {
            odd++;
            return;
        }
        seen["i" + m[1]] = seen["m" + id] = true;
        // Only the full deployment has additional approved pools. Keep
        // their rows in the duplicate checks but out of the CCTV count.
        if (!otherPool || !otherPool(m[1], id)) rows.push({ip:m[1], mac:id});
    });
    if (!any) return {code:"NO_LINES"};
    var known = 0, result = stations.map(function (station) {
        var lease = rows.filter(function (row) { return row.mac === station.mac; })[0];
        if (lease) known++;
        return {name:station.name, lease:!lease ? "NONE" :
            lease.ip === station.ip && cmRadioPool(lease.ip, spec) ? "MATCH" : "OTHER"};
    });
    return {code:header !== 2 || odd ? "PARTIAL" : rows.length ? "LEASES" : "EMPTY_TABLE",
        header:header, odd:odd, total:rows.length, foreign:rows.length - known, rows:result};
}
