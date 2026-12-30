function cmRadioStock(s, plan, guard, endpoint, observe, time, check, record, ipc, r) {
    var pin = "2aeff6f0a0e75582daa96543f0d2f3b1318484f1b59b2bd2495f105b0650d057";
    var spec = plan.experiment, router = plan.devices[8], wire = plan.links[0];
    check(spec && spec.subject === 2 && spec.reference === 7 && spec.access_point === 0 &&
        JSON.stringify(spec.untouched) === "[0,2]" && JSON.stringify(spec.post_ms) === "[30000,60000,120000]" &&
        JSON.stringify(spec.zero_delta) === "[0,0]" && spec.settle_ms === 15000 && router && wire && router.name === spec.router &&
        router.model === "2811" && router.type === 0 &&
        plan.links.length === 1 && plan.actions.length === 3 && wire.type === 8101 &&
        wire.a === router.name && wire.pa === "FastEthernet0/0" &&
        wire.b === plan.devices[0].name && wire.pb === "Port 0", "PROFILE_PLAN");
    function log(label, data) {
        guard();
        data.experiment = pin;
        data.sim = time();
        data.verified = false;
        record("stock-" + label, data);
        // The write can outlast the lease or the document. Never rely on the
        // authority read before it.
        guard();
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
    function stop(match) {
        s.index = 10;
        log("baseline", {match:match});
        return {done:true,waitMs:20};
    }
    function equality() {
        var a = endpoint(0), c = endpoint(2), label;
        try {
            if (c.proc.getProfileCount() !== 1) return null;
            label = c.proc.getCurrentProfile().ssid;
        } catch (unavailable) { return null; }
        if (typeof label !== "string" || !label.trim().length) return null;
        if (a.current !== c.current || a.current !== label) return false;
        if (s.factory === undefined) s.factory = label;
        return s.factory === label;
    }
    function validate() {
        guard();
        check(equality() === true, "FACTORY_DRIFT");
        guard();
    }
    function begin() {
        guard();
        var match = equality();
        if (match !== true) return stop(match);
        log("baseline", {match:true});
        validate();
        // Avoid aliasing either fixed control label with the measured one.
        if (s.factory === "PT-PILOT-A" || s.factory === "PT-PILOT-B") {
            s.index = 10;
            log("end", {reason:"COLLISION"});
            return {done:true,waitMs:20};
        }
        s.veto = !!s.probeSignal;
        read("baseline");
        s.index = 1;
        return {done:false,waitMs:30};
    }
    function position() {
        var d = endpoint(2).device, xy = [d.getGlobalXPhysicalWS(),d.getGlobalYPhysicalWS()];
        check(xy.every(function (n) { return typeof n === "number" && isFinite(n) &&
            n >= 0 && n < 100000000; }), "STOCK_POSITION");
        return xy;
    }
    function read(stage, silent) {
        validate();
        var complete = observe(stage, silent), path = gateway();
        validate();
        var controls = [], active = false, unknown = !complete;
        var route = path.routerUp && path.routerProtocol && path.addressMatch &&
            path.uplinkUp && path.uplinkProtocol;
        s.reading.rows.forEach(function (row,i) {
            var d = row.diagnostics, b = s.baseline.rows[i].diagnostics;
            if (stage !== "baseline" || i === 0 || i === 2) check(row.ssidMatch, "STOCK_SSID");
            check(d.powered && d.portPower && row.wireless && d.x !== null && d.y !== null &&
                d.x === b.x && d.y === b.y, "STOCK_DRIFT");
            if (!d.isPortUp || !d.isProtocolUp || row.receiversA === null || row.receiversB === null)
                unknown = true;
            var signal = row.receiversA > 0 || row.receiversB > 0;
            if (i >= 2) {
                if (row.current === "UNKNOWN" || d.getCurrentNetworkCount === null ||
                    !d.ipKnown || d.dhcpPort !== true || d.dhcpProfile !== true ||
                    d.getProfileCount !== 1 || d.factoryProfile === null || d.profileStrength === null) unknown = true;
                signal = signal || row.current !== "EMPTY" || d.getCurrentNetworkCount > 0 ||
                    d.ipState === "POOL" || d.ipState === "OTHER" ||
                    (d.profileStrength !== null && d.profileStrength !== 0);
                if (i !== 2) controls.push({name:row.name, signal:signal,
                    profileChanged:d.factoryProfile !== b.factoryProfile,
                    ipChanged:d.ipState !== b.ipState});
            }
            if (signal) active = true;
        });
        if (!s.issued && (!route || active || unknown)) s.veto = true;
        if (!silent) log(stage === "baseline" ? "initial" : stage,
            {path:path, controls:controls, active:active, unknown:unknown});
        return !s.veto;
    }
    function start() {
        validate();
        check(s.index === 8 && !s.stage, "STOCK_ORDER");
        s.origin = position();
        s.stage = "first";
        return {done:false,waitMs:500};
    }
    function intervene() {
        check(!s.issued && !s.decided, "STOCK_SPENT");
        s.decided = true;
        if (!s.veto) {
            log("zero-intent", {name:plan.devices[2].name,delta:[0,0],before:s.origin});
            read("gate");
            read("recheck",true);
        }
        if (!s.veto) {
            check(JSON.stringify(position()) === JSON.stringify(s.origin), "STOCK_DRIFT");
            var camera = endpoint(2).device;
            check(typeof camera.moveByInPhysicalWS === "function", "STOCK_API");
            validate();
            s.issued = true;
            var answer = camera.moveByInPhysicalWS(0, 0);
            guard();
            s.since = time();
            var after = position();
            log("zero-returned", {returned:typeof answer === "boolean" ? answer : null,
                after:after, appliedAt:s.since});
            check(JSON.stringify(after) === JSON.stringify(s.origin), "STOCK_DRIFT");
        } else {
            s.since = time();
            log("zero-skipped", {reason:"PRIOR_ACTIVITY_OR_UNCERTAINTY", anchor:s.since});
        }
        read("immediate");
        s.stage = "early";
        s.wall = Date.now();
        return {done:false,waitMs:500};
    }
    function advance(t) {
        var stage = s.stage, due = {first:15000,second:30000,early:30000,middle:60000,late:120000};
        check(due[stage] && Date.now()-s.wall < 180000, "STOCK_TIMEOUT");
        if (t-s.since < due[stage] || (stage === "second" && t-s.first < 15000))
            return {done:false,waitMs:500};
        check(JSON.stringify(position()) === JSON.stringify(s.origin), "STOCK_DRIFT");
        read(stage);
        if (stage === "first") s.first = s.reading.start;
        if (stage === "second") return intervene();
        if (stage === "late") {
            check(!s.queried, "STOCK_QUERY");
            s.queried = true;
            log("leases", leases());
            validate();
            log("end", {issued:!!s.issued,path:gateway(),reason:"OBSERVED"});
            s.index = 10;
            return {done:true,waitMs:20};
        }
        s.stage = stage === "first" ? "second" : stage === "early" ? "middle" : "late";
        return {done:false,waitMs:500};
    }
    return {pin:pin, begin:begin, stop:stop, validate:validate, start:start, advance:advance};
}
