// W1/W2. The lab belongs to this engine instance, never to a name on disk.
// Cisco removes by name and port only. Use an exclusive disposable file.
function cmLab(ipc, api) {
    var owner = null;
    var backend = [];
    var devices = [];
    var links = [];
    var blocked = false;
    var check = api.requireFact;

    // PT returns a fresh IPC proxy on each lookup. Cache the UUID at
    // acquisition so a wrapper that later points elsewhere loses authority.
    function identity(obj) {
        if (!obj) return null;
        if (typeof obj.getObjectUuid === "undefined") return obj;
        var id = String(obj.getObjectUuid());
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
            canvas: identity(logical), session: session, net: net, logical: logical};
    }

    function find(name) {
        for (var i = 0; i < devices.length; i++) {
            if (devices[i].spec.name === name) return devices[i];
        }
        return null;
    }

    function sameDevice(item, device) {
        var a = item.spec;
        return device && identity(device) === item.id && same(item.ref, device) && device.getName() === a.name &&
            device.getModel() === a.model && device.getType() === a.type &&
            device.getXCoordinate() === a.x && device.getYCoordinate() === a.y &&
            api.label(item.serial) && device.getSerialNumber() === item.serial;
    }

    function sameLink(item) {
        var a = item.spec;
        var link = item.ref;
        var p = item.first;
        var q = item.second;
        return p && q && link && !same(p, q) && identity(p) === item.pId && identity(q) === item.qId &&
            same(find(a.device_a).ref.getPort(a.port_a), p) &&
            same(find(a.device_b).ref.getPort(a.port_b), q) &&
            same(p.getOwnerDevice(), find(a.device_a).ref) &&
            same(q.getOwnerDevice(), find(a.device_b).ref) &&
            p.getName() === a.port_a && q.getName() === a.port_b &&
            same(p.getLink(), link) && same(q.getLink(), link) && identity(link) === item.id &&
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
        var net = current.net;
        var total = net.getDeviceCount();
        if (!api.integer(0, 100000)(total) || net.getLinkCount() !== links.length) return false;
        var power = [], ordinary = 0;
        var seen = {};
        var remaining = links.slice();
        var i;
        for (i = 0; i < total; i++) {
            var device = net.getDeviceAt(i);
            var name = device.getName();
            if (!api.label(name) || seen["#" + name] || !same(net.getDevice(name), device)) return false;
            seen["#" + name] = true;
            if (api.managed(device)) {
                power.push({ref: device, name: name, id: identity(device)});
                continue;
            }
            var known = find(name);
            if (!known || !sameDevice(known, device)) return false;
            ordinary++;
        }
        if (ordinary !== devices.length || net.getDeviceCount() !== total) return false;
        for (i = 0; i < backend.length; ++i) {
            var old = backend[i];
            if (identity(net.getDevice(old.name)) !== old.id || !api.managed(old.ref)) return false;
        }
        backend = power;
        for (i = 0; i < links.length; i++) {
            var link = net.getLinkAt(i);
            var j = 0;
            while (j < remaining.length && remaining[j].id !== identity(link)) j++;
            if (j === remaining.length || !sameLink(remaining[j])) return false;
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
                if (api.ordinaryCount(c.net) !== 0 || c.net.getLinkCount() !== 0) return "LAB_NOT_EMPTY";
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
            var result = handler(args, function () {
                // A guard may itself reach IPC after the first inventory.
                var fresh = status();
                check(fresh === "OK", fresh);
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
        var device = owner.net.getDevice(args.name);
        var spec = copy(args);
        spec.x = device.getXCoordinate();
        spec.y = device.getYCoordinate();
        check(api.coordinate(spec.x) && api.coordinate(spec.y), "LAB_CHANGED");
        devices.push({ref: device, id: identity(device), spec: spec, serial: device.getSerialNumber()});
        return result;
    }

    function remove(args, enter) {
        var target = find(args.name);
        check(target, "LAB_NOT_OWNED");
        for (var i = 0; i < links.length; i++) {
            var a = links[i].spec;
            check(a.device_a !== args.name && a.device_b !== args.name, "LAB_ATTACHED");
        }
        var device = target.ref;
        var total = device.getPortCount();
        check(api.integer(0, 100000)(total), "LAB_ATTACHED");
        for (var j = 0; j < total; j++) {
            var port = device.getPortAt(j);
            check(port && same(port.getOwnerDevice(), device) && port.getLink() === null, "LAB_ATTACHED");
        }
        check(device.getPortCount() === total, "LAB_ATTACHED");
        check(typeof owner.logical.removeDevice === "function", "LAB_UNAVAILABLE");
        enter();
        check(owner.logical.removeDevice(args.name) === true &&
            !owner.net.getDevice(args.name), "LAB_CHANGED");
        devices.splice(devices.indexOf(target), 1);
        return {deleted: true, name: args.name};
    }

    function connect(args, enter) {
        check(args.device_a !== args.device_b, "LAB_LINK_MISMATCH");
        check(find(args.device_a) && find(args.device_b), "LAB_NOT_OWNED");
        var p = api.portAt(owner.net, args.device_a, args.port_a);
        var q = api.portAt(owner.net, args.device_b, args.port_b);
        check(same(p.getOwnerDevice(), find(args.device_a).ref) &&
            same(q.getOwnerDevice(), find(args.device_b).ref), "LAB_LINK_MISMATCH");
        var result = api.createLink(args, enter);
        var link = p.getLink();
        links.push({ref: link, id: identity(link), spec: copy(args),
            first: p, second: q, pId: identity(p), qId: identity(q)});
        return result;
    }

    function disconnect(args, enter) {
        for (var i = 0; i < links.length; i++) {
            var item = links[i];
            var a = item.spec;
            if (a.device_a !== args.device_a || a.device_b !== args.device_b ||
                    a.port_a !== args.port_a || a.port_b !== args.port_b || a.cable !== args.cable) continue;
            check(typeof owner.logical.deleteLink === "function", "LAB_UNAVAILABLE");
            enter();
            check(owner.logical.deleteLink(a.device_a, a.port_a) === true &&
                item.first.getLink() === null && item.second.getLink() === null, "LAB_CHANGED");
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
        return target.ref;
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
