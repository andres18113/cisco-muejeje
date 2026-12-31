// Loaded only for the pinned radio-discovery profile. The pilot owns the
// reentrancy latch, deadline, context and one-shot journal.
function cmRadioDiscovery(s, plan, guard, endpoint, observe, time, check, record) {
    var pin = "e0754330528a34996b3247c2e6899bccfe9309f86eb6e9cc7a0ca007fd818e32";
    var spec = plan.experiment;
    check(spec && spec.channel_index === 5 && spec.channel_target === 1 &&
        spec.move_target === 2 && spec.move_reference === 0 && spec.max_delta === 100 &&
        spec.reset_target === 0 && spec.settle_ms === 30000, "DISCOVERY_PLAN");
    var phases = ["channel", "move", "reset"], targets = [1, 2, 0];

    function log(label, data) {
        guard();
        data.experiment = pin;
        data.sim = time();
        data.verified = false;
        record("discovery-" + label, data);
    }
    function finish(reason) {
        s.index = 10;
        log("end", {reason:reason, stage:s.stage || "baseline"});
        return {done:true, waitMs:20};
    }
    function wait(stage) {
        s.index = 8;
        s.stage = stage;
        s.since = time();
        s.wall = Date.now();
        return {done:false, waitMs:500};
    }
    function confirm() { return wait("confirm"); }
    function positive() {
        return s.reading.rows.some(function (r, i) {
            return r.receiversA > 0 || r.receiversB > 0 ||
                (i >= 2 && (r.diagnostics.getCurrentNetworkCount > 0 ||
                    r.current === "A" || r.current === "B" || r.current === "OTHER"));
        });
    }
    function eligible() {
        return s.reading.rows.every(function (r, i) {
            var d = r.diagnostics;
            return r.ssidMatch === true && r.wireless === true &&
                r.receiversA === 0 && r.receiversB === 0 &&
                d.powered === true && d.portPower === true &&
                d.isPortUp === true && d.isProtocolUp === true &&
                (i < 2 || (r.current === "EMPTY" && d.getCurrentNetworkCount === 0)) &&
                (i !== 1 || !s.channelSet || d.getStandardChannel === 5);
        });
    }
    function xy(device) {
        try {
            var x = device.getGlobalXPhysicalWS(), y = device.getGlobalYPhysicalWS();
            if (typeof x === "number" && typeof y === "number" &&
                isFinite(x) && isFinite(y) && Math.abs(x) <= 100000000 &&
                Math.abs(y) <= 100000000) return [x,y];
        } catch (ignored) {}
        return null;
    }
    function movePlan(camera) {
        if (typeof camera.moveByInPhysicalWS !== "function") return {skip:"NO_METHOD"};
        var from = xy(camera), to = xy(endpoint(0).device);
        if (!from || !to) return {skip:"NO_POSITION"};
        var x = to[0] - from[0], y = to[1] - from[1];
        var dx = Math.round(x), dy = Math.round(y);
        if (Math.abs(x) > 100 || Math.abs(y) > 100 || x*x+y*y > 10000 ||
            dx*dx+dy*dy > 10000) return {skip:"OUT_OF_BOUNDS"};
        if (!dx && !dy) return {skip:"ZERO_DELTA"};
        return {from:from, to:to, dx:dx, dy:dy};
    }
    function effect(index) {
        var phase = phases[index], target = targets[index], name = plan.devices[target].name;
        var action = {name:name, phase:phase}, delta, channel;
        if (index === 0) {
            channel = s.reading.rows[1].diagnostics.getStandardChannel;
            if (channel === null || channel > 10) return finish("UNKNOWN_CHANNEL");
            if (channel === 5) {
                action.skip = "ALREADY_CHANNEL_6";
                s.channelSet = true;
            }
            action.before = channel;
            action.requested = 5;
        } else if (index === 1) {
            delta = movePlan(endpoint(2).device);
            if (delta.skip) action.skip = delta.skip;
            else action.delta = delta;
        }
        if (action.skip) {
            log(phase + "-skip", action);
            return wait(phase);
        }
        log(phase + "-intent", action);
        // Recheck every station after committing intent. An intent can be
        // cancelled before dispatch, but can never authorize a later replay.
        guard();
        observe("gate-" + phase);
        if (positive() || !eligible()) {
            log(phase + "-cancelled", {name:name, reason:positive() ? "SIGNAL" : "INELIGIBLE"});
            return positive() ? confirm() : finish("INELIGIBLE");
        }
        var x = endpoint(target), camera = x.device, result = {name:name};
        if (index === 0) check(x.proc.getStandardChannel() === channel, "CHANNEL_DRIFT");
        if (index === 1) check(JSON.stringify(movePlan(camera)) === JSON.stringify(delta), "MOVE_DRIFT");
        guard();
        if (index === 0) x.proc.setStandardChannel(5);
        else if (index === 1) result.returned = camera.moveByInPhysicalWS(delta.dx, delta.dy);
        else x.proc.resetAllAssociations();
        guard();
        var after = endpoint(target);
        if (index === 0) result.actual = after.proc.getStandardChannel();
        if (index === 1) {
            result.position = xy(after.device);
            if (typeof result.returned !== "boolean") result.returned = null;
        }
        log(phase + "-returned", result);
        if (index === 0) {
            check(result.actual === 5, "CHANNEL_READBACK");
            s.channelSet = true;
        }
        if (index === 1) {
            var pos = result.position;
            s.moveFailed = result.returned !== true || !pos ||
                Math.abs(pos[0] - delta.from[0] - delta.dx) > 0.001 ||
                Math.abs(pos[1] - delta.from[1] - delta.dy) > 0.001;
        }
        return wait(phase);
    }
    function advance(t) {
        var stage = s.stage || "first", elapsed = Date.now() - s.wall;
        check(elapsed >= 0, "DISCOVERY_CLOCK");
        if (elapsed >= 150000) return finish("TIMEOUT_" + stage);
        if (t - s.since < 30000) return {done:false, waitMs:500};
        s.stage = stage;
        observe(stage);
        if (stage === "confirm") return finish("FOLLOWUP_RECORDED");
        if (positive()) return confirm();
        if (!eligible()) return finish("INELIGIBLE");
        if (s.moveFailed) return finish("MOVE_NOT_CONFIRMED");
        if (stage === "first") return wait("second");
        if (stage === "reset") return finish("NO_SIGNAL");
        check(stage === "second" || stage === "channel" || stage === "move", "PHASE");
        var next = stage === "second" ? 0 : stage === "channel" ? 1 : 2;
        return effect(next);
    }
    return {pin:pin, positive:positive, confirm:confirm, advance:advance};
}

// Return only independent scalars. Never copy or serialize a profile.
function cmDiscoveryProfile(proc, expected, out) {
    function scalar(fn) {
        try {
            var n = fn();
            if (typeof n === "number" && isFinite(n)) return n;
        } catch (unavailable) {}
        return null;
    }
    var count = scalar(function () { return proc.getProfileCount(); });
    out.getProfileCount = count !== null && count >= 0 &&
        count < 9007199254740992 && count % 1 === 0 ? count : null;
    out.profileSsidString = null;
    out.profileSsidMatch = null;
    out.profileNetworkType = null;
    out.profileStrength = null;
    try {
        var current = proc.getCurrentProfile();
        if (!current) return;
        out.profileNetworkType = scalar(function () { return current.networkType; });
        out.profileStrength = scalar(function () { return current.strength; });
        var label = current.ssid;
        out.profileSsidString = typeof label === "string";
        if (out.profileSsidString) out.profileSsidMatch = label === expected;
    } catch (unavailable) {}
}
