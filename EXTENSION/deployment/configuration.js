// The only input is the compiler's sealed, in-memory plan. No mailbox,
// console automation, dynamically evaluated code or retained IPC objects.
function cmClosedConfiguration(ipc, plan, owns) {
    var devices = {}, originals = {}, pins = {}, sequence = [];
    var position = 0, step = 0, failed = false, busy = false, boot = null;
    var expected = null, boundMac = null, claimed = {}, readings = {};
    var submitted = 0, accepted = 0, queries = 0, last = null;
    var iosByName = {}, readPhones = {}, clients = {}, behind = {}, held = [], bound = {};
    var restarts = [], restarted = 0, restarting = null;

    var fault, uncabled = null;
    function check(ok, code) {
        if (!ok) {
            fault = new Error(code);
            throw fault;
        }
    }
    function item(name) {
        return devices["@" + name];
    }
    // Only the deployment sequencer receives physical creation authority.
    // The reader on a reopened copy has no such receipts and cannot apply.
    function matches(name, d) {
        if (!d || d.getName() !== name) return false;
        if (owns) check(owns(name, d) === true, "CONFIG_OWNER_CHANGED");
        return true;
    }
    function exact(name) {
        var target = item(name), d = ipc.network().getDevice(name);
        check(target && matches(name, d) && d.getModel() === target.model, "CONFIG_DEVICE");
        var actual = d.getType();
        check(actual === target.type ||
            (target.model === "Printer-PT" && target.type === 8 && actual === 10) ||
            (target.model === "Laptop-PT" && target.type === 17 && actual === 18) ||
            (target.type === 27 && actual === 39 &&
                /^(Motion Detector|Smoke Detector|Webcam|Humiture Monitor|Temperature Monitor)$/.test(target.model)),
            "CONFIG_DEVICE");
        return d;
    }
    function port(d, name) {
        var p = d.getPort(name);
        check(p && p.getName() === name && matches(d.getName(), p.getOwnerDevice()),
              "CONFIG_PORT");
        return p;
    }
    function address(raw) {
        check(typeof raw === "string" &&
            /^([a-f\d]{12}|[a-f\d]{4}(\.[a-f\d]{4}){2}|[a-f\d]{2}(:[a-f\d]{2}){5}|[a-f\d]{2}(-[a-f\d]{2}){5})$/i.test(raw),
            "PHONE_MAC");
        var mac = raw.toLowerCase().replace(/[.:-]/g, "");
        check(/^[0-9a-f]{12}$/.test(mac) && !/^(000000000000|ffffffffffff)$/.test(mac) &&
              !(parseInt(mac.slice(0, 2), 16) & 1), "PHONE_MAC");
        return mac.slice(0, 4) + "." + mac.slice(4, 8) + "." + mac.slice(8);
    }
    function handset(a) {
        var d = exact(a.phone);
        check(d.getModel() === "7960" && a.phone_port === "Switch" &&
            a.mac_port === "Vlan1", "PHONE_TARGET");
        return d;
    }
    // CME gets the first MAC in native port order that has 12 hex digits and
    // is not zero, as V5 did. That port must be Vlan1. Stop at the first hit,
    // normally index 0, because every native read costs memory. No fallback.
    function phone(a) {
        var d = handset(a);
        for (var i = 0, total = 1; i < total; i++) {
            var p = d.getPortAt(i);
            check(p && matches(a.phone, p.getOwnerDevice()), "CONFIG_PORT");
            var raw = p.getMacAddress(), text = String(raw).replace(/[.:-]/g, "");
            if (/^[a-f\d]{12}$/i.test(text) && !/^0+$/.test(text)) {
                check(p.getName() === a.mac_port, "PHONE_MAC_SOURCE");
                return address(raw);
            }
            if (!i) total = d.getPortCount();
            check(typeof total === "number" && total % 1 === 0 && total > 0 && total <= 32,
                "PHONE_MAC_SOURCE");
        }
        check(false, "PHONE_MAC_SOURCE");
    }
    // The cabled port has a different MAC. Track it apart from the CME one.
    function cable(a) {
        return address(port(handset(a), a.phone_port).getMacAddress());
    }
    function endpoint(a) {
        return a.kind === "set_endpoint_static" || a.kind === "set_endpoint_dhcp";
    }
    // Narrow the renderer's vocabulary further to the canonical deployment.
    // The plan itself is authenticated by the enclosing one-use controller.
    var joined = plan.profile === "radio-profile-only" || plan.profile === "radio-stock" ||
        plan.profile === "radio-align" || plan.profile === "radio-six" || plan.profile === "radio-zone";
    var grammar = {
        configure_hostname: /^hostname [A-Za-z][A-Za-z0-9-]{0,62}$/,
        create_vlan: /^vlan \d+;name [A-Za-z0-9-]+;exit$/,
        configure_access_port: /^interface (Fast|Gigabit)Ethernet[\d/]+;switchport mode access;switchport access vlan \d+;exit$/,
        configure_trunk: /^interface (Fast|Gigabit)Ethernet[\d/]+;(switchport trunk encapsulation dot1q;)?switchport mode trunk;switchport trunk allowed vlan [\d,]+;exit$/,
        configure_routed_interface: /^interface Serial\d+\/\d+;ip address [\d.]+ [\d.]+;no shutdown;exit$/,
        configure_radio_gateway: /^interface FastEthernet0\/0;ip address [\d.]+ [\d.]+;no shutdown;exit$/,
        configure_subinterface: /^(interface FastEthernet[\d/]+;no shutdown;exit;)?interface FastEthernet[\d/]+\.\d+;encapsulation dot1Q \d+;ip address [\d.]+ [\d.]+;exit$/,
        configure_dhcp_pool: /^ip dhcp excluded-address [\d.]+( [\d.]+)?;ip dhcp pool [A-Z_-]+;network [\d.]+ [\d.]+;default-router [\d.]+;exit$/,
        configure_stp: /^spanning-tree mode pvst(;spanning-tree vlan \d+ priority \d+)*$/,
        configure_stp_edge_port: /^interface (Fast|Gigabit)Ethernet[\d/]+;spanning-tree portfast;spanning-tree bpduguard enable;exit$/,
        configure_ripv2: /^router rip;version 2;no auto-summary(;network [\d.]+)+(;passive-interface FastEthernet[\d/]+\.\d+)+;exit$/,
        enable_call_control: /^telephony-service;max-ephones \d+;max-dn \d+;no auto-reg-ephone;exit$/,
        configure_call_control_source: /^telephony-service;ip source-address [\d.]+ port 2000;exit$/,
        create_extension: /^ephone-dn \d+;number \d+;exit$/,
        bind_phone_to_extension: /^ephone \d+;mac-address \{\{PHONE_MAC\}\};type 7960;button 1:\d+;exit$/,
        configure_voice_dhcp_option: /^ip dhcp pool [A-Z_-]+;option 150 ip [\d.]+;exit$/,
        generate_phone_configuration_files: /^telephony-service;create cnf-files;exit$/,
        voice_signal: /^interface (Fast|Gigabit)Ethernet[\d/]+;switchport mode access;switchport access vlan \d+;switchport voice vlan 20;exit$/
    };
    function ipv4(s) {
        return typeof s === "string" && /^\d{1,3}(\.\d{1,3}){3}$/.test(s) &&
            s.split(".").every(function (n) { return String(+n) === n && +n < 256; });
    }
    // The six ordered remote peers are exclusive to this sealed topology.
    // Validate against the fixed prefixes independently of the host compiler.
    var sites = ["Router0", "Router3", "Router4"], peers = 0;
    var routes = {
        Router0: [400, "40..", "172.18.20.1"],
        Router3: [500, "500.", "172.17.20.1"],
        Router4: [300, "30..", "172.16.20.1"]
    };
    function peer(a, d, lines) {
        var from = sites[Math.floor(peers / 2)];
        var to = sites.filter(function (name) { return name !== from; })[peers % 2];
        var route = routes[to];
        check(plan.profile === "full" && d.model === "2811" && d.type === 0 &&
            a.phase === "control" && peers < 6 && a.name === from &&
            a.id === "peer/" + from + "/" + to && lines.length === 4 &&
            lines[0] === "dial-peer voice " + route[0] + " voip" &&
            lines[1] === "destination-pattern " + route[1] &&
            lines[2] === "session target ipv4:" + route[2] && lines[3] === "exit",
            "DIAL_PLAN");
        peers++;
    }
    function admit(a) {
        var key = "@" + a.id, d = item(a.name), lines = a.commands;
        check(typeof a.id === "string" && a.id && !pins[key] && d && Array.isArray(lines),
              "CONFIG_PLAN");
        if (endpoint(a)) {
            check(a.phase === "configuration" && !lines.length && ipv4(a.mask) &&
                ipv4(a.gateway) && (a.dns === "" || ipv4(a.dns)) &&
                (a.kind === "set_endpoint_dhcp" ? ipv4(a.network) &&
                    a.prefix > 0 && a.prefix <= 30 && a.prefix % 1 === 0 :
                    ipv4(a.address)), "ENDPOINT_PLAN");
            check(d.model === "AccessPoint-PT" ? a.port === "Port 0" &&
                a.kind === "set_endpoint_static" :
                /^(PC-PT|Laptop-PT|Printer-PT)$/.test(d.model) &&
                a.port === "FastEthernet0", "ENDPOINT_TARGET");
            if (a.kind === "set_endpoint_dhcp") {
                check(plan.profile === "full" && !clients["@" + a.name] &&
                    ((d.model === "PC-PT" && d.type === 8) ||
                     (d.model === "Laptop-PT" && d.type === 17)), "ENDPOINT_TARGET");
                clients["@" + a.name] = true;
            }
        } else if (a.kind === "remote_dial_peer") {
            peer(a, d, lines);
        } else if (a.kind === "configure_dial_rule") {
            check(d.model === "2811" && a.phase === "voice" && !lines.length &&
                a.local === true, "DIAL_PLAN");
        } else {
            var control = /^(configure_stp|configure_stp_edge_port|configure_ripv2)$/.test(a.kind);
            var voice = /^(enable_call_control|configure_call_control_source|create_extension|bind_phone_to_extension|configure_voice_dhcp_option|generate_phone_configuration_files|voice_signal)$/.test(a.kind);
            check(a.kind !== "configure_radio_gateway" || joined, "IOS_PLAN");
            var router = /^(configure_radio_gateway|configure_routed_interface|configure_subinterface|configure_dhcp_pool|configure_ripv2)$/.test(a.kind) ||
                (voice && a.kind !== "voice_signal");
            check(a.phase === (control ? "control" : voice ? "voice" : "configuration") &&
                (a.kind === "configure_hostname" || (d.model === "2811") === router) &&
                /^(2811|3560-24PS|3650-24PS|2960-24TT)$/.test(d.model) &&
                Object.prototype.hasOwnProperty.call(grammar, a.kind) &&
                lines.length <= 32 && lines.every(function (s) {
                    return typeof s === "string" && /^[ -~]{1,160}$/.test(s) && s.indexOf(";") < 0;
                }) && grammar[a.kind].test(lines.join(";")), "IOS_PLAN");
            if (a.kind === "bind_phone_to_extension") {
                check(item(a.phone) && item(a.phone).model === "7960" && a.phone_port === "Switch" &&
                    a.mac_port === "Vlan1" && lines[0] === "ephone " + a.directory_index &&
                    lines[3] === "button 1:" + a.directory_index, "PHONE_PLAN");
            }
            if (a.kind === "voice_signal") {
                var parent = originals[key.slice(0, -6)];
                check(a.id.slice(-6) === "/voice" && parent &&
                    parent.kind === "configure_access_port" && parent.name === a.name &&
                    parent.commands.slice(0, -1).join(";") === lines.slice(0, -2).join(";"),
                    "VOICE_SIGNAL_PLAN");
            }
        }
        if (lines.length) {
            var group = "@" + a.name;
            if (!iosByName[group]) iosByName[group] = [];
            iosByName[group].push(a);
        }
        sequence.push(a);
        originals[key] = a;
        pins[key] = JSON.stringify(a);
    }
    plan.devices.forEach(function (d) {
        check(!item(d.name), "CONFIG_DEVICE");
        devices["@" + d.name] = {model: d.model, type: d.type};
    });
    // A client cabled through a phone has no path before the late phone cable.
    // Hold its single DHCP start until after the voice signals.
    plan.links.forEach(function (edge) {
        if (item(edge.a) && item(edge.a).model === "7960" && edge.pa === "PC") behind["@" + edge.b] = true;
        if (item(edge.b) && item(edge.b).model === "7960" && edge.pb === "PC") behind["@" + edge.a] = true;
    });
    var inserted = false, stage = 0;
    plan.actions.forEach(function (a) {
        check(!peers || a.kind === "remote_dial_peer", "DIAL_PLAN");
        var index = ["configuration", "voice", "control"].indexOf(a.phase);
        check(index >= stage && a.kind !== "voice_signal", "CONFIG_PHASE");
        stage = index;
        if (!inserted && a.phase === "control") {
            (plan.voice_signals || []).forEach(function (signal) {
                check(signal.kind === "voice_signal" && stage === 2, "VOICE_SIGNAL_PLAN");
                admit(signal);
            });
            held.forEach(admit);
            inserted = true;
        }
        if (a.kind === "set_endpoint_dhcp" && behind["@" + a.name]) held.push(a);
        else admit(a);
    });
    check(peers === 0 || peers === 6, "DIAL_PLAN");
    check(inserted || !(held.length || (plan.voice_signals || []).length), "VOICE_SIGNAL_ORDER");
    // One fixed CDP restart for each switch with a voice signal. These rows
    // stay outside the sequence because startup cannot show a restart.
    var speakers = {};
    (plan.voice_signals || []).forEach(function (signal) { speakers["@" + signal.name] = true; });
    (plan.cdp_refresh || []).forEach(function (row) {
        check(plan.profile === "full" && speakers["@" + row.name] === true &&
            /^(3560-24PS|3650-24PS)$/.test(item(row.name).model) &&
            JSON.stringify(row.commands) === '["no cdp run","cdp run"]', "CDP_SCOPE");
        speakers["@" + row.name] = false;
        restarts.push({row:row, pin:JSON.stringify(row)});
    });
    check(plan.profile !== "full" || !plan.cdp_refresh || Object.keys(speakers).every(function (key) {
        return speakers[key] === false;
    }), "CDP_SCOPE");

    function pinned(a) {
        var key = "@" + a.id;
        check(originals[key] === a && JSON.stringify(a) === pins[key], "CONFIG_CHANGED");
    }
    function protectedCall(fn) {
        check(!failed && !busy, "CONFIG_BLOCKED");
        busy = true;
        try { return fn(); }
        catch (error) {
            failed = true;
            throw error === fault && fault ? fault : new Error("CONFIG_UNCERTAIN");
        } finally { busy = false; }
    }

    function booting(d) {
        check(d.getPower() === true, "CONFIG_POWER");
        var value = d.isBooting();
        check(typeof value === "boolean", "IOS_BOOT_STATE");
        return value;
    }
    // A console setup message can coexist with a usable IPC line. Never
    // answer it, change the console mode, or read terminal input as a command.
    function terminal(d) {
        var name = d.getName(), hostname = d.getHostName();
        check(typeof hostname === "string" && /^[A-Za-z][A-Za-z0-9-]{0,62}$/.test(hostname) &&
            d.getEnablePassword() === "" && d.getEnableSecret() === "", "IOS_IDENTITY");
        var consoleLine = d.getConsoleLine(), line = d.getIpcTerminalLine();
        check(matches(name, consoleLine.getOwnerDevice()) &&
            consoleLine.getCommandInput() === "" && matches(name, line.getOwnerDevice()) &&
            line.getCommandInput() === "", "IOS_BUSY");
        var mode = line.getMode(), prompt = line.getPrompt();
        check(typeof mode === "string" && /^[A-Za-z0-9_-]{1,40}$/.test(mode) &&
            typeof prompt === "string", "IOS_STATE");
        var history = typeof line.getOutput === "function";
        if (history) {
            var text = line.getOutput();
            check(typeof text === "string" && text.length <= 262144, "IOS_HISTORY");
            var rows = text.split(/[\r\n]/);
            while (rows.length) {
                var tail = rows.pop().trim();
                if (!tail || /^%[A-Z][A-Z0-9_]*-\d+-[A-Z0-9_]+\s*:/.test(tail)) continue;
                check(tail === prompt, "IOS_BUSY");
                break;
            }
        }
        return {mode: mode, host: hostname, prompt: prompt, history: history};
    }
    function idle(d) {
        var state = terminal(d);
        check((state.mode === "logout" && !state.history && state.prompt === "") ||
              (state.mode === "enable" && state.prompt === state.host + "#") ||
              (state.mode === "user" && state.prompt === state.host + ">"), "IOS_NOT_IDLE");
        return state.host;
    }
    function submit(d, command, mode, limit) {
        if (mode === "enable") queries++;
        else submitted++;
        last = {stage: "submit", status: null, reason: null, mode: null, suffix: null};
        var reply = d.enterCommand(command, mode);
        var pair = Array.isArray(reply), text = pair ? reply[1] : reply && reply.second;
        var status = pair ? reply[0] : reply && reply.first;
        last.status = typeof status === "number" && status % 1 === 0 && status >= 0 && status <= 4 ? status : null;
        check((pair ? reply.length === 2 && reply[0] === 0 : reply && reply.first === 0) &&
            typeof text === "string" && text.length <= limit &&
            !/--\s*more\s*--|password\s*:|username\s*:|\[confirm\]|\[yes\/no\]|[\x00\x08\x1b]/i.test(text),
            "IOS_INCOMPLETE");
        // Permit only the PortFast advisory for the exact edge command.
        var output = text.replace(/^%[A-Z][A-Z0-9_]*-\d+-[A-Z0-9_]+\s*:.*$/gm, "");
        if (command === "spanning-tree portfast") {
            output = output.replace(/^%Warning: portfast should only be enabled on ports connected to a single\s+host[. ]*/im, "")
                .replace(/^%Portfast has been configured on [A-Za-z0-9/]+ but will only/im, "");
        }
        // Keep a fixed word for diagnosis, never the terminal text.
        var why = /invalid input|ambiguous command|incomplete command|command rejected|overlaps/i.exec(output) ||
            /%/.exec(output);
        last.reason = why ? why[0].toLowerCase() : null;
        check(!why, "IOS_REJECTED");
        return text;
    }
    function postcondition(state, c, host) {
        var suffix = expected ? expected.suffix : "(config)#";
        var family = expected ? expected.family : "";
        if (c === "end") suffix = "#";
        else if (c === "exit") suffix = "(config)#";
        else if (c.indexOf("interface ") === 0) {
            family = c.charAt(10);
            suffix = c.indexOf(".") >= 0 ? "(config-subif)#" : "(config-if)#";
        } else if (c.indexOf("vlan ") === 0) suffix = "(config-vlan)#";
        else if (c.indexOf("ip dhcp pool ") === 0) suffix = "(dhcp-config)#";
        else if (c.indexOf("dial-peer voice ") === 0) suffix = "(config-dial-peer)#";
        else if (c === "router rip") suffix = "(config-router)#";
        else if (c === "telephony-service") suffix = "(config-telephony)#";
        else if (c.indexOf("ephone-dn ") === 0) suffix = "(config-ephone-dn)#";
        else if (c.indexOf("ephone ") === 0) suffix = "(config-ephone)#";
        else if (c.indexOf("hostname ") === 0) host = c.slice(9);
        var mode = state.mode, tail = state.prompt.slice(state.host.length);
        last.stage = "prompt";
        last.mode = mode;
        last.suffix = state.prompt.indexOf(state.host) === 0 &&
            /^(\([a-z-]{1,24}\))?[#>]$/.test(tail) ? tail : "OTHER";
        check(state.host === host && state.prompt === host + suffix, "IOS_PROMPT");
        if (suffix === "#") check(mode === "enable", "IOS_MODE");
        else if (suffix === "(config)#") check(/^(global|config)$/.test(mode), "IOS_MODE");
        else if (suffix === "(config-if)#" || suffix === "(config-subif)#") {
            // Only intG is recorded as measured. Serial and subinterface names are
            // not measured. The exact prompt decides. Refuse EXEC and other families.
            check(!/^(logout|user|enable)$/.test(mode) &&
                (!/^int[A-Z]/.test(mode) || mode.charAt(3) === family), "IOS_MODE");
        } else {
            check(!/^(logout|user|enable|int[A-Z])$/.test(mode), "IOS_MODE");
            if (suffix === "(config-dial-peer)#") {
                check(!/^(global|config)$/.test(mode), "IOS_MODE");
            }
        }
        if (expected && expected.suffix === suffix) {
            check(mode === expected.mode, "IOS_MODE");
        }
        expected = {mode: mode, host: host, suffix: suffix, family: family};
    }
    function iosStep(a, d) {
        var host;
        if (step === 0) host = idle(d);
        else {
            var current = terminal(d);
            host = current.host;
            check(host === expected.host && current.mode === expected.mode &&
                current.prompt === host + expected.suffix, "IOS_CHANGED");
        }
        var c = a.commands[step] || "end";
        if (a.kind === "bind_phone_to_extension") {
            var mac = phone(a), kept = uncabled && uncabled["@" + a.phone];
            check(kept, "PHONE_PREFLIGHT");
            check(kept.mac === mac && (step || kept.cable === cable(a)), "PHONE_CHANGED");
            if (!step) {
                check(!claimed[mac], "PHONE_DUPLICATE");
                claimed[mac] = true;
                boundMac = mac;
            }
            check(mac === boundMac, "PHONE_CHANGED");
            if (c === "mac-address {{PHONE_MAC}}") c = "mac-address " + mac;
        }
        if (c.indexOf("interface ") === 0) port(d, c.slice(10).split(".")[0]);
        submit(d, c, step ? "" : "global", 4096);
        postcondition(terminal(exact(a.name)), c, host);
        if (a.kind === "bind_phone_to_extension") {
            check(phone(a) === boundMac, "PHONE_CHANGED");
            if (c === "end") bound["@" + a.phone] = {action: a, mac: boundMac};
        }
        return c === "end";
    }

    // A bridge AP has a physical port, but no measured HostPort IPv4 API.
    // An incomplete or new API surface is not the known absent-channel case.
    function noAddress(d, p) {
        return d.getModel() === "AccessPoint-PT" &&
            typeof p.getIpAddress !== "function" && typeof p.setIpSubnetMask !== "function" &&
            typeof d.getIpAddress !== "function" && typeof d.setIpSubnetMask !== "function";
    }
    // Pc.setDhcpFlag is device-wide. Only the measured stock clients
    // have exactly one wired data interface and the companion Bluetooth port.
    function clientPort(d, p, enabled) {
        check(d.getPortCount() === 2 && typeof p.isDhcpClientOn === "function" &&
            typeof p.getIpAddress === "function" && typeof p.getSubnetMask === "function",
            "ENDPOINT_UNSUPPORTED");
        var id = p.getObjectUuid(), wired = false, bluetooth = false;
        check(typeof id === "string" &&
            /^\{[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\}$/i.test(id) &&
            /[1-9a-f]/i.test(id), "ENDPOINT_IDENTITY");
        for (var i = 0; i < 2; i++) {
            var candidate = d.getPortAt(i);
            check(candidate && matches(d.getName(), candidate.getOwnerDevice()), "CONFIG_PORT");
            if (candidate.getName() === "FastEthernet0") wired = candidate.getObjectUuid() === id;
            else if (candidate.getName() === "Bluetooth") bluetooth = true;
        }
        check(wired && bluetooth, "ENDPOINT_PORTS");
        check(p.isDhcpClientOn() === enabled, enabled ? "DHCP_MODE_UNCONFIRMED" : "DHCP_MODE_PRESET");
        return id;
    }
    function enableClient(a, d, p) {
        check(step === 0 && typeof d.setDhcpFlag === "function", "ENDPOINT_UNSUPPORTED");
        var id = clientPort(d, p, false);
        submitted++;
        var result = d.setDhcpFlag(true);
        check(result === undefined || result === null || result === true, "ENDPOINT_REJECTED");
        var after = exact(a.name);
        check(clientPort(after, port(after, a.port), true) === id, "ENDPOINT_CHANGED");
        return true; // Mode only. hostRead measures addressing independently.
    }
    function staticStep(a, p) {
        check(typeof p.setDhcpClientFlag === "function" &&
            typeof p.setIpSubnetMask === "function" && typeof p.setDefaultGateway === "function" &&
            (!a.dns || typeof p.setDnsServerIp === "function"), "ENDPOINT_UNSUPPORTED");
        submitted++;
        var result;
        if (step === 0) result = p.setDhcpClientFlag(false);
        else if (step === 1) result = p.setIpSubnetMask(a.address, a.mask);
        else if (step === 2) result = p.setDefaultGateway(a.gateway);
        else result = p.setDnsServerIp(a.dns);
        check(result !== false, "ENDPOINT_REJECTED");
        port(exact(a.name), a.port);
        return step === (a.dns ? 3 : 2);
    }
    function progress(done, code) {
        var result = {done: done, code: code, accepted: step, verified: false};
        if (done) {
            position++;
            step = 0;
            expected = boundMac = boot = null;
        }
        return result;
    }
    function apply(a) {
        return protectedCall(function () {
            check(typeof owns === "function", "CONFIG_READ_ONLY");
            check(a && a === sequence[position] && !restarting, "CONFIG_ORDER");
            pinned(a);
            var d = exact(a.name), done;
            if (boot) {
                var observed = Date.now();
                check(observed >= boot.last && observed - boot.start < 180000, "IOS_BOOT_TIMEOUT");
            }
            if (a.kind === "configure_dial_rule") return progress(true, "LOCAL_DIAL_RULE");
            if (endpoint(a)) {
                var p = port(d, a.port);
                if (noAddress(d, p)) {
                    check(step === 0, "ENDPOINT_CHANGED");
                    return progress(true, "AP_NO_ADDRESS_CHANNEL");
                }
                done = a.kind === "set_endpoint_dhcp" ? enableClient(a, d, p) : staticStep(a, p);
            } else {
                if (booting(d)) {
                    check(!step, "IOS_REBOOTED");
                    var now = boot ? observed : Date.now();
                    if (!boot) boot = {start: now, last: now, polls: 0};
                    check(++boot.polls <= 1200, "IOS_BOOT_TIMEOUT");
                    boot.last = now;
                    return progress(false, "WAIT_BOOT");
                }
                done = iosStep(a, d);
            }
            step++;
            accepted++;
            return progress(done, done ? "ACCEPTED" : "NEXT");
        });
    }

    // One command per call, only between the last voice step and the first
    // control step. A row can be skipped but never repeated or reordered.
    function restart(row) {
        return protectedCall(function () {
            check(typeof owns === "function", "CONFIG_READ_ONLY");
            var index = restarts.map(function (r) { return r.row; }).indexOf(row);
            check(index >= 0 && JSON.stringify(row) === restarts[index].pin, "CONFIG_CHANGED");
            check(position > 0 && position < sequence.length && boot === null &&
                sequence[position - 1].phase !== "control" && sequence[position].phase === "control" &&
                (restarting ? restarting === row : step === 0 && index >= restarted), "CONFIG_ORDER");
            restarted = index + 1;
            restarting = row;
            var d = exact(row.name);
            check(!booting(d), "IOS_REBOOTED");
            var done = iosStep(row, d), count = ++step;
            accepted++;
            if (done) {
                step = 0;
                expected = restarting = null;
            }
            return {done: done, accepted: count};
        });
    }

    function reading(code, ok) {
        return {code: code, verified: ok === true};
    }
    function match(ok) {
        return reading(ok ? "MATCH" : "DRIFT", ok);
    }
    function hostRead(d, a) {
        var p = port(d, a.port);
        if (noAddress(d, p)) return reading("AP_NO_ADDRESS_CHANNEL");
        var ip = d.getProcess("HostIpProcess");
        if (!ip || !matches(a.name, ip.getOwnerDevice()) ||
            typeof p.getIpAddress !== "function" || typeof p.getSubnetMask !== "function" ||
            typeof p.isDhcpClientOn !== "function") return reading("UNOBSERVABLE");
        var address = String(p.getIpAddress()), mask = String(p.getSubnetMask());
        var gateway = String(ip.getDefaultGateway()), dhcp = p.isDhcpClientOn();
        if (!ipv4(address) || !ipv4(mask) || !ipv4(gateway) || typeof dhcp !== "boolean") {
            return reading("UNOBSERVABLE");
        }
        var ok = mask === a.mask && gateway === a.gateway;
        if (a.dns) {
            var dns = d.getProcess("DnsClient");
            if (!dns || !matches(a.name, dns.getOwnerDevice())) return reading("UNOBSERVABLE");
            ok = ok && String(dns.getServerIp()) === a.dns;
        }
        if (a.kind === "set_endpoint_dhcp") {
            var addr = bits(address), start = bits(a.network), size = Math.pow(2, 32 - a.prefix);
            ok = ok && dhcp && address !== a.gateway && addr > start && addr < start + size - 1;
        } else ok = ok && !dhcp && address === a.address;
        var result = match(ok);
        result.address = address; // The controller checks duplicate leases across actions.
        return result;
    }
    function bits(s) {
        return s.split(".").reduce(function (n, value) { return n * 256 + Number(value); }, 0);
    }
    // Direct getters on an already identified phone-facing switch port. A
    // missing, failing or odd getter reads as null and never stops the run.
    function voicePort(p, lines) {
        function get(name, type) {
            try {
                var v = typeof p[name] === "function" ? p[name]() : null;
                return typeof v === type && (type === "boolean" ||
                    (v % 1 === 0 && Math.abs(v) < 65536)) ? v : null;
            } catch (ignored) { return null; }
        }
        var mode = get("getAdminOpMode", "number"), access = get("getAccessVlan", "number");
        var voice = get("getVoipVlanId", "number");
        var result = mode === null || access === null || voice === null ? reading("UNOBSERVABLE") :
            match(mode === 3 && access === +lines[2].split(" ").pop() &&
                voice === +lines[3].split(" ").pop());
        result.mode = mode;
        result.access = access;
        result.voice = voice;
        result.up = get("isPortUp", "boolean");
        result.protocol = get("isProtocolUp", "boolean");
        return result;
    }
    function observe(a) {
        return protectedCall(function () {
            check(step === 0 && boot === null, "CONFIG_PENDING");
            pinned(a);
            var d = exact(a.name), kind = a.kind, lines = a.commands;
            if (endpoint(a)) return hostRead(d, a);
            if (kind === "configure_dial_rule") return reading("LOCAL_DIAL_RULE");
            if (booting(d)) return reading("WAIT_BOOT");
            if (kind === "configure_hostname") return match(d.getHostName() === lines[0].slice(9));
            if (kind === "bind_phone_to_extension") {
                phone(a); // MAC visibility alone says nothing about registration.
                return reading("PHONE_MAC_ONLY");
            }
            if (kind === "voice_signal") return voicePort(port(d, lines[0].slice(10)), lines);
            if (kind === "configure_access_port" || kind === "configure_trunk") {
                var p = port(d, lines[0].slice(10));
                if (typeof p.getAdminOpMode !== "function") return reading("UNOBSERVABLE");
                if (kind === "configure_trunk") {
                    return reading(p.getAdminOpMode() === 2 ? "TRUNK_MODE_ONLY" : "DRIFT");
                }
                if (typeof p.getAccessVlan !== "function") return reading("UNOBSERVABLE");
                return match(p.getAdminOpMode() === 3 && p.getAccessVlan() === +lines[2].split(" ").pop());
            }
            if (kind === "configure_routed_interface" || kind === "configure_subinterface") {
                var name, addr;
                lines.forEach(function (c) {
                    if (c.indexOf("interface ") === 0) name = c.slice(10);
                    if (c.indexOf("ip address ") === 0) addr = c.split(" ");
                });
                var iface = d.getPort(name);
                if (!iface || typeof iface.getIpAddress !== "function" ||
                    typeof iface.getSubnetMask !== "function") return reading("UNOBSERVABLE");
                check(iface.getName() === name && matches(a.name, iface.getOwnerDevice()),
                    "CONFIG_PORT");
                return reading(String(iface.getIpAddress()) === addr[2] &&
                    String(iface.getSubnetMask()) === addr[3] ? "IP_MASK_ONLY" : "DRIFT");
            }
            return reading("UNOBSERVABLE");
        });
    }

    var arpIndex = 0;
    function query(name, command, slot) {
        var key = name + ":" + command + (slot ? ":" + slot : "");
        check(step === 0 && boot === null && !readings[key], "IOS_READ_ORDER");
        var d = exact(name);
        check(/^(2811|3560-24PS|3650-24PS|2960-24TT)$/.test(d.getModel()) &&
            !booting(d), "IOS_UNAVAILABLE");
        var host = idle(d), identity;
        var profile = plan.profile === "routing-core" || plan.profile === "full";
        if (profile && (command === "show ip interface brief" || command === "show ephone")) {
            check(host === name, "IOS_IDENTITY");
        }
        if (command === "show ip dhcp binding") {
            var integrated = plan.profile === "full" && plan === CM_PLAN &&
                typeof owns === "function" && /^Router[034]$/.test(name);
            check((joined || integrated) && host === name && d.getModel() === "2811", "IOS_IDENTITY");
        }
        if (command === "show ip route rip" || command === "show startup-config" || command === "show arp") {
            check(profile && host === name, "IOS_IDENTITY");
            if (command !== "show startup-config") {
                check(/^Router[034]$/.test(name) && d.getModel() === "2811", "IOS_IDENTITY");
            } else {
                check(plan === CM_PLAN && iosByName["@" + name], "IOS_TARGET");
            }
            identity = d.getObjectUuid();
            check(typeof identity === "string" &&
                /^\{[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\}$/i.test(identity) &&
                /[1-9a-f]/i.test(identity), "IOS_IDENTITY");
        }
        readings[key] = true;
        var text, after;
        try { text = submit(d, command, "enable", command === "show ip dhcp binding" && !integrated ? 4096 : 262144); }
        finally {
            // Do not hide loss of ownership behind an incomplete reply.
            after = exact(name);
            if (identity) check(after.getObjectUuid() === identity, "IOS_IDENTITY");
        }
        var line = terminal(after);
        check(line.host === host, "IOS_IDENTITY");
        check(line.mode === "enable" && line.prompt === host + "#" &&
            (command === "show ip dhcp binding" || /\S/.test(text)), "IOS_INCOMPLETE");
        return text;
    }
    function serial(name, label) {
        return protectedCall(function () {
            check(/^Serial\d+\/\d+$/.test(label) && plan.links.some(function (edge) {
                return edge.type === 8106 && ((edge.a === name && edge.pa === label) ||
                    (edge.b === name && edge.pb === label));
            }), "SERIAL_PORT");
            port(exact(name), label);
            var text = query(name, "show controllers " + label);
            var headers = text.match(/^Interface\s+\S+/gmi) || [];
            var roles = text.match(/^(DCE|DTE)\b[^\r\n]*/gmi) || [];
            check(headers.length === 1 && headers[0].split(/\s+/)[1] === label &&
                roles.length === 1, "SERIAL_INCOMPLETE");
            var dce = /^DCE /i.test(roles[0]);
            var rate = /\bclock rate\s+([1-9][0-9]{0,8})\b/i.exec(roles[0]);
            check(dce ? rate : !/clock rate/i.test(roles[0]), "SERIAL_CLOCK");
            return {code: "CONTROLLER", verified: true, role: dce ? "DCE" : "DTE",
                clock: dce ? Number(rate[1]) : null};
        });
    }

    // Typed reads only. On this build show controllers stops at a pager and
    // would leave the IPC line busy. A down line can still be negotiating.
    function wire(name, label) {
        return protectedCall(function () {
            check(step === 0 && boot === null, "CONFIG_PENDING");
            check(plan.links.some(function (edge) {
                return edge.type === 8106 && ((edge.a === name && edge.pa === label) ||
                    (edge.b === name && edge.pb === label));
            }), "SERIAL_PORT");
            var d = exact(name), p = port(d, label);
            if (booting(d)) return reading("WAIT_BOOT");
            if (typeof p.isPortUp !== "function" || typeof p.isProtocolUp !== "function") {
                return reading("UNOBSERVABLE");
            }
            var up = p.isPortUp(), protocol = p.isProtocolUp();
            if (typeof up !== "boolean" || typeof protocol !== "boolean") return reading("UNOBSERVABLE");
            var clock = typeof p.getClockRate === "function" ? p.getClockRate() : null;
            var result = reading(up && protocol ? "LINE_UP" : "LINE_DOWN");
            result.up = up;
            result.protocol = protocol;
            result.clock = clock % 1 === 0 && clock >= 0 && typeof clock === "number" ? clock : null;
            return result;
        });
    }

    // One independent EXEC query per device. Match complete lines inside the
    // correct parent only. IOS may omit defaults or canonicalize the text.
    // Never expose the configuration or infer registration/forwarding from it.
    function running(name) {
        return protectedCall(function () {
            var targets = [];
            check(!readings[name + ":show running-config"], "IOS_READ_ORDER");
            (iosByName["@" + name] || []).forEach(function (a) {
                pinned(a);
                targets.push({id: a.id, kind: a.kind, commands: a.commands.map(function (command) {
                    if (command !== "mac-address {{PHONE_MAC}}") return command;
                    var mac = phone(a);
                    check(!readPhones[mac], "PHONE_DUPLICATE");
                    readPhones[mac] = true;
                    return "mac-address " + mac;
                })});
            });
            check(targets.length && typeof cmClosedRunning === "function", "IOS_TARGET");
            var text = query(name, "show running-config");
            return cmClosedRunning(text, exact(name).getHostName(), targets, check);
        });
    }
    return {
        available: function (name) {
            return protectedCall(function () { return !booting(exact(name)); });
        },
        owns: owns,
        // The bindings need each phone MAC before its only cable exists. Read
        // them all before the first command. An unreadable MAC stops the run.
        phones: function () {
            return protectedCall(function () {
                check(!uncabled && !position && !step && owns, "PHONE_PREFLIGHT");
                uncabled = {};
                var seen = {}, total = 0;
                sequence.forEach(function (a) {
                    if (a.kind !== "bind_phone_to_extension") return;
                    var row = {cable:cable(a), mac:phone(a)};
                    check(row.mac !== row.cable, "PHONE_MAC_SOURCE");
                    check(!seen[row.mac] && !seen[row.cable] && !uncabled["@" + a.phone],
                        "PHONE_DUPLICATE");
                    uncabled["@" + a.phone] = row;
                    seen[row.mac] = seen[row.cable] = true;
                    total++;
                });
                return total;
            });
        },
        // Once cabled, a phone must keep the MAC already sent to CME and the
        // MAC its cabled port had in the preflight.
        linked: function (name) {
            return protectedCall(function () {
                var row = bound["@" + name];
                check(row && phone(row.action) === row.mac &&
                    cable(row.action) === uncabled["@" + name].cable, "PHONE_CHANGED");
                return true;
            });
        },
        steps: function () { return sequence.slice(); },
        status: function () {
            return {index: position, step: step, submitted: submitted, accepted: accepted,
                queries: queries, blocked: failed, last: last};
        },
        // Internal fixed queries for cmClosedTelemetry. Never journal the table text.
        _ephones: function (name) { return protectedCall(function () { return query(name, "show ephone"); }); },
        _rip: function (name) { return protectedCall(function () { return query(name, "show ip route rip"); }); },
        _arp: function (name, slot) {
            return protectedCall(function () {
                var order = ["Router3:0-before","Router3:0-after","Router4:2-before",
                    "Router4:2-after","Router4:6-before","Router4:6-after"];
                check(typeof cmTrafficArp === "function" && plan === CM_PLAN && plan.profile === "full" &&
                    typeof owns === "function" && typeof slot === "string" &&
                    order[arpIndex] === name + ":" + slot, "IOS_READ_ORDER");
                ++arpIndex;
                return query(name, "show arp", slot);
            });
        },
        _leases: function (name) { return protectedCall(function () { return query(name, "show ip dhcp binding"); }); },
        _startup: function (name) { return protectedCall(function () { return query(name, "show startup-config"); }); },
        _brief: function (name) { return protectedCall(function () { return query(name, "show ip interface brief"); }); },
        apply: apply, restart: restart, observe: observe, serial: serial, wire: wire,
        running: running
    };
}
