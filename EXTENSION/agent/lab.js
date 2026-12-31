// W1/W2. The lab belongs to this engine instance, never to a name on disk.
// Cisco removes by name and port only. Use an exclusive disposable file.
function cmLab(ipc, api) {
    var owner = null;
    var backend = [];
    var devices = [];
    var links = [];
    var blocked = false;
    var check = api.requireFact;

    // Retain scalar facts only. The registry itself belongs to one engine run.
    // Missing UUID support must never silently grant ownership by reference.
    function identity(obj) {
        if (!obj || typeof obj.getObjectUuid !== "function") throw new Error("IPC identity unavailable");
        var id = obj.getObjectUuid();
        if (typeof id !== "string") throw new Error("Invalid IPC identity");
        if (!/^\{[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\}$/i.test(id) ||
                !/[1-9a-f]/i.test(id)) throw new Error("Invalid IPC identity");
        return id.toLowerCase();
    }
    function same(a, b) {
        return !!a && !!b && identity(a) === identity(b);
    }

    var reason;
    function context() {
        reason = "LAB_CONTEXT_UNAVAILABLE";
        var app = ipc.appWindow();
        var file = app.getActiveFile();
        var workspace = app.getActiveWorkspace();
        var net = ipc.network();
        var logical = workspace.getLogicalWorkspace();
        var session = app.getSessionId();
        if (!file || !net || !logical) return null;
        reason = "LAB_SESSION_INVALID";
        if (!api.label(session)) return null;
        reason = "LAB_FILE_UNSAFE";
        if (file.getSavedFilename() !== "" || file.isActivityFile() !== false) return null;
        reason = "LAB_NETWORK_MISMATCH";
        if (!same(file.getMainNetwork(), net)) return null;
        reason = "LAB_WORKSPACE_MISMATCH";
        if (!same(file.getWorkspace(), workspace) || !same(api.workspace(), logical) ||
                !same(app.getActiveFile(), file)) return null;
        reason = "LAB_UNAVAILABLE";
        return {file: identity(file), network: identity(net), workspace: identity(workspace),
            canvas: identity(logical), session: session};
    }

    function find(name) {
        for (var i = 0; i < devices.length; i++) {
            if (devices[i].spec.name === name) return devices[i];
        }
        return null;
    }

    function sameDevice(item, device) {
        var a = item.spec;
        return device && identity(device) === item.id && device.getName() === a.name &&
            device.getModel() === a.model && device.getType() === a.type &&
            device.getXCoordinate() === a.x && device.getYCoordinate() === a.y &&
            api.label(item.serial) && device.getSerialNumber() === item.serial;
    }

    function resolveDevice(item) {
        var device = ipc.network().getDevice(item.spec.name);
        if (!sameDevice(item, device)) {
            blocked = true;
            check(false, "LAB_CHANGED");
        }
        return device;
    }

    function endpoint(name, portName, expected) {
        var item = find(name);
        check(item, "LAB_NOT_OWNED");
        var device = resolveDevice(item);
        var port = device.getPort(portName);
        check(port && port.getName() === portName && same(port.getOwnerDevice(), device), "LAB_LINK_MISMATCH");
        if (expected) check(identity(port) === expected, "LAB_CHANGED");
        return port;
    }

    function sameLink(item, link) {
        var a = item.spec;
        var p = endpoint(a.device_a, a.port_a, item.pId);
        var q = endpoint(a.device_b, a.port_b, item.qId);
        return item.pId !== item.qId && same(p.getLink(), link) && same(q.getLink(), link) &&
            link.getConnectionType() === a.cable &&
            ((same(link.getPort1(), p) && same(link.getPort2(), q)) ||
             (same(link.getPort1(), q) && same(link.getPort2(), p)));
    }

    // Check the entire inventory, including objects unrelated to this request.
    // Do not follow a stale IPC handle after switching to a different file.
    function intact() {
        var current = context();
        if (!current || current.file !== owner.file || current.network !== owner.network ||
                current.workspace !== owner.workspace || current.canvas !== owner.canvas ||
                current.session !== owner.session) return false;
        var net = ipc.network();
        if (identity(net) !== owner.network) return false;
        var total = net.getDeviceCount();
        if (!api.integer(0, 100000)(total) || net.getLinkCount() !== links.length) return false;
        var power = [], ordinary = 0;
        var seen = {}, deviceIds = {}, linkIds = {}, endpointIds = {};
        var remaining = links.slice();
        var i;
        for (i = 0; i < total; i++) {
            var device = net.getDeviceAt(i);
            var name = device.getName();
            if (!api.label(name) || seen["#" + name] || !same(net.getDevice(name), device)) return false;
            var id = identity(device);
            if (deviceIds[id]) return false;
            deviceIds[id] = true;
            seen["#" + name] = true;
            if (api.managed(device)) {
                power.push({name: name, id: id});
                continue;
            }
            var known = find(name);
            if (!known || !sameDevice(known, device)) return false;
            ordinary++;
        }
        if (ordinary !== devices.length || net.getDeviceCount() !== total) return false;
        for (i = 0; i < backend.length; ++i) {
            var old = backend[i];
            var live = net.getDevice(old.name);
            if (identity(live) !== old.id || !api.managed(live)) return false;
        }
        backend = power;
        for (i = 0; i < links.length; i++) {
            var link = net.getLinkAt(i);
            var linkId = identity(link);
            if (linkIds[linkId]) return false;
            linkIds[linkId] = true;
            var j = 0;
            while (j < remaining.length && remaining[j].id !== linkId) j++;
            if (j === remaining.length || !sameLink(remaining[j], link)) return false;
            var entry = remaining[j];
            if (endpointIds[entry.pId] || endpointIds[entry.qId]) return false;
            endpointIds[entry.pId] = endpointIds[entry.qId] = true;
            remaining.splice(j, 1);
        }
        return net.getDeviceCount() === total && net.getLinkCount() === links.length;
    }

    function status() {
        if (blocked) return "LAB_QUARANTINED";
        try {
            if (!owner) {
                var c = context();
                if (!c) return reason;
                var net = ipc.network();
                if (identity(net) !== c.network) return "LAB_NETWORK_MISMATCH";
                if (api.ordinaryCount(net) !== 0 || net.getLinkCount() !== 0) return "LAB_NOT_EMPTY";
                owner = c;
            }
            if (intact()) return "OK";
        } catch (unavailable) {
            if (!owner) return reason;
        }
        blocked = true;
        return "LAB_CHANGED";
    }

    function copy(args) {
        return JSON.parse(JSON.stringify(args));
    }

    function observe() {
        var code = status();
        var value = {state: "REFUSED", code: code, devices: [], links: []};
        if (code === "OK") {
            value.state = devices.length ? "OWNED" : "EMPTY";
            for (var i = 0; i < devices.length; i++) value.devices.push(copy(devices[i].spec));
            for (var j = 0; j < links.length; j++) value.links.push(copy(links[j].spec));
        }
        return value;
    }

    function mutation(fields, handler) {
        return api.operation(true, fields, function (args, enter) {
            var code = status();
            check(code === "OK", code);
            var result = handler(args, function (beforeEffect) {
                // A guard may itself reach IPC after the first inventory.
                var fresh = status();
                check(fresh === "OK", fresh);
                if (beforeEffect) beforeEffect();
                // A failed postcondition leaves authority consumed. Do not roll
                // back with a second effect when the first might have succeeded.
                blocked = true;
                enter();
            });
            check(blocked && intact(), "LAB_CHANGED");
            blocked = false;
            return result;
        });
    }

    function create(args, enter) {
        var result = api.createDevice(args, enter);
        var device = ipc.network().getDevice(args.name);
        var spec = copy(args);
        spec.x = device.getXCoordinate();
        spec.y = device.getYCoordinate();
        check(api.coordinate(spec.x) && api.coordinate(spec.y), "LAB_CHANGED");
        var serial = device.getSerialNumber();
        check(api.label(serial), "LAB_CHANGED");
        devices.push({id: identity(device), spec: spec, serial: serial});
        return result;
    }

    function remove(args, enter) {
        var target = find(args.name);
        check(target, "LAB_NOT_OWNED");
        for (var i = 0; i < links.length; i++) {
            var a = links[i].spec;
            check(a.device_a !== args.name && a.device_b !== args.name, "LAB_ATTACHED");
        }
        var device = resolveDevice(target);
        var total = device.getPortCount();
        check(api.integer(0, 100000)(total), "LAB_ATTACHED");
        for (var j = 0; j < total; j++) {
            var port = device.getPortAt(j);
            check(port && same(port.getOwnerDevice(), device) && port.getLink() === null, "LAB_ATTACHED");
        }
        check(device.getPortCount() === total, "LAB_ATTACHED");
        var logical = api.workspace();
        check(identity(logical) === owner.canvas, "LAB_CHANGED");
        check(typeof logical.removeDevice === "function", "LAB_UNAVAILABLE");
        enter();
        check(logical.removeDevice(args.name) === true &&
            !ipc.network().getDevice(args.name), "LAB_CHANGED");
        devices.splice(devices.indexOf(target), 1);
        return {deleted: true, name: args.name};
    }

    function connect(args, enter) {
        check(args.device_a !== args.device_b, "LAB_LINK_MISMATCH");
        var pId = identity(endpoint(args.device_a, args.port_a));
        var qId = identity(endpoint(args.device_b, args.port_b));
        check(pId !== qId, "LAB_LINK_MISMATCH");
        for (var i = 0; i < links.length; i++) {
            var old = links[i];
            check(old.pId !== pId && old.qId !== pId &&
                old.pId !== qId && old.qId !== qId, "LAB_LINK_MISMATCH");
        }
        // Neither free port is in the inventory yet. Bind both again after
        // createLink reads availability and the ledger rechecks ownership.
        var result = api.createLink(args, function () {
            enter(function () {
                endpoint(args.device_a, args.port_a, pId);
                endpoint(args.device_b, args.port_b, qId);
                api.markChanged(args.device_a, false);
                api.markChanged(args.device_b, false);
            });
        });
        // Topology changes can invalidate even an otherwise unchanged port.
        var link = endpoint(args.device_a, args.port_a, pId).getLink();
        links.push({id: identity(link), spec: copy(args), pId: pId, qId: qId});
        return result;
    }

    function disconnect(args, enter) {
        for (var i = 0; i < links.length; i++) {
            var item = links[i];
            var a = item.spec;
            if (a.device_a !== args.device_a || a.device_b !== args.device_b ||
                    a.port_a !== args.port_a || a.port_b !== args.port_b || a.cable !== args.cable) continue;
            var logical = api.workspace();
            check(identity(logical) === owner.canvas, "LAB_CHANGED");
            check(typeof logical.deleteLink === "function", "LAB_UNAVAILABLE");
            enter();
            check(logical.deleteLink(a.device_a, a.port_a) === true, "LAB_CHANGED");
            check(endpoint(a.device_a, a.port_a, item.pId).getLink() === null &&
                endpoint(a.device_b, a.port_b, item.qId).getLink() === null, "LAB_CHANGED");
            links.splice(i, 1);
            return {deleted: true};
        }
        check(false, "LAB_LINK_MISMATCH");
    }

    // Other typed writers must reach this same ledger before their effect.
    // Never turn an externally supplied name into ownership.
    api.assertOwned = function (name) {
        var code = status();
        check(code === "OK", code);
        var target = find(name);
        check(target, "LAB_NOT_OWNED");
        return resolveDevice(target);
    };

    // Only the first mutation on an owned stock device may expand it.
    api.markChanged = function (name, requireFresh) {
        var target = find(name);
        check(target && (!requireFresh || !target.changed), "MODULE_INSTALL_UNAVAILABLE");
        target.changed = true;
    };

    var cableFields = {
        device_a: api.label, port_a: api.label, device_b: api.label, port_b: api.label,
        cable: function (v) {
            return api.integer(8100, 8114)(v) && v !== 8107 && v !== 8109 && v !== 8112;
        }
    };
    return {
        "lab.observe": api.operation(false, {}, observe),
        "lab.create": mutation({
            name: api.label, model: api.label, type: api.integer(0, 40),
            x: api.coordinate, y: api.coordinate
        }, create),
        "lab.delete": mutation({name: api.label}, remove),
        "lab.connect": mutation(cableFields, connect),
        "lab.disconnect": mutation(cableFields, disconnect)
    };
}
