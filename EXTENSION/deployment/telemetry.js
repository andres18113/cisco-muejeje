// Passive checks against the sealed CP-SCALE profile. Only fixed EXEC reads
// are issued. No call, ping, configuration, pager continuation or retransmit.
function cmClosedTelemetry(ipc, plan, owns) {
    var reader, hosts = [], targets = {};
    var phones = {}, assignments = {}, devices = {}, failed = false, fault;

    function requireFact(ok, code) {
        if (!ok) {
            fault = new Error(code);
            throw fault;
        }
    }
    function host(name) {
        requireFact(typeof name === "string" && targets["@" + name], "TELEMETRY_HOST");
        return targets["@" + name];
    }
    function validIp(ip) {
        return typeof ip === "string" && /^\d{1,3}(\.\d{1,3}){3}$/.test(ip) &&
            ip.split(".").every(function (part) { return String(+part) === part && +part < 256; });
    }
    function unique(index, key) {
        requireFact(!index["@" + key], "TELEMETRY_DUPLICATE");
        index["@" + key] = true;
    }
    plan.devices.forEach(function (d) { devices["@" + d.name] = d; });
    plan.verification.l3.forEach(function (entry) {
        var name = entry.name, key = "@" + name, d = devices[key];
        requireFact(d && d.model === "2811" && d.type === 0 && validIp(entry.address),
            "TELEMETRY_ROUTER");
        if (!targets[key]) {
            targets[key] = {name: name, interfaces: [], ports: {}, bindings: [], indices: {}};
            hosts.push(name);
        }
        var t = targets[key];
        unique(t.ports, entry.port);
        t.interfaces.push({port: entry.port, address: entry.address});
        if (entry.port === "FastEthernet0/0.20") {
            requireFact(entry.mask === "255.255.255.0", "TELEMETRY_VOICE_NETWORK");
            t.gateway = entry.address;
        }
    });
    if (hosts.length) reader = cmClosedConfiguration(ipc, plan, owns);
    plan.actions.forEach(function (a) {
        if (a.kind !== "bind_phone_to_extension") return;
        unique(phones, a.phone);
        assignments["@" + a.phone] = a;
    });
    var assigned = {}, numbers = {};
    plan.verification.extensions.forEach(function (entry) {
        var t = host(entry.name), a = assignments["@" + entry.phone];
        var d = devices["@" + entry.phone];
        requireFact(t.gateway && d && d.model === "7960" && d.type === 12 &&
            a && a.name === entry.name && a.phone_port === "Switch" && a.mac_port === "Vlan1" &&
            a.directory_index === entry.directory_index && a.extension === entry.extension &&
            typeof a.extension === "string" && /^\d{4}$/.test(a.extension), "TELEMETRY_BINDING");
        unique(t.indices, a.directory_index);
        unique(assigned, entry.phone);
        unique(numbers, a.extension);
        t.bindings.push({id: a.id, phone: a.phone, index: a.directory_index, extension: a.extension});
    });
    requireFact(Object.keys(assigned).length === Object.keys(phones).length, "TELEMETRY_PLAN");

    function guarded(name, fn) {
        requireFact(!failed, "TELEMETRY_BLOCKED");
        try { return fn(host(name)); }
        catch (e) {
            failed = true;
            if (e && e === fault) throw e;
            // Native exceptions may contain a full terminal capture.
            throw new Error("TELEMETRY_INCOMPLETE");
        }
    }
    // Only fixed query reply errors and local table parsing failures are
    // recoverable. Device, line ownership and phone checks remain fatal.
    function table(t, parse) {
        try { return parse(t); }
        catch (e) {
            if (e && e === fault) requireFact(false, "TELEMETRY_TABLE");
            if (e && /^(IOS_INCOMPLETE|IOS_REJECTED|IOS_HISTORY|IOS_NOT_IDLE|IOS_STATE)$/.test(e.message)) {
                requireFact(false, "TELEMETRY_REPLY");
            }
            throw e;
        }
    }
    function lines(text, t, command) {
        var rows = text.split(/\r\n?|\n/).map(function (s) { return s.trim(); }).filter(Boolean);
        if (rows[0] === command || rows[0] === t.name + "#" + command) rows.shift();
        while (rows[rows.length - 1] === t.name + "#") rows.pop();
        requireFact(rows.length && rows.every(function (s) {
            return s.indexOf("#") < 0 && s !== command;
        }), "TELEMETRY_WINDOW");
        return rows;
    }
    function mac(raw) {
        requireFact(typeof raw === "string" && /^([a-f\d]{12}|[a-f\d]{4}(\.[a-f\d]{4}){2}|[a-f\d]{2}([:-][a-f\d]{2}){5})$/i.test(raw),
            "TELEMETRY_MAC");
        var compact = raw.replace(/[.:-]/g, "").toLowerCase();
        requireFact(compact !== "000000000000" && !(parseInt(compact.slice(0, 2), 16) & 1),
            "TELEMETRY_MAC");
        return compact;
    }

    // Match only complete, unambiguous Cisco blocks. A partial page cannot
    // establish that a phone is absent, nor that an earlier row is unique.
    function ephones(t) {
        var table = {}, seenMac = {}, seenNumber = {}, seenIp = {}, row = null;
        var rows = lines(reader._ephones(t.name), t, "show ephone");
        rows.forEach(function (line) {
            var h = /^ephone-(\d+)\s+Mac:([a-f\d.:-]+)\s+(?:TCP socket:\[-?\d+\]\s+activeLine:\d+\s+)?(UNREGISTERED|REGISTERED)(?:\s+in SCCP ver \d+(?: and Server in ver \d+)?)?$/i.exec(line);
            if (h) {
                var index = +h[1];
                requireFact(t.indices["@" + index] && !table[index], "TELEMETRY_EPHONE_INDEX");
                row = {mac: mac(h[2]), registered: h[3].toUpperCase() === "REGISTERED"};
                unique(seenMac, row.mac);
                table[index] = row;
                return;
            }
            requireFact(row, "TELEMETRY_HEADER");
            var addr = /^IP:(\S+)\s+\d+\s+(?:Telecaster\s+)?7960(?:\s|$)/i.exec(line);
            if (addr) {
                requireFact(!row.ip && validIp(addr[1]), "TELEMETRY_ADDRESS");
                row.ip = addr[1];
                if (row.ip !== "0.0.0.0") unique(seenIp, row.ip);
                return;
            }
            var button = /^button\s+1:\s+dn\s+(\d+)\s+number\s+(\d+)\s+CH1\s+(\S+)$/i.exec(line);
            if (button) {
                requireFact(!row.extension, "TELEMETRY_BUTTON");
                row.dn = +button[1];
                row.extension = button[2];
                row.state = button[3].toUpperCase();
                unique(seenNumber, row.extension);
                return;
            }
            requireFact(/^mediaActive:\d+\s+offhook:\d+\s+ringing:\d+/i.test(line),
                "TELEMETRY_UNPARSED");
        });
        return table;
    }
    function address(source, ip) {
        if (!source || typeof source.getIpAddress !== "function") return null;
        var observed = String(source.getIpAddress());
        if (!validIp(observed) || observed === "0.0.0.0") return null;
        return observed === ip;
    }
    function dhcp(source, getter) {
        if (!source || typeof source[getter] !== "function") return null;
        var flag = source[getter]();
        return typeof flag === "boolean" ? flag : null;
    }
    function endpoint(a, row) {
        var phone = ipc.network().getDevice(a.phone);
        requireFact(phone && phone.getModel() === "7960" && phone.getType() === 12 &&
            phone.getName() === a.phone && (!owns || owns(a.phone, phone) === true), "TELEMETRY_PHONE");
        // Apply the source rule here too, without the configuration reader.
        var total = phone.getPortCount(), deviceMac = null, cableMac = null, svi = null;
        requireFact(total % 1 === 0 && total >= 1 && total <= 32, "TELEMETRY_PHONE_PORTS");
        for (var i = 0; i < total; i++) {
            var p = phone.getPortAt(i);
            var owner = p && p.getOwnerDevice();
            requireFact(owner && owner.getName() === a.phone && (!owns || owns(a.phone, owner) === true),
                "TELEMETRY_PORT_OWNER");
            if (!deviceMac && typeof p.getMacAddress === "function") {
                var raw = p.getMacAddress(), text = String(raw).replace(/[.:-]/g, "");
                if (/^[a-f\d]{12}$/i.test(text) && !/^0+$/.test(text)) {
                    requireFact(p.getName() === "Vlan1", "TELEMETRY_MAC_SOURCE");
                    deviceMac = mac(raw);
                }
            }
            if (p.getName() === "Switch") {
                requireFact(!cableMac, "TELEMETRY_DUPLICATE");
                cableMac = mac(p.getMacAddress());
            }
            if (p.getName() === "Vlan20") {
                requireFact(!svi, "TELEMETRY_DUPLICATE");
                svi = p;
            }
        }
        requireFact(phone.getPortCount() === total && deviceMac && cableMac, "TELEMETRY_PHONE_PORTS");
        requireFact(deviceMac !== cableMac, "TELEMETRY_MAC_SOURCE");
        return {
            id: a.id, verified: false, binding: row.mac === deviceMac &&
                row.dn === a.index && row.extension === a.extension,
            sviPresent: !!svi, sviMatches: address(svi, row.ip), deviceMatches: address(phone, row.ip),
            sviDhcp: dhcp(svi, "isDhcpClientOn"), deviceDhcp: dhcp(phone, "isDhcpEnabled")
        };
    }
    // A router's own result only describes its CME table. This summary compares
    // the complete tables read so far by this instance, one instance per phase.
    // The values stay in memory. A phone is confirmed when CME registered it,
    // its own Vlan20 has the same address, and no other row shares its MAC or
    // address. An unreadable Vlan20 is not a match. None of this proves a call.
    var compared = [];
    function network() {
        var total = Object.keys(assigned).length, macs = {}, ips = {};
        var result = {scope: "CME_AND_VLAN20", verified: false, callsVerified: false,
            complete: total > 0 && compared.length === total, expected: total, compared: compared.length,
            sharedMacs: 0, sharedAddresses: 0, confirmed: 0};
        compared.forEach(function (row) {
            macs[row.mac] = (macs[row.mac] || 0) + 1;
            ips[row.ip] = (ips[row.ip] || 0) + 1;
        });
        compared.forEach(function (row) {
            var mac = macs[row.mac] > 1, ip = row.ip !== "0.0.0.0" && ips[row.ip] > 1;
            if (mac) result.sharedMacs++;
            if (ip) result.sharedAddresses++;
            if (row.matched && !mac && !ip) result.confirmed++;
        });
        result.verified = result.complete && result.confirmed === total;
        return result;
    }
    function registrations(t) {
        var result = {code: "UNOBSERVABLE", verified: false, expected: t.bindings.length,
            scope: "CME_REGISTRATION", callsVerified: false, sviMatched: 0,
            registered: 0, unregistered: 0, unobserved: 0, contradictions: 0, rows: []};
        if (!result.expected) { result.code = "NOT_PLANNED"; return result; }
        var entries = table(t, ephones);
        var complete = t.bindings.every(function (a) {
            var r = entries[a.index];
            return !!(r && r.extension && r.ip && r.state);
        });
        if (!complete) {
            result.unobserved = result.expected;
            result.code = "INCOMPLETE_TABLE";
            return result;
        }
        t.bindings.forEach(function (a) {
            var row = entries[a.index], evidence = endpoint(a, row);
            if (evidence.sviMatches === true && row.ip !== "0.0.0.0") result.sviMatched++;
            var ip = row.ip.split("."), local = t.gateway.split(".");
            var usable = ip.slice(0, 3).join(".") === local.slice(0, 3).join(".") &&
                +ip[3] > 0 && +ip[3] < 255 && row.ip !== t.gateway;
            if (!evidence.binding || (row.registered && (!usable || row.state === "DOWN" ||
                evidence.sviMatches === false || evidence.deviceMatches === false))) {
                evidence.code = "DRIFT";
                result.contradictions++;
            } else if (!row.registered) {
                evidence.code = "UNREGISTERED";
                result.unregistered++;
            } else if (row.state !== "IDLE") {
                evidence.code = "UNOBSERVABLE";
                result.unobserved++;
            } else {
                // CME registration alone. Device-side facts are distinct;
                // no phone call, lease provenance or packet path is inferred.
                evidence.code = "REGISTERED";
                evidence.verified = true;
                result.registered++;
            }
            result.rows.push(evidence);
            compared.push({mac: row.mac, ip: row.ip,
                matched: evidence.verified && evidence.sviMatches === true});
        });
        result.verified = result.registered === result.expected;
        result.code = result.verified ? "REGISTERED" : result.contradictions ? "DRIFT" :
            result.unobserved ? "UNOBSERVABLE" : "UNREGISTERED";
        return result;
    }
    function rip(t) {
        // IPC also returns bare table bodies. query() requires the actual
        // enable prompt in either case. An echoed transcript must end there.
        var text = reader._rip(t.name).trim(), command = "show ip route rip";
        var first = text.split(/[\r\n]/, 1)[0];
        if (first === command || first === t.name + "#" + command) {
            requireFact(text.slice(-t.name.length - 1) === t.name + "#", "RIP_TRUNCATED");
        }
        return cmClosedRip(t.name, lines(text, t, command), requireFact);
    }
    function connectivity(t) {
        var result = {code: "INTERFACE_STATE", verified: false, expected: t.interfaces.length,
            scope: "INTERFACE_STATE", forwardingVerified: false,
            up: 0, unobserved: 0, contradictions: 0, rows: []};
        var current = {};
        var rows = lines(reader._brief(t.name), t, "show ip interface brief");
        rows.forEach(function (line) {
            var parts = line.split(/\s+/), key = "@" + parts[0];
            if (!t.ports[key]) return;
            requireFact(!current[key], "TELEMETRY_DUPLICATE");
            current[key] = parts;
        });
        t.interfaces.forEach(function (expected) {
            var v = current["@" + expected.port], code;
            if (!v || v.length < 6 || v[2] !== "YES" ||
                !(validIp(v[1]) || v[1] === "unassigned")) {
                code = "UNOBSERVABLE";
                result.unobserved++;
            } else if (v[1] !== expected.address || v.slice(4).join(" ") !== "up up") {
                code = "DRIFT";
                result.contradictions++;
            } else {
                code = "UP_UP";
                result.up++;
            }
            result.rows.push({port: expected.port, code: code, verified: false});
        });
        if (result.contradictions) result.code = "DRIFT";
        else if (result.unobserved) result.code = "INCOMPLETE_TABLE";
        return result;
    }
    return {
        hosts: function () { return hosts.slice(); },
        registrations: function (name) {
            return guarded(name, function (t) {
                var result = registrations(t);
                result.network = network();
                return result;
            });
        },
        rip: function (name) { return guarded(name, function (t) { return table(t, rip); }); },
        connectivity: function (name) { return guarded(name, function (t) { return table(t, connectivity); }); }
    };
}
