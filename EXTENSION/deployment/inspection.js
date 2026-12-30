// All targets come from the compiled plan. Each EXEC command is issued once,
// only after a project has a stable filename and all planned devices exist.
function cmClosedInspection(ipc, plan, reader, memory) {
    var telemetry = cmClosedTelemetry(ipc, plan), todo = [], next = 0;
    var routers = telemetry.hosts(), serial = plan.verification.serial;
    var ios = memory.names();
    function enqueue(label, name, port) {
        todo.push({label:label, name:name, port:port});
    }
    serial.forEach(function (s, i) { enqueue("serial-" + i, s.name, s.port); });
    routers.forEach(function (n, i) { enqueue("interfaces-" + i, n); });
    if (plan.verification.extensions.length) {
        routers.forEach(function (n, i) { enqueue("registration-" + i, n); });
    }
    ios.forEach(function (n, i) { enqueue("startup-" + i, n); });
    return {
        count: todo.length,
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
            } else if (kind === "interfaces") record.result = telemetry.connectivity(n);
            else if (kind === "registration") record.result = telemetry.registrations(n);
            else {
                record = memory.read(i - todo.length + ios.length);
                cmRequire(record.name === n, "STARTUP_TARGET");
            }
            next++;
            return {label:task.label, kind:kind, record:record};
        }
    };
}
