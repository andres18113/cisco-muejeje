/* Cisco's installed IpcAPI/class_cisco_device.html, enterCommand(command, mode):
 * "global" starts global configuration. "" continues in the current mode.
 * CLI_switchIOS.htm and CLI_routerIOS15.htm describe the fixed commands.
 * A successful receipt covers command admission only. A fresh state read
 * must establish the requested behavior before a caller reports success. */
function cmIos(ipc, api) {
    var check = api.requireFact;
    var isVlan = api.integer(2, 1001);
    function physical(value) {
        return typeof value === "string" &&
            /^(?:Ethernet|FastEthernet|GigabitEthernet|TenGigabitEthernet|Serial)(?:0|[1-9][0-9]?)(?:\/(?:0|[1-9][0-9]?)){1,2}$/.test(value);
    }
    function ethernet(value) {
        return physical(value) && !/^Serial/.test(value);
    }
    function unicast(value) {
        if (!api.ipv4(value)) return false;
        var first = Number(value.split(".")[0]);
        return first > 0 && first !== 127 && first < 224;
    }
    function bits(ip) {
        var octets = ip.split(".");
        var n = 0;
        for (var i = 0; i < 4; i++) n = (n << 8) | Number(octets[i]);
        return n;
    }
    function prefixMask(prefix) {
        return prefix ? -1 << (32 - prefix) : 0;
    }
    function dotted(n) {
        return [n >>> 24, (n >>> 16) & 255, (n >>> 8) & 255, n & 255].join(".");
    }
    function network(args) {
        return (args.prefix === 0 || unicast(args.network)) &&
            (bits(args.network) & ~prefixMask(args.prefix)) === 0;
    }
    function host(args) {
        var inverse = ~bits(args.mask) >>> 0;
        var suffix = bits(args.address) & inverse;
        return inverse >= 3 && inverse < 4294967295 && suffix !== 0 && suffix !== inverse;
    }
    function configure(role, fields, steps, constraint) {
        var op = api.operation(true, fields, function (args, enter) {
            var d = api.exactDevice(args.name), type = d.getType();
            var router = type === 0;
            var sw = type === 1 || type === 16 || type === 17;
            check(role === "router" ? router : role === "switch" ? sw : router || sw,
                "IOS_WRONG_ROLE");
            var target = api.idleRouter(args.name);
            if (Object.prototype.hasOwnProperty.call(fields, "port")) {
                var port = target.getPort(args.port);
                check(port && port.getName() === args.port &&
                    port.getOwnerDevice().getName() === args.name, "PORT_MISSING");
            }
            var hostname = target.getHostName();
            function ready(suffix) {
                var line = target.getIpcTerminalLine();
                var state = api.terminalState(target, line);
                if (state.blocked || !state.owned || !state.empty ||
                        line.getPrompt() !== hostname + suffix) return false;
                if (suffix === "#") return state.mode === "enable";
                if (state.mode === "global" || state.mode === "config") return true;
                if (suffix === "(config-if)#") {
                    // A 2911 reports intG for GigabitEthernet. Never accept a
                    // different family merely because its prompt looks right.
                    return /^(interface|config-if)$/.test(state.mode) ||
                        state.mode === "int" + args.port.charAt(0);
                }
                if (suffix === "(config-vlan)#") return /^(vlan|config-vlan)$/i.test(state.mode);
                return false;
            }
            var commands = steps(args);
            commands.push(["end", "#"]);
            enter();
            for (var i = 0; i < commands.length; ++i) {
                var output = api.submit(target, commands[i][0], i === 0 ? "global" : "", i + 1);
                check(output.length <= 4096 && !/%/.test(output) &&
                    ready(commands[i][1]), "IOS_INCOMPLETE");
            }
            return {accepted: commands.length};
        });
        if (constraint) {
            var checkFields = op.validate;
            op.validate = function (args) { return checkFields(args) && constraint(args); };
        }
        return op;
    }
    function onPort(args, commands) {
        var steps = [["interface " + args.port, "(config-if)#"]];
        for (var i = 0; i < commands.length; ++i) steps.push([commands[i], "(config-if)#"]);
        return steps;
    }
    return {
        "ios.interface": configure("either", {
            name: api.label, port: physical, enabled: function (v) { return typeof v === "boolean"; }
        }, function (a) {
            return onPort(a, [a.enabled ? "no shutdown" : "shutdown"]);
        }),
        "ios.address": configure("router", {name: api.label, port: physical,
            address: unicast, mask: api.mask}, function (a) {
            return onPort(a, ["ip address " + a.address + " " + a.mask]);
        }, host),
        "ios.vlan": configure("switch", {name: api.label, vlan: isVlan}, function (a) {
            return [["vlan " + a.vlan, "(config-vlan)#"]];
        }),
        "ios.access": configure("switch", {name: api.label, port: ethernet, vlan: isVlan},
            function (a) {
                return onPort(a, ["switchport mode access", "switchport access vlan " + a.vlan]);
            }),
        "ios.trunk": configure("switch", {name: api.label, port: ethernet}, function (a) {
            return onPort(a, ["switchport mode trunk"]);
        }),
        "ios.route": configure("router", {
            name: api.label, network: api.ipv4, prefix: api.integer(0, 32), next_hop: unicast
        }, function (a) {
            var mask = dotted(prefixMask(a.prefix));
            return [["ip route " + a.network + " " + mask + " " + a.next_hop, "(config)#"]];
        }, network)
    };
}
