// One pinned plan per engine. The caller owns the workspace gate, durable
// journal, time bounds and scheduling. No simulated object survives a call.
function cmClosedPhysical(ipc, plan) {
    var models = {
        "2811": 0, "2911": 0, "2960-24TT": 1, "3560-24PS": 16, "3650-24PS": 16,
        "AccessPoint-PT": 7, "PC-PT": 8, "Printer-PT": 8, "Laptop-PT": 17, "7960": 12,
        "Webcam": 27, "Motion Detector": 27, "Smoke Detector": 27,
        "Temperature Monitor": 27, "Humiture Monitor": 27
    };
    var devices = {}, modules = {}, cables = {}, owned = {}, used = {};
    var distribution = {}, connected = {}, lastCreation = null;
    var blocked = false, busy = false, fault = null, owner = null, total = 0;
    var stock2811 = ["FastEthernet0/0", "FastEthernet0/1", "Vlan1"];
    var stock2911 = ["GigabitEthernet0/0", "GigabitEthernet0/1", "GigabitEthernet0/2", "Vlan1"];
    var nm = ["Serial1/0", "Serial1/1", "Serial1/2", "Serial1/3"];
    var hwic = ["Serial0/0/0", "Serial0/0/1"];

    function check(ok, code) {
        if (!ok) {
            fault = new Error(code);
            throw fault;
        }
    }

    function number(x) { return typeof x === "number" && isFinite(x); }
    function count(x, limit) {
        check(number(x) && x >= 0 && x <= limit && x === Math.floor(x), "INVALID_COUNT");
        return x;
    }
    function text(x) {
        check(typeof x === "string" && x.length > 0 && x.length <= 256 &&
            !/[\x00-\x1f]/.test(x), "INVALID_LABEL");
        return x;
    }
    function uuid(obj) {
        var id = obj && obj.getObjectUuid();
        check(typeof id === "string" &&
            /^\{[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\}$/i.test(id) &&
            /[1-9a-f]/i.test(id), "IDENTITY_UNAVAILABLE");
        return id.toLowerCase();
    }
    function call(fn, write) {
        return function (arg) {
            check(!busy && !(write && blocked), "PHYSICAL_BLOCKED");
            busy = true;
            if (fn === create) lastCreation = null;
            fault = null;
            try {
                check(ipc.appWindow().getVersion() === "9.0.1.0858", "WRONG_BUILD");
                if (write) {
                    var network = ipc.network();
                    if (owner === null) owner = uuid(network);
                    check(uuid(network) === owner && network.getDeviceCount() === total,
                        "INVENTORY_CHANGED");
                }
                return fn(arg);
            } catch (e) {
                blocked = true;
                if (e === fault && fault !== null) throw e;
                throw new Error("PHYSICAL_IPC_ERROR");
            } finally {
                busy = false;
                fault = null;
            }
        };
    }
    function workspace() { return ipc.appWindow().getActiveWorkspace().getLogicalWorkspace(); }
    function key(e) { return JSON.stringify([e.a, e.pa, e.b, e.pb, e.type]); }
    function pin(table, k, row) {
        check(!table[k], "DUPLICATE_PLAN_STEP");
        table[k] = JSON.parse(JSON.stringify(row));
    }
    var i, row;
    for (i = 0; i < plan.devices.length; ++i) {
        row = plan.devices[i];
        check(Object.prototype.hasOwnProperty.call(models, row.model) &&
            row.type === models[row.model] && number(row.x) && number(row.y), "UNSUPPORTED_DEVICE");
        pin(devices, "#" + text(row.name), row);
    }
    for (i = 0; i < plan.modules.length; ++i) {
        row = plan.modules[i];
        var spec = devices["#" + text(row.name)];
        check(spec && ((spec.model === "2811" && row.slot === "1" && row.model === "NM-4A/S") ||
            (spec.model === "2911" && row.slot === "0/0" && row.model === "HWIC-2T") ||
            (spec.model === "3650-24PS" && row.slot === "2/4" && row.model === "AC-POWER-SUPPLY")),
            "UNSUPPORTED_SLOT");
        pin(modules, "#" + row.name, row);
    }
    for (i = 0; i < plan.links.length; ++i) {
        row = plan.links[i];
        check(row.a !== row.b && devices["#" + text(row.a)] && devices["#" + text(row.b)] &&
            text(row.pa) && text(row.pb) && (row.type === 8100 || row.type === 8101 ||
            row.type === 8106), "UNSUPPORTED_LINK");
        pin(cables, key(row), row);
    }

    function checkType(d, s) {
        var kind = d.getType();
        check(kind === s.type || (s.model === "Printer-PT" && kind === 10) ||
            (s.model === "Laptop-PT" && kind === 18) || (s.type === 27 && kind === 39),
            "DEVICE_TYPE_MISMATCH");
        return kind;
    }
    // Compare the actual receiver (including a port or line owner) against
    // creation receipts. Never retain a device wrapper or adopt a reopened one.
    function owns(name, d) {
        var receipt = owned["#" + name];
        if (!receipt || blocked || !d) return false;
        try {
            return d.getName() === name && d.getType() === receipt.kind && uuid(d) === receipt.id;
        } catch (unavailable) { return false; }
    }
    function target(name, requireOwned, net) {
        var d = (net || ipc.network()).getDevice(name), s = devices["#" + name];
        check(s && d && d.getName() === name && d.getModel() === s.model, "TARGET_MISMATCH");
        var kind = checkType(d, s);
        if (requireOwned) {
            var expected = owned["#" + name];
            check(expected && expected.id === uuid(d) && expected.kind === kind, "TARGET_CHANGED");
        }
        return d;
    }

    function managed(d) {
        return d.getType() === 45 && d.getModel() === "Power Distribution Device" &&
            d.getPortCount() === 0;
    }
    // The catalog groups endpoint families. The five stock smart objects
    // use a separate creation type. Keep the single native request distinct
    // from both the original category and the independently read device.
    function nativeType(s) {
        if (s.model === "Printer-PT") return 10;
        if (s.model === "Laptop-PT") return 18;
        return s.type === 27 ? 39 : s.type;
    }
    function creationEvidence() {
        return lastCreation && JSON.parse(JSON.stringify(lastCreation));
    }
    function readCreation(d, s) {
        var type = d.getType();
        if (number(type) && type >= 0 && type <= 2000 && Math.floor(type) === type) {
            lastCreation.observed_type = type;
        }
        lastCreation.model_match = d.getModel() === s.model;
    }
    function create(arg) {
        var s = devices["#" + arg.name], net = ipc.network(), j;
        check(s && s.model === arg.model && s.type === arg.type && s.x === arg.x &&
            s.y === arg.y && arg.name === s.name, "UNPLANNED_DEVICE");
        check(!owned["#" + s.name] && !net.getDevice(s.name), "DUPLICATE_DEVICE");
        var before = {};
        for (j = 0; j < total; ++j) {
            var item = net.getDeviceAt(j), k = "#" + text(item.getName());
            check(!before[k], "DUPLICATE_DEVICE");
            before[k] = uuid(item);
        }
        lastCreation = {plan_type: s.type, input_type: nativeType(s), observed_type: null,
            before: total, after: null, model_match: null, status: "ADD_UNCONFIRMED"};
        var auto = workspace().addDevice(lastCreation.input_type, s.model, s.x, s.y);
        check(owner === uuid(ipc.network()), "INVENTORY_CHANGED");
        var n = count(net.getDeviceCount(), 512);
        lastCreation.after = n;
        if (auto === "") {
            // A count delta is evidence, not authority to adopt or rename.
            lastCreation.status = n === total ? "ADD_EMPTY_UNCHANGED" : "ADD_EMPTY_CHANGED";
            if (n === total + 1) {
                for (j = 0; j < n; ++j) {
                    var added = net.getDeviceAt(j);
                    if (!before["#" + text(added.getName())] && !managed(added)) {
                        readCreation(added, s);
                        break;
                    }
                }
            }
            check(false, lastCreation.status);
        }
        check(typeof auto === "string" && !before["#" + auto], "ADD_UNCONFIRMED");
        var d = net.getDevice(auto);
        check(d && d.getName() === auto, "ADD_MODEL_MISMATCH");
        readCreation(d, s);
        check(lastCreation.model_match, "ADD_MODEL_MISMATCH");
        var kind = checkType(d, s), id = uuid(d), seen = false;
        check(kind === lastCreation.observed_type, "DEVICE_TYPE_MISMATCH");
        check(n > total, "ADD_COUNT_MISMATCH");
        for (j = 0; j < n; ++j) {
            var candidate = net.getDeviceAt(j), name = text(candidate.getName());
            if (before["#" + name]) {
                check(before["#" + name] !== id && before["#" + name] === uuid(candidate),
                    "INVENTORY_CHANGED");
                delete before["#" + name];
            } else if (name === auto && !seen && uuid(candidate) === id) {
                seen = true;
            } else {
                check(managed(candidate) && !distribution["#" + name] &&
                    !devices["#" + name], "UNEXPECTED_DEVICE");
                distribution["#" + name] = uuid(candidate);
            }
        }
        check(seen && Object.keys(before).length === 0, "ADD_COUNT_MISMATCH");
        if (auto !== s.name) {
            check(!net.getDevice(s.name), "RENAME_COLLISION");
            d.setName(s.name);
        }
        owned["#" + s.name] = {id: id, kind: kind};
        d = target(s.name, true);
        total = n;
        var x = d.getXCoordinate(), y = d.getYCoordinate();
        check(number(x) && number(y), "INVALID_COORDINATES");
        lastCreation.status = "CREATED";
        return {created: true, plan_type: s.type, input_type: lastCreation.input_type,
            type: kind, x: x, y: y};
    }

    function getModule(m) {
        var s = modules["#" + m.name];
        check(s && m.name === s.name && m.model === s.model && m.slot === s.slot, "UNPLANNED_MODULE");
        return s;
    }
    function stable(d, m) {
        check(d.getPower() === true, "DEVICE_UNPOWERED");
        if (m.model === "AC-POWER-SUPPLY" && typeof d.isBooting !== "function") return true;
        var boot = d.isBooting();
        check(typeof boot === "boolean", "BOOT_UNKNOWN");
        return !boot;
    }
    function ready(m) {
        var s = getModule(m);
        return stable(target(s.name, true), s);
    }
    function ports(d, isolated, addresses) {
        var n = count(d.getPortCount(), 512), names = [], seen = {};
        for (var j = 0; j < n; ++j) {
            var p = d.getPortAt(j), name = text(p.getName());
            check(!seen["#" + name], "DUPLICATE_PORT");
            seen["#" + name] = true;
            if (isolated) check(p.getLink() === null, "MODULE_PORT_IN_USE");
            if (addresses && typeof p.getIpAddress === "function") {
                var ip = p.getIpAddress();
                if (ip && String(ip) !== "0.0.0.0") {
                    name += "=" + text(String(ip)) + "/" + text(String(p.getSubnetMask()));
                }
            }
            names.push(name);
        }
        check(n === d.getPortCount(), "PORT_INVENTORY_CHANGED");
        return names;
    }
    function exactPorts(d, expected) {
        return JSON.stringify(ports(d, true, false).sort()) === JSON.stringify(expected.slice().sort());
    }
    function layout(root, types) {
        check(root && root.getSlotCount() === types.length, "SLOT_COUNT_MISMATCH");
        for (var j = 0; j < types.length; ++j) {
            check(root.getSlotTypeAt(j) === types[j], "SLOT_TYPE_MISMATCH");
        }
    }

    // Only the measured 3650 factory profile gives collection indices
    // physical authority. No descriptor, fallback bay or second supply.
    function powerBay(d, filled) {
        var root = d.getRootModule();
        layout(root, [18, 18, 18]);
        check(root.getModuleCount() === 3 && root.getModuleAt(0) && root.getModuleAt(1),
            "FACTORY_ROOT_MISMATCH");
        var onboard = root.getModuleAt(1);
        layout(onboard, [32, 32]);
        check(onboard.getModuleCount() === 2 && onboard.getModuleAt(0) && onboard.getModuleAt(1),
            "FACTORY_BOARD_MISMATCH");
        var bay = root.getModuleAt(2), identity = "UNOBSERVABLE";
        layout(bay, [30, 30, 30, 30, 4, 4]);
        check(bay.getModuleCount() === 6, "FACTORY_BAY_MISMATCH");
        for (var j = 0; j < 6; ++j) {
            var card = bay.getModuleAt(j);
            if (filled && j === 4) {
                check(card && card.getModuleType() === 4, "SUPPLY_UNCONFIRMED");
                var label;
                try { label = card.getModuleNameAsString(); }
                catch (unavailable) { label = null; }
                if (label !== undefined && label !== null && !/^(none|null)?$/i.test(label)) {
                    check(label === "AC-POWER-SUPPLY", "SUPPLY_IDENTITY_MISMATCH");
                    identity = "MATCH";
                }
            } else {
                check(card === null, "FACTORY_SLOT_OCCUPIED");
            }
        }
        return filled ? identity : bay;
    }
    function supplyIdentity(m) {
        var s = getModule(m);
        check(s.model === "AC-POWER-SUPPLY", "NOT_A_SUPPLY");
        return powerBay(target(s.name, owner !== null), true);
    }
    function preflight(d, s) {
        if (s.model === "AC-POWER-SUPPLY") {
            check(ports(d, true, false).length === 29, "FACTORY_PORT_MISMATCH");
            var bay = powerBay(d, false);
            // The measured build lists supported parts only after tree inspection.
            var supported = d.getSupportedModule(), matches = 0;
            check(supported && count(supported.length, 256), "SUPPLY_NOT_SUPPORTED");
            for (var i = 0; i < supported.length; ++i) {
                if (typeof supported[i] === "string" &&
                    supported[i].split(":")[0] === s.model) ++matches;
            }
            check(matches === 1, "SUPPLY_NOT_SUPPORTED");
            return bay;
        }
        var isNM = s.model === "NM-4A/S", root = d.getRootModule();
        layout(root, isNM ? [18, 1] : [18]);
        var n = root.getModuleCount();
        check(n === 1 || (isNM && n === 2), "ROOT_MODULE_COUNT");
        var board = root.getModuleAt(0);
        check(board && board.getModuleType() === 18 && board.getModuleNumber() === 0 &&
            board.getPortCount() === (isNM ? 2 : 3), "ONBOARD_MISMATCH");
        if (isNM) {
            check(n === 1 || root.getModuleAt(1) === null, "NM_SLOT_OCCUPIED");
        } else {
            layout(board, [2, 2, 2, 2]);
            check(board.getModuleCount() === 4, "HWIC_SLOT_UNKNOWN");
            for (var j = 0; j < 4; ++j) check(board.getModuleAt(j) === null, "HWIC_SLOT_OCCUPIED");
        }
        check(exactPorts(d, isNM ? stock2811 : stock2911), "STOCK_PORT_MISMATCH");
        return null;
    }
    function install(m) {
        var s = getModule(m), k = "#" + s.name, d = target(s.name, true);
        check(!used[k] && stable(d, s), "MODULE_NOT_READY");
        preflight(d, s);
        used[k] = true;
        try {
            d.setPower(false);
            d = target(s.name, true);
            check(d.getPower() === false, "POWER_OFF_UNCONFIRMED");
            var bay = preflight(d, s);
            var ack = bay ? bay.addModuleAt(s.model, 4) :
                d.addModule(s.slot, s.model === "NM-4A/S" ? 1 : 2, s.model);
            check(ack === true, "MODULE_ADD_UNCONFIRMED");
        } finally {
            d = target(s.name, true);
            d.setPower(true);
            check(d.getPower() === true, "POWER_RESTORE_UNCONFIRMED");
        }
        return {applied: true, power_restored: true};
    }
    // A fresh engine can read a reopened file but cannot adopt its objects for writes.
    function moduleEffect(m, reopened) {
        var s = getModule(m), d = target(s.name, !reopened || owner !== null);
        if (!reopened) check(used["#" + s.name], "MODULE_NOT_ISSUED");
        if (!stable(d, s)) return false;
        if (s.model === "AC-POWER-SUPPLY") {
            powerBay(d, true);
            return true;
        }
        var expected = s.model === "NM-4A/S" ? stock2811.concat(nm) : stock2911.concat(hwic);
        var actual = ports(d, false, false);
        if (reopened) {
            actual = actual.filter(function (name) {
                return !(name !== "Vlan1" && /^Vlan[1-9][0-9]*$/.test(name)) &&
                    !/^(Fast|Gigabit)Ethernet0\/[0-9]+\.[1-9][0-9]*$/.test(name);
            });
        }
        check(JSON.stringify(actual.sort()) === JSON.stringify(expected.sort()),
            "SERIAL_DELTA_MISMATCH");
        return true;
    }
    function complete(m) { return moduleEffect(m, false); }
    function observed(m) { return moduleEffect(m, true); }

    function endpoint(name, label, net) {
        var d = target(name, true, net), p = d.getPort(label);
        check(p && p.getName() === label && uuid(p.getOwnerDevice()) === uuid(d), "PORT_MISMATCH");
        return p;
    }
    function link(arg) {
        var k = key(arg), e = cables[k], net = ipc.network();
        check(e && !used[k], "UNPLANNED_LINK");
        var a = endpoint(e.a, e.pa), b = endpoint(e.b, e.pb);
        check(a.getLink() === null && b.getLink() === null, "PORT_NOT_FREE");
        var left = uuid(a), right = uuid(b), n = count(net.getLinkCount(), 1024);
        check(left !== right, "IDENTICAL_PORTS");
        used[k] = true;
        check(workspace().createLink(e.a, e.pa, e.b, e.pb, e.type) === true, "LINK_UNCONFIRMED");
        a = endpoint(e.a, e.pa);
        b = endpoint(e.b, e.pb);
        var cable = a.getLink();
        check(net.getLinkCount() === n + 1 && uuid(a) === left && uuid(b) === right &&
            cable && uuid(cable) === uuid(b.getLink()) && cable.getConnectionType() === e.type,
            "LINK_READBACK_MISMATCH");
        var p = uuid(cable.getPort1()), q = uuid(cable.getPort2());
        check((p === left && q === right) || (p === right && q === left), "LINK_ENDPOINT_MISMATCH");
        var id = uuid(cable);
        check(!connected[id], "DUPLICATE_CABLE");
        connected[id] = {step: k, left: left, right: right};
        return {created: true};
    }

    // A name in the plan is not proof of ownership. Include only confirmed
    // cable receipts, not attempted steps, even when preserving partial work.
    var checkedLinks = null;
    function inventoryStable() {
        var net = ipc.network();
        return !blocked && checkedLinks !== null && uuid(net) === owner &&
            net.getDeviceCount() === total && net.getLinkCount() === checkedLinks;
    }
    function custody() {
        // Keep the receiver local to this synchronous inventory walk. Reacquire
        // the active network below before accepting any of these observations.
        var net = ipc.network(), seen = {}, bound = {}, n, i, wires = 0;
        check(owner && uuid(net) === owner && total > 0 && net.getDeviceCount() === total &&
            Object.keys(owned).length + Object.keys(distribution).length === total,
            "CUSTODY_INVENTORY_CHANGED");
        function unique(id) {
            check(!seen[id], "CUSTODY_DUPLICATE");
            seen[id] = true;
        }
        for (i = 0; i < total; ++i) {
            var d = net.getDeviceAt(i), name = text(d.getName()), id = uuid(d);
            unique(id);
            if (distribution["#" + name]) {
                check(managed(d) && id === distribution["#" + name] &&
                    id === uuid(net.getDevice(name)), "CUSTODY_PDU_CHANGED");
            } else {
                check(id === uuid(target(name, true, net)), "CUSTODY_DEVICE_CHANGED");
            }
        }
        function bind(port, expected) {
            var pid = uuid(port);
            check(!bound[pid] && pid === expected, "CUSTODY_PORT_CHANGED");
            bound[pid] = true;
        }
        n = count(net.getLinkCount(), 1024);
        for (i = 0; i < n; ++i) {
            var c = net.getLinkAt(i), cid = uuid(c), receipt = connected[cid];
            unique(cid);
            if (!receipt) {
                check(typeof c.getPort1 !== "function" && typeof c.getPort2 !== "function" &&
                    typeof c.getPort === "function", "CUSTODY_FOREIGN_LINK");
                var antenna = c.getPort(), host = antenna.getOwnerDevice();
                var hostName = text(host.getName()), spec = devices["#" + hostName];
                check(spec && (spec.type === 7 || spec.type === 27) &&
                    uuid(host) === uuid(target(hostName, true, net)), "CUSTODY_SIGNAL_OWNER");
                var radio = endpoint(hostName, text(antenna.getName()), net);
                bind(antenna, uuid(radio));
                check(cid === uuid(radio.getLink()), "CUSTODY_SIGNAL_CHANGED");
                continue;
            }
            var e = cables[receipt.step], left = endpoint(e.a, e.pa, net), right = endpoint(e.b, e.pb, net);
            bind(left, receipt.left);
            bind(right, receipt.right);
            var p = uuid(c.getPort1()), q = uuid(c.getPort2());
            check(cid === uuid(left.getLink()) && cid === uuid(right.getLink()) &&
                c.getConnectionType() === e.type &&
                ((p === receipt.left && q === receipt.right) ||
                 (p === receipt.right && q === receipt.left)), "CUSTODY_CABLE_CHANGED");
            ++wires;
        }
        check(wires === Object.keys(connected).length && n === net.getLinkCount() &&
            total === net.getDeviceCount() && owner === uuid(ipc.network()), "CUSTODY_CHANGED");
        checkedLinks = n;
        return true;
    }

    function snapshot() {
        var net = ipc.network(), n = count(net.getDeviceCount(), 512), j;
        var l = count(net.getLinkCount(), 1024), result = {devices: [], links: []};
        for (j = 0; j < n; ++j) {
            var d = net.getDeviceAt(j), x = d.getXCoordinate(), y = d.getYCoordinate();
            check(number(x) && number(y), "INVALID_COORDINATES");
            result.devices.push({name: text(d.getName()), model: text(d.getModel()),
                type: count(d.getType(), 2000), x: x, y: y, ports: ports(d, false, true)});
        }
        for (j = 0; j < l; ++j) {
            var c = net.getLinkAt(j), cable = typeof c.getPort1 === "function";
            var a = cable ? c.getPort1() : c.getPort(), b = cable ? c.getPort2() : null;
            check(a && (!cable || b), "INCOMPLETE_LINK");
            var edge = {device_a: text(a.getOwnerDevice().getName()), port_a: text(a.getName()),
                device_b: b ? text(b.getOwnerDevice().getName()) : null, port_b: b ? text(b.getName()) : null};
            if (cable) {
                edge.type = c.getConnectionType();
                check(number(edge.type) && edge.type === Math.floor(edge.type), "INVALID_CABLE_TYPE");
            }
            result.links.push(edge);
        }
        check(n === net.getDeviceCount() && l === net.getLinkCount(), "TOPOLOGY_CHANGED");
        return result;
    }
    return {create: call(create, true), creationEvidence: creationEvidence, owns: owns,
        install: call(install, true), link: call(link, true),
        ready: call(ready, false), complete: call(complete, false), observed: call(observed, false),
        supplyIdentity: call(supplyIdentity, false), custody: call(custody, false),
        inventoryStable: call(inventoryStable, false), snapshot: call(snapshot, false)};
}
