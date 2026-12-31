// Loaded only for the pinned radio-align and radio-six plans. AP-01 takes the factory profile
// SSID that CAM-01 already holds. No station, AP-02 or profile write exists here.
function cmRadioAlign(s, plan, guard, endpoint, observe, time, check, record, ipc, r, assign, pinned) {
    var pin = pinned || "3a5ca8f7af8e784274523636e76110df663ed2fca46621dad8f8587b69bf0510";
    var spec = plan.experiment, router = plan.devices[8], wire = plan.links[0];
    check(spec && spec.subject === 2 && spec.access_point === 0 && spec.control_ap === 1 &&
        JSON.stringify(spec.written) === "[0]" && JSON.stringify(spec.pre_ms) === "[15000,30000]" &&
        spec.aligned_ms === 30000 && JSON.stringify(spec.post_ms) === "[30000,60000,120000]" &&
        JSON.stringify(spec.zero_delta) === "[0,0]" && router && wire && router.name === spec.router &&
        router.model === "2811" && router.type === 0 &&
        plan.links.length === 1 && plan.actions.length === 3 && wire.type === 8101 &&
        wire.a === router.name && wire.pa === "FastEthernet0/0" &&
        wire.b === plan.devices[0].name && wire.pb === "Port 0", "PROFILE_PLAN");
    function log(label, data) {
        guard();
        data.experiment = pin;
        data.sim = time();
        data.verified = false;
        record((pinned ? "six-" : "align-") + label, data);
        // The write can outlast the lease or the document. Never rely on the
        // authority read before it.
        guard();
    }
    function done() {
        s.index = 10;
        return {done:true,waitMs:20};
    }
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
    // One command for the whole session.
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
    // Compare components by type and equality only. Null means that at least one
    // side could not be read. It is never an inequality.
    function survey(strict) {
        var ssids = [], labels = [], counts = [], setter = {type:"ERROR"}, i;
        function inspect(k) {
            var x = null;
            // After a complete probe an endpoint fault is a conflict, not a gap.
            try { x = endpoint(k); } catch (e) { if (strict) throw e; }
            ssids[k] = sample(function () { return x.proc.getSsid(); });
            if (!k) setter = sample(function () { return x.proc.setSsid; });
            if (k < 2) return;
            counts[k] = sample(function () { return x.proc.getProfileCount(); });
            labels[k] = sample(function () { return x.proc.getCurrentProfile().ssid; });
        }
        for (i = 0; i < 8; i++) inspect(i);
        var rows = ssids.map(function (v, k) {
            var row = {name:plan.devices[k].name, ssidType:v.type,
                ssidFilled:v.type === "string" ? !!v.value.trim().length : null};
            if (k < 2) {
                row.equalsSubjectProfile = same(v, labels[2]);
                return row;
            }
            row.countType = counts[k].type;
            row.oneProfile = counts[k].type === "number" ? counts[k].value === 1 : null;
            row.profileType = labels[k].type;
            row.profileUsable = labels[k].type === "string" ? usable(labels[k]) : null;
            row.ssidEqualsProfile = same(v, labels[k]);
            row.equalsAccessPoint = same(v, ssids[0]);
            row.profileEqualsAccessPoint = same(labels[k], ssids[0]);
            row.profileEqualsSubject = same(labels[k], labels[2]);
            return row;
        });
        var own = rows[2], code = "AP_DIFFERENT";
        if (own.ssidType !== "string" || own.profileType !== "string" || own.oneProfile === null)
            code = "CLIENT_UNREADABLE";
        else if (rows[0].ssidType !== "string") code = "AP_UNREADABLE";
        else if (!own.oneProfile) code = "PROFILE_COUNT";
        else if (!own.profileUsable) code = "PROFILE_UNUSABLE";
        else if (!own.ssidEqualsProfile) code = "CLIENT_PROFILE_DIFFERENT";
        else if (rows[0].equalsSubjectProfile) code = "ALIGNED";
        else if (rows[1].ssidType !== "string") code = "CONTROL_UNREADABLE";
        else if (rows[1].equalsSubjectProfile) code = "CONTROL_NOT_DISTINCT";
        else if (setter.type !== "function") code = "NO_SETTER";
        return {code:code, rows:rows, label:labels[2].value,
            ssids:ssids.map(function (v) { return v.value; })};
    }
    // The probe did not qualify. Describe what is readable and change nothing.
    function stop() {
        guard();
        var m = survey(false);
        log("baseline", {code:"PROBE", components:m.code, ready:s.ready, rows:m.rows});
        return done();
    }
    function validate() {
        guard();
        var a = endpoint(0), b = endpoint(1);
        // Every station that can be asked has to keep the measured profile.
        for (var k = 2; k < (pinned ? 8 : 3); k++) {
            var c = endpoint(k);
            var label = sample(function () { return c.proc.getCurrentProfile().ssid; });
            var count = sample(function () { return c.proc.getProfileCount(); });
            check(label.type === "string" && label.value === s.factory && c.current === s.factory &&
                count.value === 1, "ALIGN_CLIENT");
        }
        check(a.current === s.expected[0] && b.current === s.expected[1] && b.current !== s.factory &&
            (a.current === s.factory) === !!s.written, "ALIGN_ACCESS_POINT");
        guard();
    }
    function position(i) {
        var d = endpoint(i).device, xy = [d.getGlobalXPhysicalWS(),d.getGlobalYPhysicalWS()];
        check(xy.every(function (n) { return typeof n === "number" && isFinite(n) &&
            n >= 0 && n < 100000000; }), "ALIGN_POSITION");
        return xy;
    }
    function begin() {
        guard();
        var m = survey(true);
        // Every subsequent endpoint read rechecks the mode pinned at probe.
        if (m.code === "AP_DIFFERENT" && endpoint(0).auth !== endpoint(2).auth)
            m.code = "MODE_MISMATCH";
        log("baseline", {code:m.code, rows:m.rows});
        if (m.code !== "AP_DIFFERENT") return done();
        if (pinned) {
            // All six must hold what the subject holds. Null is not a match.
            var six = m.rows.slice(2).map(function (row, k) {
                var mode = endpoint(k + 2).auth === endpoint(0).auth;
                return {name:row.name, mode:mode, equal:row.oneProfile === null || row.ssidEqualsProfile === null ||
                    row.profileEqualsSubject === null ? null :
                    mode && row.oneProfile && row.ssidEqualsProfile && row.profileEqualsSubject};
            });
            var match = six.every(function (row) { return row.equal === true; });
            log("match", {equal:match, rows:six});
            if (!match) {
                log("end", {written:false, requests:0, code:"NOT_APPLIED",
                    reason:six.some(function (row) { return row.equal === false; }) ? "STATION_DIFFERENT" : "STATION_UNREAD"});
                return done();
            }
        }
        s.factory = m.label;
        s.expected = m.ssids;
        s.veto = !!s.probeSignal;
        s.trace = plan.devices.slice(2, 8).map(function (d) {
            return {name:d.name, detectedBeforeZero:false, associatedBeforeZero:false,
                detectedAfterZero:false, associatedAfterZero:false};
        });
        s.origin = position(2);
        read("baseline");
        s.index = 8;
        s.stage = "first";
        s.since = time();
        s.wall = Date.now();
        return {done:false,waitMs:500};
    }
    // Detection and association stay apart. A listed network or a strength is
    // detection only. Neither an unread value nor a zero is a connection.
    function read(stage, silent) {
        validate();
        var complete = observe(stage, silent), path = gateway();
        validate();
        var now = {associated:false, detected:false, unknown:!complete,
            route:path.routerUp === true && path.routerProtocol === true && path.addressMatch === true &&
                path.uplinkUp === true && path.uplinkProtocol === true};
        var clients = [], controlAp = false;
        s.reading.rows.forEach(function (row,i) {
            var d = row.diagnostics, b = s.baseline.rows[i].diagnostics;
            check(row.ssidMatch, "ALIGN_SSID");
            check(d.powered && d.portPower && row.wireless && d.x !== null && d.y !== null &&
                d.x === b.x && d.y === b.y, "ALIGN_DRIFT");
            var gap = !d.isPortUp || !d.isProtocolUp || row.receiversA === null || row.receiversB === null;
            var joined = row.receiversA > 0 || row.receiversB > 0, seen = false;
            if (row.receiversB > 0 || row.current === "B") controlAp = true;
            if (i >= 2) {
                gap = gap || row.current === "UNKNOWN" || d.getCurrentNetworkCount === null ||
                    !d.ipKnown || d.dhcpPort !== true || d.dhcpProfile !== true ||
                    d.getProfileCount !== 1 || d.factoryProfile === null || d.profileStrength === null;
                joined = joined || !/^(EMPTY|UNKNOWN)$/.test(row.current) || /^(POOL|OTHER)$/.test(d.ipState);
                seen = d.getCurrentNetworkCount > 0 || (d.profileStrength !== null && d.profileStrength !== 0);
                var t = s.trace[i-2], when = (s.asked ? s.asked[i] : s.refreshed) ? "AfterZero" : "BeforeZero";
                if (joined) t["associated" + when] = true;
                if (seen) t["detected" + when] = true;
                clients.push({name:row.name, associated:joined, detected:seen, unknown:gap,
                    profileChanged:d.factoryProfile !== b.factoryProfile, ipChanged:d.ipState !== b.ipState});
            }
            now.associated = now.associated || joined;
            now.detected = now.detected || seen;
            now.unknown = now.unknown || gap;
        });
        // Before the write any activity or gap is final. Later only a joined
        // station is, because detection is what the zero request refreshes.
        if (!s.written && (now.associated || now.detected || now.unknown || !now.route)) s.veto = true;
        if (now.associated) s.joined = true;
        s.now = now;
        s.clients = clients;
        if (!silent) log(stage === "baseline" ? "initial" : stage,
            {path:path, clients:clients, controlAp:controlAp, now:now});
    }
    function align() {
        check(!s.decided && !s.written, "ALIGN_SPENT");
        s.decided = true;
        if (!s.veto) {
            log("write-intent", {name:plan.devices[0].name, method:"setSsid", source:"SUBJECT_PROFILE"});
            read("ready");
            read("verify", true);
        }
        if (s.veto) {
            log("write-skipped", {reason:"PRIOR_ACTIVITY_OR_UNCERTAINTY"});
            log("end", {written:false, zero:false, reason:"NOT_APPLIED"});
            return done();
        }
        // The pilot owns the single SSID call, its journal and the readback.
        assign(0, s.factory, validate);
        s.written = true;
        s.expected[0] = s.factory;
        read("immediate");
        s.stage = "aligned";
        return {done:false,waitMs:500};
    }
    function held() {
        return s.joined ? "ASSOCIATION" : s.veto || s.now.unknown || !s.now.route ? "UNCERTAINTY" : "";
    }
    // The only displacement call. It always asks for zero.
    function request(i, origin, label) {
        check(JSON.stringify(position(i)) === JSON.stringify(origin), "ALIGN_DRIFT");
        var station = endpoint(i).device;
        check(typeof station.moveByInPhysicalWS === "function", "ALIGN_API");
        validate();
        s.issued = true;
        var answer = station.moveByInPhysicalWS(0, 0);
        guard();
        s.since = time();
        var after = position(i);
        answer = typeof answer === "boolean" ? answer : null;
        log(label, {returned:answer, after:after, appliedAt:s.since});
        check(JSON.stringify(after) === JSON.stringify(origin), "ALIGN_DRIFT");
        return answer;
    }
    function refresh() {
        check(s.written && !s.refreshed && !s.issued, "ALIGN_SPENT");
        if (!held()) {
            log("zero-intent", {name:plan.devices[2].name,delta:[0,0],before:s.origin});
            read("gate");
            if (!held()) read("recheck", true);
        }
        var reason = held();
        if (!reason) {
            request(2, s.origin, "zero-returned");
        } else {
            s.since = time();
            log("zero-skipped", {reason:reason, anchor:s.since});
        }
        s.refreshed = true;
        read("after");
        s.stage = "early";
        s.wall = Date.now();
        return {done:false,waitMs:500};
    }
    function advance(t) {
        var stage = s.stage, due = {first:15000,second:30000,aligned:30000,early:30000,middle:60000,late:120000};
        check(due[stage] && Date.now()-s.wall < 180000, "ALIGN_TIMEOUT");
        if (t-s.since < due[stage] || (stage === "second" && t-s.first < 15000))
            return {done:false,waitMs:500};
        check(JSON.stringify(position(2)) === JSON.stringify(s.origin), "ALIGN_DRIFT");
        read(stage);
        if (stage === "second") return align();
        if (stage === "aligned") return refresh();
        if (stage === "late") {
            check(!s.queried, "ALIGN_QUERY");
            s.queried = true;
            log("leases", leases());
            validate();
            log("end", {written:true, zero:!!s.issued, clients:s.trace, path:gateway(), reason:"OBSERVED"});
            return done();
        }
        if (stage === "first") s.first = s.reading.start;
        s.stage = stage === "first" ? "second" : stage === "early" ? "middle" : "late";
        return {done:false,waitMs:500};
    }
    return {pin:pin, begin:begin, stop:stop, advance:advance, log:log, read:read, leases:leases,
        validate:validate, position:position, request:request, gateway:gateway};
}
