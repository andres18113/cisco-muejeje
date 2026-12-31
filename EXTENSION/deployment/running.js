// Pure comparison of a single bounded EXEC result with admitted CP-SCALE
// targets. Only sealed IDs, counters and fixed field labels leave this scope.
// MATCH refers to the requested configuration fields, never forwarding,
// registration, generated files, startup-config or hidden IOS defaults.
function cmClosedRunning(text, host, targets, check) {
    var sections = {}, lines = {}, scope = "", ended = false, prompted = false;
    var started = false, priorityRows = 0;
    var sectionPattern = /^(interface \S+|vlan \d+|ip dhcp pool \S+|router rip|dial-peer voice \d+ voip|telephony-service|ephone(-dn)? \d+)$/i;
    var fields = [
        "hostname", "name", "switchport mode", "switchport access vlan",
        "switchport voice vlan", "switchport trunk encapsulation",
        "switchport trunk allowed vlan", "ip address", "shutdown", "encapsulation",
        "ip dhcp excluded-address", "network", "default-router", "option 150",
        "spanning-tree mode", "spanning-tree vlan", "spanning-tree portfast",
        "spanning-tree bpduguard", "version", "auto-summary", "passive-interface",
        "max-ephones", "max-dn", "auto-reg-ephone", "ip source-address",
        "destination-pattern", "session target",
        "number", "mac-address", "type", "button", "create cnf-files"
    ];
    function section(s) {
        if (!sectionPattern.test(s)) return "";
        return /^ip dhcp pool /i.test(s) ? "ip dhcp pool " + s.slice(13) : s.toLowerCase();
    }
    function block() {
        return {count: 1, indent: 0, fields: {}};
    }
    // IOS prints VLAN lists with ranges. Refuse overlaps, malformed ranges
    // and implicit changes such as "add" or "except".
    function vlans(value) {
        var result = [], seen = {};
        if (!value || value.length > 4096) return null;
        var valid = value.split(",").every(function (part) {
            var pair = /^([1-9]\d{0,3})(?:-([1-9]\d{0,3}))?$/.exec(part);
            if (!pair) return false;
            var low = Number(pair[1]), high = Number(pair[2] || pair[1]);
            if (low > high || high > 4094) return false;
            for (var i = low; i <= high; i++) {
                if (seen[i]) return false;
                seen[i] = true;
                result.push(i);
            }
            return true;
        });
        return valid ? result.sort(function (a, b) { return a - b; }) : null;
    }
    function put(table, key, label, value) {
        if (!table[key]) table[key] = {label: label, values: []};
        table[key].values.push(value);
    }
    function record(table, line) {
        var lower = line.toLowerCase(), positive = lower.replace(/^no /, "");
        var key = "";
        for (var i = 0; i < fields.length; i++) {
            if (positive === fields[i] || positive.indexOf(fields[i] + " ") === 0) {
                key = fields[i];
                break;
            }
        }
        if (!key) return false;
        var label = key.replace(/[ -]/g, "_"), value = lower;
        if (key === "name" || key === "hostname") {
            value = lower.slice(0, key.length) + line.slice(key.length);
        } else if (key === "switchport trunk allowed vlan") {
            var allowed = vlans(lower.slice(key.length + 1));
            value = allowed ? allowed.join(",") : null;
        } else if (key === "spanning-tree vlan") {
            var parts = /^spanning-tree vlan (\S+) priority (\d+)$/.exec(lower);
            var group = parts && vlans(parts[1]);
            if (!group) table.invalidPriority = true;
            else {
                priorityRows += group.length;
                check(priorityRows <= 8192, "IOS_FRAME");
                group.forEach(function (v) { put(table, key + v, label, parts[2]); });
            }
            return true;
        } else if (key === "ip dhcp excluded-address") {
            // The three pools on each router have different exclusion starts.
            key += " " + positive.split(" ")[3];
        } else if (key === "mac-address" &&
            /^mac-address ([0-9a-f]{4}\.){2}[0-9a-f]{4}$|^mac-address ([0-9a-f]{2}:){5}[0-9a-f]{2}$/.test(lower)) {
            value = "mac " + lower.slice(12).replace(/[.:]/g, "");
        }
        put(table, key, label, value);
        return true;
    }
    check(typeof text === "string" && text.length <= 262144 &&
        !/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]|\r(?!\n)|--\s*more\s*--/i.test(text), "IOS_FRAME");
    sections["@"] = block();
    text.split(/\r?\n/).forEach(function (raw) {
        var line = raw.trim().replace(/[ \t]+/g, " ");
        if (!line) return;
        if (ended) {
            check(!prompted && line === host + "#", "IOS_TRAILING_OUTPUT");
            prompted = true;
            return;
        }
        if (/^%[A-Z][A-Z0-9_]*-\d+-[A-Z0-9_]+\s*:/.test(raw)) return;
        var echo = !started && (line === "show running-config" || line === host + "#show running-config");
        started = true;
        if (echo) return;
        // Do not interpret opaque multiline content or another command's
        // output as IOS configuration.
        check(!/^(banner|macro|do|alias)\b/i.test(line) && !/[#%]/.test(line), "IOS_FRAME");
        var indent = raw.length - raw.replace(/^[ \t]+/, "").length;
        if (!indent) {
            if (line === "end") { ended = true; return; }
            scope = "";
            if (line === "!") return;
            var name = section(line);
            if (name) {
                scope = name;
                if (sections["@" + name]) sections["@" + name].count++;
                else sections["@" + name] = block();
                return;
            }
        } else if (!scope) return;
        var current = sections["@" + scope];
        if (indent && !current.indent) current.indent = indent;
        if (indent && current.indent !== indent) current.count = 2;
        if (/^no switchport$/i.test(line)) current.disabledSwitchport = true;
        if (record(current.fields, line)) lines[scope + "|" + line.toLowerCase()] = true;
    });
    check(ended, "IOS_TRUNCATED");
    var identity = sections["@"].fields.hostname;
    check(!identity || (identity.values.length === 1 && identity.values[0] === "hostname " + host),
        "IOS_HOST_CHANGED");

    function compare(a) {
        var matched = 0, total = 0, expected = {}, parent = "";
        var missing = [], different = [], ambiguous = [];
        function note(list, label) {
            if (list.indexOf(label) < 0) list.push(label);
        }
        a.commands.forEach(function (command) {
            if (command === "exit") { parent = ""; return; }
            total++;
            var title = section(command);
            if (title) {
                parent = title;
                if (sections["@" + parent]) matched++;
                return;
            }
            if (lines[parent + "|" + command.toLowerCase()]) matched++;
            var key = "@" + parent;
            if (!expected[key]) expected[key] = {};
            check(record(expected[key], command), "IOS_TARGET");
        });
        Object.keys(expected).forEach(function (name) {
            var seen = sections[name];
            Object.keys(expected[name]).forEach(function (key) {
                var spec = expected[name][key], label = spec.label;
                var found = seen && seen.fields[key];
                if (key === "create cnf-files") {
                    note(missing, label);
                } else if (seen && (seen.count > 1 ||
                    (seen.disabledSwitchport && key.indexOf("switchport ") === 0) ||
                    (label === "spanning_tree_vlan" && seen.fields.invalidPriority))) {
                    note(ambiguous, label);
                } else if (!found) {
                    note(missing, label);
                } else {
                    var values = found.values.slice().sort();
                    var multi = name === "@router rip" && (key === "network" || key === "passive-interface");
                    if (values.indexOf(null) >= 0 || (!multi && values.length !== 1) ||
                        values.some(function (v, i) { return i && v === values[i - 1]; })) {
                        note(ambiguous, label);
                    } else if (JSON.stringify(values) !== JSON.stringify(spec.values.slice().sort())) {
                        note(different, label);
                    }
                }
            });
        });
        var state = a.kind === "generate_phone_configuration_files" ? "UNOBSERVABLE" :
            ambiguous.length ? "AMBIGUOUS" : different.length ? "DRIFT" :
            !missing.length ? "MATCH" : matched ? "PARTIAL" : "UNOBSERVABLE";
        return {id: a.id, matched: matched, total: total, verified: false,
            code: matched === total ? "LINES_PRESENT" : matched ? "PARTIAL" : "NOT_OBSERVED",
            state: state, missing: missing, different: different, ambiguous: ambiguous};
    }
    return {code: "RUNNING_LINES", actions: targets.map(compare), verified: false};
}
