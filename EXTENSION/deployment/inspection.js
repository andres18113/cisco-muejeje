// All targets come from the compiled plan. Each EXEC command is issued once,
// only after a project has a stable filename and all planned devices exist.
function cmClosedInspection(ipc, plan, reader, memory) {
    var telemetry = cmClosedTelemetry(ipc, plan, reader.owns), todo = [], next = 0;
    var routers = telemetry.hosts(), serial = plan.verification.serial;
    var ios = memory.names(), terminalBlocked = false;
    function enqueue(label, name, port) {
        todo.push({label:label, name:name, port:port});
    }
    serial.forEach(function (s, i) { enqueue("serial-" + i, s.name, s.port); });
    routers.forEach(function (n, i) { enqueue("interfaces-" + i, n); });
    if (plan.profile === "routing-core" || plan.profile === "full") {
        cmRequire(routers.length === 3 &&
            routers.slice().sort().join(",") === "Router0,Router3,Router4", "RIP_TARGETS");
        routers.forEach(function (n, i) { enqueue("rip-" + i, n); });
    }
    if (plan.verification.extensions.length) {
        routers.forEach(function (n, i) { enqueue("registration-" + i, n); });
    }
    // Startup can be long. Preserve all previous observations first.
    var startupStart = todo.length;
    ios.forEach(function (n, i) { enqueue("startup-" + i, n); });
    function unavailable(reason) {
        return {code:"UNOBSERVABLE", verified:false, reason:reason};
    }
    function terminal(kind, name) {
        if (terminalBlocked) return unavailable("TERMINAL_BLOCKED");
        var result;
        try {
            result = kind === "interfaces" ? telemetry.connectivity(name) :
                kind === "rip" ? telemetry.rip(name) : telemetry.registrations(name);
        } catch (error) {
            terminalBlocked = true;
            if (error.message === "TELEMETRY_REPLY") return unavailable("TERMINAL_REPLY");
            if (error.message === "TELEMETRY_TABLE") return unavailable("TERMINAL_TABLE");
            throw error;
        }
        // Keep any partial rows already measured but never issue another
        // command after a partial table, even on a different router.
        if (result.unobserved || result.code === "UNOBSERVABLE" ||
            result.code === "INCOMPLETE_TABLE") terminalBlocked = true;
        return result;
    }
    return {
        count: todo.length,
        clearForTraffic: function () { return next === todo.length && !terminalBlocked; },
        ready: function (i) {
            cmRequire(i === next && i < todo.length, "INSPECTION_ORDER");
            return reader.available(todo[i].name);
        },
        read: function (i, elapsed) {
            cmRequire(i === next && i < todo.length, "INSPECTION_ORDER");
            var task = todo[next], n = task.name, record = {name:n};
            var kind = task.label.split("-")[0];
            if (kind === "serial") {
                record.port = task.port;
                record.result = reader.wire(n, task.port);
                if (record.result.code === "WAIT_BOOT") return null;
                if (record.result.code === "LINE_DOWN" && elapsed < 20000) return null;
            } else if (kind === "startup") {
                if (terminalBlocked) record.result = unavailable("TERMINAL_BLOCKED");
                else {
                    record = memory.read(i - startupStart);
                    cmRequire(record.name === n, "STARTUP_TARGET");
                    if (record.result.code === "UNOBSERVABLE") terminalBlocked = true;
                }
            } else record.result = terminal(kind, n);
            next++;
            return {label:task.label, kind:kind, record:record};
        }
    };
}
