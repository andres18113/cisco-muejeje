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
                if ((mutates || handler === observeModules) && !started && failure instanceof GuardFailure) {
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

    // Bounded stock candidates on this build. Never consult the factory at runtime.
    function qualifiedDevice(type, model) {
        return (type === 0 && model === "2911") ||
            (type === 0 && model === "2811") ||
            (type === 16 && model === "3560-24PS") ||
            (type === 16 && model === "3650-24PS") ||
            (type === 12 && model === "7960") ||
            (type === 1 && model === "2960-24TT") ||
            (type === 8 && model === "PC-PT") ||
            (type === 9 && model === "Server-PT");
    }

    function createDevice(args, enter) {
        requireFact(qualifiedDevice(args.type, args.model) &&
            ipc.appWindow().getVersion() === "9.0.1.0858", "MODEL_UNAVAILABLE");
        var net = ipc.network();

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

    function validSlotType(type) {
        return integer(0, 32)(type) || type === 2000;
    }

    // Module array indices are not physical slot numbers. Read the paths
    // and scalar facts directly, never through hardware descriptors.
    function inventoryLevel(parent, prefix, result, router) {
        var slots = parent.getSlotCount();
        var total = parent.getModuleCount();
        requireFact(integer(0, 32)(slots) && integer(0, slots)(total), "INVALID_COUNT");
        var i, type;
        for (i = 0; i < slots; ++i) {
            type = parent.getSlotTypeAt(i);
            requireFact(validSlotType(type), "MODULE_UNOBSERVABLE");
            result.slots.push({slot: prefix + i, type: type});
        }
        // PT 9.0.1.0858 counts four empty HWIC positions as four module
        // entries. Only the measured onboard layout admits null children.
        var positions = router && prefix === "0/" && slots === 4 && total === 4 &&
            result.slots.length === 5 && result.slots[0].type === 18;
        for (i = 1; positions && i < 5; ++i) positions = result.slots[i].type === 2;
        var seen = {};
        for (i = 0; i < total; ++i) {
            var card = parent.getModuleAt(i);
            if (positions && card === null) continue;
            requireFact(card, "MODULE_UNOBSERVABLE");
            var path = card.getSlotPath();
            // The stock board has no path. Use its own number, never its
            // array index. An unlocated child still blocks installation.
            if (router && prefix === "" && path === "" && total === 1 &&
                    slots === 1 && result.slots[0].type === 18 &&
                    card.getModuleNumber() === 0 && card.getModuleType() === 18 &&
                    card.getPortCount() === 3) path = "0";
            if (positions && (path === "" || path === "0" || path === undefined)) {
                path = null;
            } else {
                requireFact(label(path) && path.indexOf(prefix) === 0, "UNKNOWN_SLOT_PATH");
                var index = Number(path.slice(prefix.length));
                requireFact(integer(0, slots - 1)(index) && prefix + index === path &&
                    !seen[path], "UNKNOWN_SLOT_PATH");
                seen[path] = true;
            }
            type = card.getModuleType();
            var model = card.getModuleNameAsString();
            requireFact(validSlotType(type) && typeof model === "string", "MODULE_UNOBSERVABLE");
            if (/^(none|null)?$/i.test(model)) model = null;
            requireFact(model === null || label(model), "MODULE_UNOBSERVABLE");
            result.modules.push({slot: path, type: type, model: model});
            if (path === "0" && type === 18) {
                result.onboardPorts = card.getPortCount();
                requireFact(integer(0, 256)(result.onboardPorts), "MODULE_UNOBSERVABLE");
                inventoryLevel(card, "0/", result, router);
            }
        }
        requireFact(parent.getSlotCount() === slots && parent.getModuleCount() === total,
            "MODULE_UNOBSERVABLE");
    }

    function moduleInventory(device, isolated) {
        var power = device.getPower();
        requireFact(typeof power === "boolean", "POWER_UNOBSERVABLE");
        var result = {power: power, modules: [], slots: [], ports: []};
        if (device.getModel() === "2911") {
            result.booting = device.isBooting();
            requireFact(typeof result.booting === "boolean", "MODULE_UNOBSERVABLE");
        }
        inventoryLevel(device.getRootModule(), "", result, result.booting !== undefined);
        var total = device.getPortCount();
        requireFact(integer(0, 256)(total), "INVALID_COUNT");
        for (var i = 0; i < total; ++i) {
            var port = device.getPortAt(i);
            var name = port && port.getName();
            requireFact(label(name) && result.ports.indexOf(name) < 0, "MODULE_UNOBSERVABLE");
            if (isolated) requireFact(port.getLink() === null, "MODULE_INSTALL_UNAVAILABLE");
            result.ports.push(name);
        }
        requireFact(device.getPortCount() === total && device.getPower() === power,
            "MODULE_UNOBSERVABLE");
        return result;
    }

    function observeModules(args) {
        return moduleInventory(exactDevice(args.name));
    }

    function hardwareTarget(name) {
        return primitivesOnly ? exactDevice(name) : api.assertOwned(name);
    }

    function sameHardware(before, after) {
        return after.onboardPorts === before.onboardPorts &&
            JSON.stringify(after.modules) === JSON.stringify(before.modules) &&
            JSON.stringify(after.slots) === JSON.stringify(before.slots);
    }

    function installModule(args, enter) {
        var d = hardwareTarget(args.name);
        requireFact(args.power_cycle === true && args.slot === "0/0" && args.model === "HWIC-2T" &&
            ipc.appWindow().getVersion() === "9.0.1.0858" && d.getType() === 0 &&
            d.getModel() === "2911" && ipc.network().getLinkCount() === 0 &&
            typeof d.addModule === "function" && typeof d.setPower === "function",
            "MODULE_INSTALL_UNAVAILABLE");
        var before = moduleInventory(d, true);
        requireFact(before.power && before.booting === false, "MODULE_INSTALL_UNAVAILABLE");
        var board = before.modules[0];
        requireFact(board && board.slot === "0" && board.type === 18 &&
            before.slots[0].type === 18 && before.onboardPorts === 3,
            "MODULE_TYPE_UNSUPPORTED");
        requireFact(before.modules.length === 1, "SLOT_OCCUPIED");
        var target;
        for (var i = 0; i < before.slots.length; ++i) {
            if (before.slots[i].slot === args.slot) target = before.slots[i];
        }
        requireFact(target, "SLOT_MISSING");
        requireFact(target.type === 2, "MODULE_TYPE_UNSUPPORTED");

        // MEG-4 on 9.0.1.0858 exposed only the onboard module even after
        // expansion. Only the complete port delta is an observable effect.
        var stock = ["GigabitEthernet0/0", "GigabitEthernet0/1", "GigabitEthernet0/2", "Vlan1"];
        var serial = ["Serial0/0/0", "Serial0/0/1"];
        requireFact(before.ports.indexOf(serial[0]) < 0 && before.ports.indexOf(serial[1]) < 0,
            "SLOT_OCCUPIED");
        requireFact(JSON.stringify(before.ports.sort()) === JSON.stringify(stock),
            "MODULE_INSTALL_UNAVAILABLE");
        enter();
        d = hardwareTarget(args.name);
        try {
            d.setPower(false);
            var off = moduleInventory(hardwareTarget(args.name), true);
            requireFact(off.power === false && sameHardware(before, off) &&
                JSON.stringify(off.ports.sort()) === JSON.stringify(stock) &&
                ipc.network().getLinkCount() === 0, "POWER_OFF_UNCONFIRMED");
            d = hardwareTarget(args.name);
            requireFact(d.getPower() === false, "POWER_OFF_UNCONFIRMED");
            requireFact(d.addModule(args.slot, target.type, args.model) === true, "ADD_MODULE_FAILED");
        } finally {
            d = hardwareTarget(args.name);
            d.setPower(true);
            requireFact(d.getPower() === true, "POWER_RESTORE_UNCONFIRMED");
        }
        // Ports can appear late. The host compares independent observations
        // after boot before it can verify the expansion.
        return {applied: true, power_restored: true};
    }

    var commands = {
        show_ip_route: "show ip route",
        show_vlan_brief: "show vlan brief",
        show_ip_interface_brief: "show ip interface brief",
        show_interfaces_trunk: "show interfaces trunk",
        show_etherchannel_summary: "show etherchannel summary"
    };

    function validHostname(value) {
        return typeof value === "string" && /^[A-Za-z](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/.test(value);
    }

    // Never return terminal history, input, authentication material or arbitrary
    // prompt text. The visible console and the Cisco IPC line are independent.
    function terminalState(d, line) {
        var host = d.getHostName();
        var mode = line.getMode(), prompt = line.getPrompt();
        // Cisco's internal TerminalLine lacks the console output accessor.
        // On that line the synchronous command result supplies the output.
        var hasHistory = typeof line.getOutput === "function";
        var history = hasHistory ? line.getOutput() : "";
        var suffix = prompt === host + "#" ? "#" : prompt === host + ">" ? ">" :
            prompt === "" ? "empty" : prompt === host + "(config)#" ? "(config)#" :
            prompt === host + "(config-if)#" ? "(config-if)#" :
            prompt === host + "(config-vlan)#" ? "(config-vlan)#" : "other";
        var owned = line.getOwnerDevice().getName() === d.getName();
        var empty = line.getCommandInput() === "";
        var lines = typeof history === "string" ? history.split(/[\r\n]/) : [];
        var tail = null;
        while (lines.length) {
            var candidate = lines.pop().replace(/^\s+|\s+$/g, "");
            if (!candidate || /^%[A-Z][A-Z0-9_]*-\d+-[A-Z0-9_]+\s*:/.test(candidate)) continue;
            tail = candidate;
            break;
        }
        if (tail === null && typeof history === "string") tail = "";
        var blocked = typeof history !== "string" || tail === null || (tail !== "" && tail !== prompt);
        return {
            owned: owned, empty: empty, suffix: suffix, blocked: blocked, history: hasHistory,
            mode: typeof mode === "string" && /^[A-Za-z0-9_-]{0,32}$/.test(mode) ? mode : "other",
            ready: owned && empty && !blocked && validHostname(host) &&
                ((mode === "enable" && suffix === "#") || (mode === "user" && suffix === ">") ||
                (mode === "logout" && suffix === "empty" && !hasHistory))
        };
    }

    function available(d) {
        return d.getPower() === true && validHostname(d.getHostName()) &&
            d.isBooting() === false && d.getEnablePassword() === "" && d.getEnableSecret() === "";
    }

    var lastCommand = null;
    function iosPorts(d) {
        var rows = [];
        if (typeof d.getPortCount !== "function") return rows;
        var total = d.getPortCount();
        requireFact(integer(0, 512)(total), "INVALID_COUNT");
        for (var i = 0; i < total; ++i) {
            var port = d.getPortAt(i);
            requireFact(port && port.getOwnerDevice().getName() === d.getName(), "PORT_MISSING");
            var row = {name: port.getName()};
            if (typeof port.getAdminOpMode === "function" && typeof port.getAccessVlan === "function") {
                row.admin = port.getAdminOpMode();
                row.vlan = port.getAccessVlan();
            }
            if (typeof port.getIpAddress === "function") {
                row.address = port.getIpAddress();
                row.mask = port.getSubnetMask();
            }
            rows.push(row);
        }
        return rows;
    }

    function iosState(args) {
        api.assertOwned(args.name);
        var d = exactDevice(args.name);
        return {
            hostname: d.getHostName(), available: available(d), ports: iosPorts(d),
            ipc: terminalState(d, d.getIpcTerminalLine()),
            console: terminalState(d, d.getConsoleLine()),
            last: lastCommand && lastCommand.name === args.name ? lastCommand : null
        };
    }

    function idleRouter(name) {
        var d = exactDevice(name);
        requireFact(available(d), "IOS_UNAVAILABLE");
        var consoleLine = d.getConsoleLine();
        requireFact(consoleLine.getOwnerDevice().getName() === name &&
            consoleLine.getCommandInput() === "", "CONSOLE_BUSY");
        var line = d.getIpcTerminalLine();
        requireFact(terminalState(d, line).ready, "IPC_LINE_BUSY");
        return d;
    }

    function submit(d, command, mode, step) {
        lastCommand = {name: d.getName(), step: step, shape: "exception"};
        var result = d.enterCommand(command, mode);
        var tuple = Array.isArray(result);
        var status = tuple ? result[0] : result && result.first;
        var text = tuple ? result[1] : result && result.second;
        lastCommand.shape = tuple ? "array" : typeof result;
        lastCommand.status = integer(0, 4)(status) ? status : null;
        lastCommand.output = typeof text;
        if (result && typeof result === "object") {
            lastCommand.fields = Object.keys(result).filter(function (key) {
                return /^(0|1|first|second|status|output|value|result|commandStatus|commandOutput)$/.test(key);
            });
        }
        requireFact((!tuple || result.length === 2) && status === 0 &&
            typeof text === "string" && !/--More--|password:|username:|\[confirm\]|\[yes\/no\]|[\x00\x08\x1b]/i.test(text), "IOS_INCOMPLETE");
        return text;
    }

    function queryIos(args, enter) {
        var d = idleRouter(args.name);
        enter();
        var text = submit(d, commands[args.query], "enable", 1);
        requireFact(/\S/.test(text) && text.length <= 65536 && !/^\s*%/m.test(text) &&
            terminalState(d, d.getIpcTerminalLine()).ready, "IOS_INCOMPLETE");
        return {query: args.query, status: 0, output: text};
    }

    function setHostname(args, enter) {
        var d = idleRouter(args.name);
        // The native setter can leave the old IPC prompt. Keep both changes
        // on the owned IPC line and check the renamed prompt before continuing.
        enter();
        var output = submit(d, "hostname " + args.hostname, "global", 1);
        var state = terminalState(d, d.getIpcTerminalLine());
        requireFact(output.length <= 4096 && !/%/.test(output) &&
            d.getHostName() === args.hostname && state.owned && state.empty &&
            !state.blocked && state.suffix === "(config)#" &&
            (state.mode === "global" || state.mode === "config"), "HOSTNAME_UNCONFIRMED");
        output = submit(d, "end", "", 2);
        state = terminalState(d, d.getIpcTerminalLine());
        requireFact(output.length <= 4096 && !/%/.test(output) &&
            d.getHostName() === args.hostname && state.ready && state.mode === "enable",
            "HOSTNAME_UNCONFIRMED");
        return {hostname: args.hostname};
    }

    var registry = {
        "module.observe": operation(false, {name: label}, observeModules),
        "module.install": operation(true, {
            name: label, model: label,
            slot: function (v) {
                return v === "0/0" || (typeof v === "string" &&
                    /^(0|[1-9][0-9]{0,2})$/.test(v) && Number(v) <= 255);
            },
            power_cycle: function (v) { return v === true; }
        }, installModule),
        "ios.state": operation(false, {name: label}, iosState),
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
        createLink: createLink, observe: observe, exactDevice: exactDevice, idleRouter: idleRouter, submit: submit, terminalState: terminalState,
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
                api.markChanged(args.name, name === "module.install");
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
