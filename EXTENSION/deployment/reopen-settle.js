// Pin the sampled receivers in the opened copy, independently of deployment.
// Only the readiness poll escapes. No device, port or creation receipt is kept.
function cmClosedReopenSettle(ipc, plan, role) {
    cmRequire(role === "reopen" && plan === CM_PLAN && plan.profile === "full",
        "REOPEN_SETTLE_PROFILE");
    var pins = {}, used = {};
    function pin(t) {
        if (t.model !== "PC-PT" && t.model !== "Laptop-PT" && t.model !== "7960") return;
        var d = ipc.network().getDevice(t.name);
        cmRequire(d && d.getName() === t.name && d.getModel() === t.model, "REOPEN_SETTLE_TARGET");
        var type = d.getType(), id = d.getObjectUuid(), key = "@" + t.name;
        cmRequire(!pins[key] && (type === t.type ||
            (t.model === "Laptop-PT" && t.type === 17 && type === 18)), "REOPEN_SETTLE_TYPE");
        cmRequire(typeof id === "string" &&
            /^\{[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\}$/i.test(id) &&
            /[1-9a-f]/i.test(id) && !used[id.toLowerCase()], "REOPEN_SETTLE_UUID");
        used[id.toLowerCase()] = true;
        pins[key] = {model:t.model, type:type, id:id};
    }
    try { plan.devices.forEach(pin); }
    catch (error) { throw new Error("REOPEN_SETTLE_BIND"); }
    cmRequire(Object.keys(pins).length === 176, "REOPEN_SETTLE_COUNT");
    return cmClosedSettle(ipc, plan, function (name, current) {
        var known = pins["@" + name];
        return !!known && !!current && current.getName() === name &&
            current.getType() === known.type && current.getModel() === known.model &&
            current.getObjectUuid() === known.id;
    }, false, true);
}
