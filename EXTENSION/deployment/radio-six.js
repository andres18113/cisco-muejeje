// Loaded only for the pinned radio-six plan, after radio-align.js. The flow is
// the same up to the cut 30 seconds after the AP-01 write. Then each of the six
// stations gets at most one zero displacement request, in plan order.
function cmRadioSix(s, plan, guard, endpoint, observe, time, check, record, ipc, r, assign) {
    var pin = "193e6e9230c61b99e787ee2e628c46ad14105c2d9f481262b4b0d534f8362b33";
    var spec = plan.experiment;
    check(plan.profile === "radio-six" && spec && JSON.stringify(spec.requested) === "[2,3,4,5,6,7]", "SIX_PLAN");
    var base = cmRadioAlign(s, plan, guard, endpoint, observe, time, check, record, ipc, r, assign, pin);
    var log = base.log;

    // Radio facts only. A link-local address or a DHCP flag is recorded and is
    // neither service nor a gap.
    function station(i) {
        var row = s.reading.rows[i], d = row.diagnostics;
        var gap = !d.isPortUp || !d.isProtocolUp || row.receiversA === null || row.receiversB === null;
        if (i < 2) return {gap:gap};
        return {gap:gap || d.ipKnown !== true || row.current === "UNKNOWN" || d.getCurrentNetworkCount === null ||
                d.profileStrength === null || d.getProfileCount !== 1 || d.factoryProfile !== true,
            joined:s.clients[i-2].associated, detected:s.clients[i-2].detected,
            foreign:/^(B|OTHER)$/.test(row.current) || row.receiversB > 0 || d.ipState === "OTHER"};
    }
    // Both APs and every station that has not been asked keep their radio
    // settings. A station that joins A may follow the AP.
    function changed() {
        return s.reading.rows.some(function (row, i) {
            return !s.asked[i] && ["getRadioBand", "getStandardChannel", "getNetworkType"].some(function (key) {
                return row.diagnostics[key] !== s.baseline.rows[i].diagnostics[key];
            });
        });
    }
    function look(stage, silent) {
        for (var i = 2; i < 8; i++)
            check(JSON.stringify(base.position(i)) === JSON.stringify(s.origins[i]), "SIX_POSITION");
        base.read(stage, silent);
        s.seen = s.reading.rows.map(function (row, k) { return station(k); });
        if (!s.now.route || s.seen[0].gap || s.seen[1].gap) s.pathGap = true;
        if (s.seen.some(function (row) { return row.foreign; })) s.foreign = true;
        if (changed()) s.changed = true;
    }
    // The active station may still be joining. Control failures hold the queue.
    function held() {
        if (!s.issued && s.joined) return "ASSOCIATION";
        if (s.foreign) return "OUTSIDE_A";
        if (s.changed) return "CONTROL_CHANGED";
        for (var i = 2; i < 8; i++) {
            if (s.asked[i]) continue;
            if (s.seen[i].joined) return "ASSOCIATION";
            var d = s.reading.rows[i].diagnostics;
            if (d.dhcpPort !== true || d.dhcpProfile !== true) return "UNCERTAINTY";
        }
        if (s.veto || !s.now.route) return "UNCERTAINTY";
        return s.seen.some(function (row, k) { return row.gap && !s.asked[k]; }) ? "UNCERTAINTY" : "";
    }
    function settle(reason) {
        if (reason) {
            // With nothing issued the windows still need an anchor.
            if (!s.issued) s.since = time();
            log("requests-held", {reason:reason, next:s.next < 8 ? plan.devices[s.next].name : null, issued:s.next - 2, anchor:s.since});
            s.held = reason;
        }
        look("after");
        if (prior()) s.pathGap = true;
        s.stage = "early";
        s.wall = Date.now();
        return {done:false,waitMs:500};
    }
    // One station per turn. Each index is spent before its call and never again.
    function ask() {
        var i = s.next;
        check(s.written && i >= 2 && i < 8 && !s.asked[i] && s.answers.length === i - 2, "SIX_SPENT");
        var reason = held() || prior();
        if (!reason) {
            log("request-intent-" + i, {name:plan.devices[i].name, delta:[0,0], before:s.origins[i]});
            look("gate-" + i);
            reason = held() || prior();
        }
        if (!reason) {
            look("recheck-" + i, true);
            reason = held() || prior();
        }
        if (reason) return settle(reason);
        s.asked[i] = true;
        s.answers.push(base.request(i, s.origins[i], "request-returned-" + i));
        s.next++;
        s.waiting = {wall:Date.now(), polls:0, first:null, ip:""};
        s.stage = "response";
        return {done:false,waitMs:500};
    }
    // Retain only scalar addresses in the run. Never keep a device proxy or
    // include addresses in a response record.
    function address(i) {
        var port = endpoint(i).port;
        try { return cmRadioIp(String(port.getIpAddress())); }
        catch (unavailable) { return ""; }
    }
    function confirmed(i) {
        var d = s.reading.rows[i].diagnostics;
        return verdict(i) === "JOINED_A" && d.dhcpPort === true && d.dhcpProfile === true;
    }
    function prior() {
        for (var i = 2; i < s.accepted.length; i++) {
            var ip = address(i);
            if (ip && !cmRadioPool(ip, spec) && ip !== "0.0.0.0" && !/^169[.]254[.]/.test(ip))
                return "OUTSIDE_A";
            if (!confirmed(i) || ip !== s.accepted[i]) return "RESPONSE_CHANGED";
        }
        return "";
    }
    function response() {
        var i = s.next - 1, label = "response-" + i, w = s.waiting;
        function expired() {
            return time() - s.since >= 90000 || Date.now() - w.wall >= 120000;
        }
        function finish(reason) {
            var ready = reason === "READY";
            if (ready) {
                guard();
                record("radio-" + label, s.reading);
                guard();
            }
            log(label, {name:plan.devices[i].name, appliedAt:s.since, polls:w.polls,
                firstSample:ready ? w.sample : null, firstReady:w.first, ready:ready, reason:reason, unique:ready ? true : null,
                prefix:s.accepted.length - 2});
            if (!ready) return settle(reason);
            if (s.next === 8) return settle("");
            if (expired()) return settle("RESPONSE_TIMEOUT");
            look("handoff", true);
            return ask();
        }
        if (expired()) return finish("RESPONSE_TIMEOUT");
        w.polls++;
        look(label, true);
        var reason = held() || prior();
        if (reason) return finish(reason);
        var ip = address(i);
        if (ip && s.accepted.indexOf(ip) !== -1) return finish("DUPLICATE_IP");
        if (expired()) return finish("RESPONSE_TIMEOUT");
        if (s.now.unknown || !confirmed(i) || !cmRadioPool(ip, spec)) {
            w.ip = "";
            w.first = null;
        } else if (ip !== w.ip) {
            w.ip = ip;
            w.first = time();
            w.sample = s.reading;
        } else if (s.reading.start - w.first >= 500) {
            s.accepted.push(ip);
            return finish("READY");
        }
        return {done:false,waitMs:500};
    }
    function verdict(i) {
        var row = s.reading.rows[i], v = s.seen[i];
        if (v.gap) return "UNKNOWN";
        if (v.foreign) return "FOREIGN";
        if (row.current === "A" && row.receiversA === 1 && row.receiversB === 0 &&
            row.diagnostics.ipState === "POOL") return "JOINED_A";
        return v.joined ? "PARTIAL" : v.detected ? "DETECTED" : "NONE";
    }
    function conclude() {
        check(!s.queried, "SIX_QUERY");
        s.queried = true;
        var table = base.leases();
        log("leases", table);
        base.validate();
        var known = (table.code === "LEASES" || table.code === "EMPTY_TABLE") &&
            table.foreign === 0 && table.header === 2 && table.odd === 0;
        var clients = s.cuts.map(function (cuts, k) {
            var lease = known ? table.rows[k].lease : "UNKNOWN", last = cuts[2];
            return {name:plan.devices[k + 2].name, requested:!!s.asked[k + 2],
                returned:s.answers[k] === undefined ? null : s.answers[k],
                beforeRequest:s.trace[k].associatedBeforeZero, cuts:cuts, lease:lease,
                stable:cuts.every(function (v) { return v === "JOINED_A"; }),
                outcome:last !== "JOINED_A" ? last : lease === "MATCH" ? "SERVICE" : known ? "PARTIAL" : "UNKNOWN"};
        });
        var served = clients.filter(function (c) { return c.outcome === "SERVICE"; });
        var path = base.gateway();
        var route = path.routerUp === true && path.routerProtocol === true && path.addressMatch === true &&
            path.uplinkUp === true && path.uplinkProtocol === true;
        var code = s.held ? "HELD" : s.foreign || s.changed ? "CONTROL_CHANGED" :
            !known || s.pathGap || !route || clients.some(function (c) { return c.outcome === "UNKNOWN"; }) ? "INCONCLUSIVE" :
            served.length === 6 && served.every(function (c) { return c.stable && !c.beforeRequest; }) ? "ALL_SIX" :
            served.length ? "SOME" : "NO_SERVICE";
        log("end", {written:true, requests:s.answers.length, held:s.held || null, services:served.length,
            code:code, clients:clients, path:path, reason:"OBSERVED"});
        s.index = 10;
        return {done:true,waitMs:20};
    }
    function begin() {
        var next = base.begin();
        if (next.done) return next;
        s.origins = [null, null];
        for (var i = 2; i < 8; i++) s.origins[i] = base.position(i);
        s.accepted = [null, null];
        s.asked = [];
        s.answers = [];
        s.next = 2;
        s.cuts = [[], [], [], [], [], []];
        return next;
    }
    function advance(t) {
        var stage = s.stage, due = {aligned:spec.aligned_ms, early:spec.post_ms[0],
            middle:spec.post_ms[1], late:spec.post_ms[2]};
        if (stage === "first" || stage === "second") return base.advance(t);
        if (stage === "response") return response();
        check(due[stage] && Date.now()-s.wall < 180000, "SIX_TIMEOUT");
        if (t-s.since < due[stage]) return {done:false,waitMs:500};
        look(stage);
        if (stage === "aligned") {
            s.wall = Date.now();
            return ask();
        }
        var elapsed = s.reading.start - s.since;
        if (prior() || (stage === "early" && elapsed >= spec.post_ms[1]) ||
            (stage === "middle" && elapsed >= spec.post_ms[2])) s.pathGap = true;
        s.cuts.forEach(function (cuts, k) { cuts.push(verdict(k + 2)); });
        if (stage === "late") return conclude();
        s.stage = stage === "early" ? "middle" : "late";
        return {done:false,waitMs:500};
    }
    return {pin:pin, begin:begin, stop:base.stop, advance:advance};
}
