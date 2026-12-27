// The registry is built without touching IPC. Only the kernel calls run(),
// after validating arguments, binding the session and checking authorization.
function cmOperations(ipc) { return cmRegistry(ipc, false); }

function cmRegistry(ipc, primitivesOnly) {
    // Only explicit guards throw these private, fixed-code objects. Never
    // interpret an IPC exception's message as a successful refusal.
    function GuardFailure(code) { this.code = code; }
    function requireFact(condition, code) {
        if (!condition) { throw new GuardFailure(code); }
    }

    function label(value) {
        return typeof value === "string" && value.length <= 128 &&
            /\S/.test(value) && !/[\x00-\x1f\x7f]/.test(value);
    }

    function number(value) {
        return typeof value === "number" && isFinite(value);
    }

    function integer(low, high) {
        return function (value) {
            return number(value) && value % 1 === 0 && value >= low && value <= high;
        };
    }

    function coordinate(value) {
        return number(value) && Math.abs(value) <= 100000;
    }

    function ipv4(value) {
        if (typeof value !== "string" || !/^[0-9.]{7,15}$/.test(value)) { return false; }
        var octets = value.split(".");
        for (var i = 0; i < octets.length; ++i) {
            if (String(Number(octets[i])) !== octets[i] || Number(octets[i]) > 255) {
                return false;
            }
        }
        return octets.length === 4;
    }

    function mask(value) {
        if (!ipv4(value)) { return false; }
        var parts = value.split(".");
        var bits = 0;
        for (var i = 0; i < 4; ++i) { bits = (bits << 8) | Number(parts[i]); }
        return ((~bits) & (~bits + 1)) === 0;
    }

    function operation(mutates, fields, handler) {
        var keys = Object.keys(fields);
        function validate(args) {
            if (!args || typeof args !== "object" || Array.isArray(args) ||
                    Object.keys(args).length !== keys.length) { return false; }
            for (var i = 0; i < keys.length; ++i) {
                var key = keys[i];
                if (!Object.prototype.hasOwnProperty.call(args, key) ||
                        !fields[key](args[key])) { return false; }
            }
            return true;
        }
        // A guard may also be used after a partial action, e.g. during
        // module readback. Only pre-entry guards may become a refusal.
        function Refusal(code) { this.code = code; }
        function run(args, onEnter) {
            var started = false;
            function enter() {
                started = true;
                if (onEnter) { onEnter(); }
            }
            try { return handler(args, enter); }
            catch (failure) {
                if (mutates && !started && failure instanceof GuardFailure) {
                    throw new Refusal(failure.code);
                }
                throw failure;
            }
        }
        function refusalCode(failure) {
            return failure instanceof Refusal ? failure.code : null;
        }
        return {mutates: mutates, validate: validate, run: run, refusalCode: refusalCode};
    }

    function workspace() {
        return ipc.appWindow().getActiveWorkspace().getLogicalWorkspace();
    }

    function count(n) {
        requireFact(integer(0, 100000)(n), "INVALID_COUNT");
        return n;
    }

    function portAt(net, name, port) {
        var device = net.getDevice(name);
        requireFact(device && device.getName() === name, "DEVICE_MISSING");
        var result = device.getPort(port);
        requireFact(result && result.getName() === port &&
            result.getOwnerDevice().getName() === name, "PORT_MISSING");
        return result;
    }

    function describePort(port) {
        var name = port.getName();
        requireFact(label(name), "MISSING_PORT_NAME");
        // HostPort exposes IPv4 getters. Plain Port has only its label.
        if (typeof port.getIpAddress === "function") {
            var ip = port.getIpAddress();
            if (ip && String(ip) !== "0.0.0.0") {
                var subnet = port.getSubnetMask();
                requireFact(ipv4(String(ip)) && mask(String(subnet)), "UNREADABLE_IPV4");
                return name + "=" + ip + "/" + subnet;
            }
        }
        return name;
    }

    function describeDevice(device) {
        var result = {
            name: device.getName(), type: device.getType(), model: device.getModel(),
            x: device.getXCoordinate(), y: device.getYCoordinate(), ports: []
        };
        requireFact(label(result.name) && label(result.model) &&
            number(result.type) && number(result.x) && number(result.y), "INVALID_DEVICE");
        var total = count(device.getPortCount());
        for (var i = 0; i < total; ++i) {
            result.ports.push(describePort(device.getPortAt(i)));
        }
        return result;
    }

    function describeLink(link) {
        // Cable has two ports. An Antenna represents a one-ended signal.
        var cable = typeof link.getPort1 === "function" && typeof link.getPort2 === "function";
        requireFact(cable || typeof link.getPort === "function", "UNSUPPORTED_LINK");
        var a = cable ? link.getPort1() : link.getPort();
        var b = cable ? link.getPort2() : null;
        requireFact(a && (!cable || b), "INCOMPLETE_LINK");
        var result = {
            device_a: a.getOwnerDevice().getName(), port_a: a.getName(),
            device_b: b ? b.getOwnerDevice().getName() : null, port_b: b ? b.getName() : null
        };
        requireFact(label(result.device_a) && label(result.port_a) &&
            (!cable || (label(result.device_b) && label(result.port_b))), "INVALID_LINK");
        return result;
    }

    function observe() {
        var net = ipc.network();
        var devices = count(net.getDeviceCount());
        var links = count(net.getLinkCount());
        var snapshot = {devices: [], links: []};
        for (var i = 0; i < devices; ++i) {
            snapshot.devices.push(describeDevice(net.getDeviceAt(i)));
        }
        for (var j = 0; j < links; ++j) {
            snapshot.links.push(describeLink(net.getLinkAt(j)));
        }
        requireFact(devices === net.getDeviceCount() && links === net.getLinkCount(),
            "TOPOLOGY_CHANGED");
        return snapshot;
    }

    function managed(device) {
        return device.getModel() === "Power Distribution Device" && device.getPortCount() === 0;
    }

    function ordinaryCount(net) {
        var n = count(net.getDeviceCount()), result = 0;
        for (var i = 0; i < n; i++) if (!managed(net.getDeviceAt(i))) result++;
        return result;
    }

    function createDevice(args, enter) {
        requireFact(args.model !== "Power Distribution Device", "MODEL_UNAVAILABLE");
        var net = ipc.network();
        var descriptor = ipc.hardwareFactory().devices().getDescriptor(args.type, args.model);
        requireFact(descriptor && descriptor.getType() === args.type &&
            descriptor.getModel() === args.model, "MODEL_UNAVAILABLE");

        // Never rename a pre-existing object if an add returns a stale name.
        var total = count(net.getDeviceCount());
        var before = ordinaryCount(net);
        var previous = {};
        for (var i = 0; i < total; ++i) {
            var current = net.getDeviceAt(i).getName();
            requireFact(label(current), "UNKNOWN_DEVICE_NAME");
            previous["#" + current] = true;
        }
        requireFact(!previous["#" + args.name] && !net.getDevice(args.name), "DUPLICATE_NAME");
        enter();
        var nativeName = workspace().addDevice(args.type, args.model, args.x, args.y);
        requireFact(label(nativeName) && !previous["#" + nativeName] &&
            ordinaryCount(net) === before + 1, "UNCONFIRMED_ADD");
        var device = net.getDevice(nativeName);
        requireFact(device && device.getName() === nativeName && device.getType() === args.type &&
            device.getModel() === args.model, "UNEXPECTED_DEVICE");
        if (nativeName !== args.name) {
            requireFact(!net.getDevice(args.name), "DUPLICATE_NAME");
            device.setName(args.name);
        }
        requireFact(device.getName() === args.name, "RENAME_UNCONFIRMED");
        return {created: true, name: args.name, type: args.type, model: args.model};
    }

    function createLink(args, enter) {
        var net = ipc.network();
        var a = portAt(net, args.device_a, args.port_a);
        var b = portAt(net, args.device_b, args.port_b);
        requireFact(args.device_a !== args.device_b || args.port_a !== args.port_b, "SAME_PORT");
        requireFact(a.getLink() === null && b.getLink() === null, "PORT_NOT_FREE");
        enter();
        var success = workspace().createLink(
            args.device_a, args.port_a, args.device_b, args.port_b, args.cable
        );
        requireFact(success === true, "LINK_UNCONFIRMED");
        return {created: true};
    }

    function configurePort(args, dhcp, enter) {
        var port = portAt(ipc.network(), args.name, args.port);
        // Resolve all methods before the first change. No alternate interface.
        requireFact(typeof port.setDhcpClientFlag === "function" &&
            (dhcp || (typeof port.setIpSubnetMask === "function" &&
                typeof port.setDefaultGateway === "function" &&
                typeof port.setDnsServerIp === "function")), "UNSUPPORTED_HOST_PORT");
        enter();
        port.setDhcpClientFlag(dhcp);
        if (!dhcp) {
            port.setIpSubnetMask(args.address, args.mask);
            port.setDefaultGateway(args.gateway);
            port.setDnsServerIp(args.dns);
        }
        return {configured: true};
    }


    function exactDevice(name) {
        var d = ipc.network().getDevice(name);
        requireFact(d && d.getName() === name, "DEVICE_MISSING");
        return d;
    }

    // Root slots only. The numeric slot index is not a module array index.
    function moduleInventory(device) {
        var power = device.getPower();
        requireFact(typeof power === "boolean", "POWER_UNOBSERVABLE");
        var root = device.getRootModule();
        var total = count(root.getModuleCount());
        var modules = [];
        for (var i = 0; i < total; ++i) {
            var card = root.getModuleAt(i);
            var slot = card.getSlotPath();
            var type = card.getModuleType();
            var model = card.getDescriptor().getModel();
            requireFact(label(slot) && number(type) && label(model), "MODULE_UNOBSERVABLE");
            modules.push({slot: slot, type: type, model: model});
        }
        return {power: power, modules: modules};
    }

    function installModule(args, enter) {
        var d = exactDevice(args.name);
        var before = moduleInventory(d);
        var slot = Number(args.slot);
        var root = d.getRootModule();
        requireFact(slot < count(root.getSlotCount()), "SLOT_MISSING");
        for (var i = 0; i < before.modules.length; ++i) {
            var path = before.modules[i].slot;
            requireFact(/^(0|[1-9][0-9]*)(\/|$)/.test(path), "UNKNOWN_SLOT_PATH");
            requireFact(path.split("/")[0] !== args.slot, "SLOT_OCCUPIED");
        }

        // Obtain the type from the native slot, never an external model table.
        var type = root.getSlotTypeAt(slot);
        requireFact(integer(0, 19)(type) && d.getDescriptor().isModuleTypeSupported(type) === true,
            "MODULE_TYPE_UNSUPPORTED");
        var desc = ipc.hardwareFactory().modules().getDescriptor(type, args.model);
        requireFact(desc && desc.getType() === type && desc.getModel() === args.model,
            "MODULE_MODEL_UNAVAILABLE");
        requireFact(typeof d.addModule === "function" && typeof d.setPower === "function",
            "MODULE_INSTALL_UNAVAILABLE");
        enter();
        try {
            if (before.power) { d.setPower(false); }
            requireFact(d.getPower() === false, "POWER_OFF_UNCONFIRMED");
            requireFact(d.addModule(args.slot, type, args.model) === true, "ADD_MODULE_FAILED");
        } finally {
            if (before.power || d.getPower() !== false) { d.setPower(before.power); }
            requireFact(d.getPower() === before.power, "POWER_RESTORE_UNCONFIRMED");
        }

        var after = moduleInventory(d);
        requireFact(after.modules.length === before.modules.length + 1, "MODULE_COUNT_UNCONFIRMED");
        for (var j = 0; j < after.modules.length; ++j) {
            var card = after.modules[j];
            if (card.slot === args.slot && card.model === args.model && card.type === type) {
                return {installed: true, slot: card.slot, type: card.type, model: card.model};
            }
        }
        throw new Error("INSTALL_UNCONFIRMED");
    }

    var commands = {
        show_ip_interface_brief: "show ip interface brief",
        show_interfaces_trunk: "show interfaces trunk",
        show_etherchannel_summary: "show etherchannel summary"
    };

    function validHostname(value) {
        return typeof value === "string" && /^[A-Za-z](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/.test(value);
    }

    // Neither elevate privileges nor advance a pager. Only use an already
    // idle privileged terminal. Refuse any ambiguous rendering of the prompt.
    function idleRouter(name) {
        var d = exactDevice(name);
        var hostname = d.getHostName();
        requireFact(d.getPower() === true && validHostname(hostname), "IOS_UNAVAILABLE");
        var line = d.getConsoleLine();
        requireFact(line.getOwnerDevice().getName() === name && line.getCommandInput() === "" &&
            line.getMode() === "enable" && line.getPrompt() === hostname + "#", "CONSOLE_BUSY");
        var text = line.getOutput();
        requireFact(typeof text === "string" &&
            text.replace(/[ \t\r\n]+$/, "").split(/[\r\n]/).pop() === line.getPrompt(),
            "PROMPT_NOT_READY");
        return d;
    }

    function queryIos(args, enter) {
        var d = idleRouter(args.name);
        var line = d.getIpcTerminalLine();
        requireFact(line.getOwnerDevice().getName() === args.name &&
            line.getCommandInput() === "" && line.getMode() === "enable" &&
            line.getPrompt() === d.getHostName() + "#", "IPC_LINE_BUSY");
        enter();
        var result = d.enterCommand(commands[args.query], "enable");
        // Cisco specifies a pair. Fail closed on other JS representations.
        var tuple = Array.isArray(result) && result.length === 2;
        var status = tuple ? result[0] : result && result.first;
        var text = tuple ? result[1] : result && result.second;
        requireFact(status === 0 && typeof text === "string" && /\S/.test(text) &&
            text.length <= 65536 && !/--More--|[\x00\x08\x1b]/.test(text), "IOS_INCOMPLETE");
        return {query: args.query, status: status, output: text};
    }

    function setHostname(args, enter) {
        var d = idleRouter(args.name);
        // Cisco exposes a typed hostname setter. Avoid a CLI mode change.
        enter();
        d.setHostName(args.hostname);
        requireFact(d.getHostName() === args.hostname, "HOSTNAME_UNCONFIRMED");
        return {hostname: args.hostname};
    }

    var registry = {
        "module.observe": operation(false, {name: label},
            function (args) { return moduleInventory(exactDevice(args.name)); }),
        "module.install": operation(true, {
            name: label, model: label,
            slot: function (v) {
                return typeof v === "string" && /^(0|[1-9][0-9]{0,2})$/.test(v) && Number(v) <= 255;
            },
            power_cycle: function (v) { return v === true; }
        }, installModule),
        "ios.query": operation(true, {
            name: label,
            query: function (v) {
                return typeof v === "string" && Object.prototype.hasOwnProperty.call(commands, v);
            }
        }, queryIos),
        "ios.hostname": operation(true, {name: label, hostname: validHostname}, setHostname),
        "topology.observe": operation(false, {}, observe),
        "device.create": operation(true, {
            name: label, model: label, type: integer(0, 40), x: coordinate, y: coordinate
        }, createDevice),
        "link.create": operation(true, {
            device_a: label, port_a: label, device_b: label, port_b: label, cable: integer(8100, 8114)
        }, createLink),
        "endpoint.static": operation(true, {
            name: label, port: label, address: ipv4, mask: mask, gateway: ipv4, dns: ipv4
        }, function (args, enter) { return configurePort(args, false, enter); }),
        "endpoint.dhcp": operation(true, {name: label, port: label},
            function (args, enter) { return configurePort(args, true, enter); })
    };
    // The standalone operation unit harness tests the primitive handlers.
    // Every packaged build supplies all four registries.
    if (primitivesOnly) return registry;
    var api = {operation: operation, label: label, coordinate: coordinate, integer: integer,
        requireFact: requireFact, workspace: workspace, portAt: portAt, createDevice: createDevice, managed: managed, ordinaryCount: ordinaryCount,
        createLink: createLink, observe: observe, exactDevice: exactDevice, idleRouter: idleRouter,
        ipv4: ipv4, mask: mask, configurePort: configurePort};
    function add(group) {
        Object.keys(group).forEach(function (name) {
            requireFact(!Object.prototype.hasOwnProperty.call(registry, name), "DUPLICATE_OPERATION");
            registry[name] = group[name];
        });
    }
    var lab = cmLab(ipc, api);
    add(lab);
    add(cmIos(ipc, api));
    var services = cmServices(ipc, api);
    add(services);
    add(cmScale(ipc, api, services));
    registry["device.create"] = lab["lab.create"];
    registry["link.create"] = lab["lab.connect"];
    Object.keys(registry).forEach(function (name) {
        var op = registry[name];
        if (!op || !op.mutates || name.indexOf("lab.") === 0 ||
                name === "device.create" || name === "link.create") return;
        var run = op.run;
        var guard = operation(true, {}, function (args, enter) {
            api.assertOwned(args.name);
            return run(args, function () {
                api.assertOwned(args.name);
                enter();
            });
        });
        var original = op.refusalCode;
        op.run = guard.run;
        op.refusalCode = function (failure) {
            return guard.refusalCode(failure) || original(failure);
        };
    });
    return registry;
}
