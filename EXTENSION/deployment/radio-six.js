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
        if (s.seen.some(function (row) { return row.foreign; })) s.foreign = true;
        if (changed()) s.changed = true;
    }
    // A station that was already asked may join A or be between states. That
    // never withholds the request of the next one. Anything else does.
    function held() {
        if (!s.issued && s.joined) return "ASSOCIATION";
        if (s.foreign) return "OUTSIDE_A";
        if (s.changed) return "CONTROL_CHANGED";
        for (var i = 2; i < 8; i++) if (!s.asked[i] && s.seen[i].joined) return "ASSOCIATION";
        if (s.veto || !s.now.route) return "UNCERTAINTY";
        return s.seen.some(function (row, k) { return row.gap && !s.asked[k]; }) ? "UNCERTAINTY" : "";
    }
    function settle(reason) {
        if (reason) {
            // With nothing issued the windows still need an anchor.
            if (!s.issued) s.since = time();
            log("requests-held", {reason:reason, next:plan.devices[s.next].name, issued:s.next - 2, anchor:s.since});
            s.held = reason;
        }
        look("after");
        s.stage = "early";
        s.wall = Date.now();
        return {done:false,waitMs:500};
    }
    // One station per turn. Each index is spent before its call and never again.
    function ask() {
        var i = s.next;
        check(s.written && i >= 2 && i < 8 && !s.asked[i] && s.answers.length === i - 2, "SIX_SPENT");
        var reason = held();
        if (!reason) {
            log("request-intent-" + i, {name:plan.devices[i].name, delta:[0,0], before:s.origins[i]});
            look("gate-" + i);
            reason = held();
        }
        if (!reason) {
            look("recheck-" + i, true);
            reason = held();
        }
        if (reason) return settle(reason);
        s.asked[i] = true;
        s.answers.push(base.request(i, s.origins[i], "request-returned-" + i));
        s.next++;
        if (s.next === 8) return settle("");
        s.stage = "asking";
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
        check((stage === "asking" || due[stage]) && Date.now()-s.wall < 180000, "SIX_TIMEOUT");
        if (stage === "asking") return ask();
        if (t-s.since < due[stage]) return {done:false,waitMs:500};
        look(stage);
        if (stage === "aligned") {
            s.wall = Date.now();
            return ask();
        }
        if (!s.now.route || s.seen[0].gap || s.seen[1].gap) s.pathGap = true;
        s.cuts.forEach(function (cuts, k) { cuts.push(verdict(k + 2)); });
        if (stage === "late") return conclude();
        s.stage = stage === "early" ? "middle" : "late";
        return {done:false,waitMs:500};
    }
    return {pin:pin, begin:begin, stop:base.stop, advance:advance};
}
