// All targets come from the compiled plan. Each EXEC command is issued once,
// only after a project has a stable filename and all planned devices exist.
function cmClosedInspection(ipc, plan, reader) {
    var telemetry = cmClosedTelemetry(ipc, plan), todo = [], next = 0;
    var routers = telemetry.hosts(), serial = plan.verification.serial;
    var ios = plan.devices.filter(function (d) {
        return /^(2811|3560-24PS|3650-24PS|2960-24TT)$/.test(d.model);
    });
    function enqueue(label, name, port) {
        todo.push({label:label, name:name, port:port});
    }
    serial.forEach(function (s, i) { enqueue("serial-" + i, s.name, s.port); });
    routers.forEach(function (n, i) { enqueue("interfaces-" + i, n); });
    if (plan.verification.extensions.length) {
        routers.forEach(function (n, i) { enqueue("registration-" + i, n); });
    }
    ios.forEach(function (d, i) { enqueue("running-" + i, d.name); });
    return {
        count: todo.length,
        ready: function (i) {
            cmRequire(i === next && i < todo.length, "INSPECTION_ORDER");
            return reader.available(todo[i].name);
        },
        read: function (i) {
            cmRequire(i === next && i < todo.length, "INSPECTION_ORDER");
            var task = todo[next++], n = task.name, record = {name:n};
            var kind = task.label.split("-")[0];
            if (kind === "serial") {
                record.port = task.port;
                record.result = reader.serial(n, task.port);
            } else if (kind === "interfaces") record.result = telemetry.connectivity(n);
            else if (kind === "registration") record.result = telemetry.registrations(n);
            else record.result = reader.running(n);
            return {label:task.label, kind:kind, record:record};
        }
    };
}
