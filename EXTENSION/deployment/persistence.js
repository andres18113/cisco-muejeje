// Private to the sealed controller. The caller binds one instance to the
// authorized role, keeps the lease, and records the attempt before write().
// Neither a successful EXEC reply nor startup lines imply working services.
function cmClosedPersistence(ipc, plan, config, role) {
    var entries = [], byName = {}, seenMac = {}, written = 0, read = 0;
    var failed = false, busy = false, fault, expectedCalls = 0;
    // Keep only bounded facts about the failed operation. Never retain the
    // reply, vector, target, terminal, plan fields or native exception here.
    var shape = null;
    function form(value) {
        return Array.isArray(value) ? "ARRAY" : typeof value === "string" ? "STRING" :
            value === null || value === undefined ? "MISSING" :
            typeof value === "object" ? "OBJECT" : "OTHER";
    }
    function check(ok, code) {
        if (!ok) {
            fault = new Error(code);
            throw fault;
        }
    }
    check(typeof CM_PLAN !== "undefined" && plan === CM_PLAN &&
        (role === "deploy" || role === "reopen") &&
        (plan.profile === "routing-core" || plan.profile === "full"), "PERSISTENCE_PROFILE");
    // Validate the grammar and ordering independently, including deferred voice.
    var reader = cmClosedConfiguration(ipc, plan, config.owns);
    var steps = reader.steps(), owned = config.steps();
    check(owned.length === steps.length, "PERSISTENCE_PLAN");
    plan.devices.forEach(function (d) {
        if (!/^(2811|3560-24PS|3650-24PS|2960-24TT)$/.test(d.model)) return;
        var item = {name:d.name, model:d.model, type:d.type, commands:[]};
        byName["@" + d.name] = item;
        entries.push(item);
    });
    steps.forEach(function (a, i) {
        check(owned[i] === a, "PERSISTENCE_PLAN");
        if (!a.commands.length) return;
        var entry = byName["@" + a.name];
        check(entry, "PERSISTENCE_PLAN");
        entry.commands.push(a);
        if (a.kind === "configure_hostname") {
            check(!entry.host, "PERSISTENCE_PLAN");
            entry.host = a.commands[0].slice(9);
        }
        expectedCalls += a.commands.length + 1;
    });
    entries = entries.filter(function (entry) {
        if (!entry.commands.length) return false;
        check(entry.host, "PERSISTENCE_PLAN");
        entry.pin = JSON.stringify(entry.commands);
        return true;
    });
    check(entries.length && typeof cmClosedRunning === "function", "PERSISTENCE_PLAN");
    // Reconstructing a helper must not reset an already used writer's cursor.
    check(!Object.prototype.hasOwnProperty.call(config, "_cmPersistence"), "PERSISTENCE_DUPLICATE");
    Object.defineProperty(config, "_cmPersistence", {value:role});

    function guard(index, writing, work) {
        check(!failed && !busy, "PERSISTENCE_BLOCKED");
        busy = true;
        shape = {operation:writing ? "WRITE" : "STARTUP", stage:"PREFLIGHT"};
        try {
            check(!writing || role === "deploy", "PERSISTENCE_READ_ONLY");
            check(index === (writing ? written : read) && index < entries.length &&
                (writing || role === "reopen" || written === entries.length), "PERSISTENCE_ORDER");
            var status = config.status(), entry = entries[index];
            check(status.blocked === false && status.step === 0 &&
                typeof status.accepted === "number" && status.accepted % 1 === 0 &&
                status.accepted === status.submitted &&
                (role === "deploy" ? status.index === steps.length && status.accepted >= expectedCalls :
                    status.index === 0 && status.submitted === 0), "PERSISTENCE_PHASE");
            check(plan === CM_PLAN && JSON.stringify(entry.commands) === entry.pin, "PERSISTENCE_CHANGED");
            // Consume before any native call. Never repeat a possible effect.
            if (writing) written++;
            else read++;
            var record = {name:entry.name, result:work(entry)};
            shape = null;
            return record;
        } catch (e) {
            failed = true;
            if (e && e === fault) throw e;
            throw new Error("PERSISTENCE_UNCERTAIN");
        } finally { busy = false; }
    }
    function matches(name, d) {
        if (!d || d.getName() !== name) return false;
        if (role === "deploy") {
            check(typeof config.owns === "function" && config.owns(name, d) === true,
                "PERSISTENCE_OWNER_CHANGED");
        }
        return true;
    }
    function device(entry) {
        var d = ipc.network().getDevice(entry.name);
        check(matches(entry.name, d) && d.getModel() === entry.model &&
            d.getType() === entry.type && d.getHostName() === entry.host &&
            d.getPower() === true && d.isBooting() === false &&
            typeof d.getStartupFile === "function", "PERSISTENCE_DEVICE");
        return d;
    }
    function enabled(entry) {
        var d = device(entry), line = d.getIpcTerminalLine(), consoleLine = d.getConsoleLine();
        var prompt = entry.host + "#";
        check(d.getEnablePassword() === "" && d.getEnableSecret() === "" &&
            matches(entry.name, line.getOwnerDevice()) &&
            matches(entry.name, consoleLine.getOwnerDevice()) &&
            line.getCommandInput() === "" && consoleLine.getCommandInput() === "" &&
            line.getMode() === "enable" && line.getPrompt() === prompt, "PERSISTENCE_BUSY");
        if (typeof line.getOutput === "function") {
            var text = line.getOutput();
            check(typeof text === "string" && text.length <= 262144 &&
                text.trim().split(/[\r\n]/).pop().trim() === prompt, "PERSISTENCE_HISTORY");
        }
        return d;
    }
    function save(entry) {
        var d = enabled(entry);
        check(typeof d.enterCommand === "function", "PERSISTENCE_UNSUPPORTED");
        shape.stage = "CALL";
        var pair = d.enterCommand("write memory", "enable");
        shape.stage = "RESPONSE";
        shape.form = form(pair);
        var array = Array.isArray(pair), text = array ? pair[1] : pair && pair.second;
        var status = array ? (pair.length === 2 ? pair[0] : null) : pair && pair.first;
        shape.status = (array || shape.form === "OBJECT") && typeof status === "number" &&
            status % 1 === 0 && status >= 0 && status <= 4 ? status : null;
        shape.chars = typeof text === "string" ? text.length : null;
        if (typeof text === "string" && text.length <= 4096) {
            shape.lines = text.split(/\r?\n/).length;
            shape.cr = text.indexOf("\r") >= 0;
            shape.lf = text.indexOf("\n") >= 0;
            shape.ok = text.indexOf("[OK]") >= 0;
            shape.building = text.indexOf("Building configuration...") >= 0;
            shape.percent = text.indexOf("%") >= 0;
            shape.interactive = /--\s*more\s*--|\[confirm\]|\[yes\/no\]|password\s*:/i.test(text);
            shape.controls = /[^\x20-\x7e\r\n]|\r(?!\n)/.test(text);
        }
        check((array ? status === 0 && Object.keys(pair).length === 2 :
            pair && status === 0 && Object.keys(pair).sort().join(",") === "first,second") &&
            typeof text === "string" && text.length <= 4096 &&
            !/[^\x20-\x7e\r\n]|\r(?!\n)/.test(text), "WRITE_UNCERTAIN");
        var rows = text.trim().split(/\r?\n/), prompt = entry.host + "#";
        shape.echo = rows[0] === "write memory" || rows[0] === prompt + "write memory";
        if (shape.echo) rows.shift();
        shape.prompt = rows[rows.length - 1] === prompt;
        if (shape.prompt) rows.pop();
        var frame = rows.join("\n");
        if (entry.model === "3650-24PS" && frame !== "Building configuration...\n[OK]") {
            // Some images acknowledge compression as well as the write.
            // Never treat the compression acknowledgement alone as success.
            var parts = /^Building configuration\.\.\.\n+Compressed configuration from ([1-9]\d{0,6}) bytes to ([1-9]\d{0,6}) bytes(?:\[OK\])?\n+\[OK\]$/.exec(frame);
            shape.compression = frame.indexOf("Compressed configuration from ") >= 0;
            shape.okCount = (frame.match(/\[OK\]/g) || []).length;
            shape.widths = rows.slice(0, 8).map(function (row) { return row.length; });
            check(parts && Number(parts[1]) > Number(parts[2]), "WRITE_UNCERTAIN");
        } else {
            check(frame === "Building configuration...\n[OK]", "WRITE_UNCERTAIN");
        }
        shape.stage = "POSTCHECK";
        enabled(entry);
        return {code:"WRITE_ACCEPTED", verified:false};
    }

    // One fixed IPC EXEC read after all other terminal diagnostics.
    // Never stringify a native vector or fall back to running-config.
    function startup(entry) {
        var command = "show startup-config", host = entry.host, prompt = host + "#";
        shape.stage = "EXEC";
        var text = reader._startup(entry.name);
        shape.chars = text.length;
        shape.echo = shape.prompt = shape.hostname = shape.end = false;
        shape.lines = 0;
        var rows = [], separator = /\r\n?|\n/g, start = 0, found;
        function append(line) {
            check(++shape.lines <= 8192 && line.length <= 4096, "IOS_FRAME");
            if (line.trim()) rows.push(line);
        }
        while ((found = separator.exec(text))) {
            append(text.slice(start, found.index));
            start = separator.lastIndex;
        }
        if (start < text.length) append(text.slice(start));
        check(rows.length, "IOS_TRUNCATED");
        var first = rows[0].trim();
        if (first === command || first === prompt + command) {
            shape.echo = true;
            rows.shift();
        }
        if (rows.length && rows[rows.length - 1].trim() === prompt) {
            shape.prompt = true;
            rows.pop();
        }
        check(rows.length && (!shape.echo || shape.prompt), "IOS_TRUNCATED");
        // IPC can return the body without command echo or prompt. Only
        // accept a startup size header or the beginning of IOS configuration.
        var size = /^Using ([1-9]\d{0,8})(?: bytes|(?: bytes)? out of ([1-9]\d{0,8}) bytes(?:, uncompressed size = [1-9]\d{0,8} bytes)?)$/.exec(rows[0].trim());
        shape.header = size ? "SIZE" : /^Using\b/i.test(rows[0].trim()) ? "OTHER_SIZE" :
            rows[0].trim() === "!" ? "DELIMITER" :
            /^version\s+\S+/i.test(rows[0].trim()) ? "VERSION" :
            /^hostname\s+/i.test(rows[0].trim()) ? "HOSTNAME" : "OTHER";
        shape.headerWidth = rows[0].trim().length;
        if (size) {
            check(!size[2] || Number(size[1]) <= Number(size[2]), "IOS_FRAME");
            rows.shift();
        }
        check(rows.length && /^(?:!$|version\s+\S+|hostname\s+)/i.test(rows[0].trim()), "IOS_FRAME");
        rows.forEach(function (line) {
            check(!shape.end, "IOS_TRAILING_OUTPUT");
            check(!/[#%]/.test(line) && !/^(?:show\b|Using\b|Building configuration|Current configuration)/i.test(line.trim()),
                "IOS_FRAME");
            if (/^hostname(?:[ \t]|$)/i.test(line)) {
                var id = /^hostname[ \t]+(\S+)[ \t]*$/i.exec(line);
                check(!shape.hostname && id && id[1] === host, "IOS_HOST_CHANGED");
                shape.hostname = true;
            }
            if (/^end[ \t]*$/.test(line)) shape.end = true;
        });
        check(shape.hostname && shape.end, "IOS_TRUNCATED");
        return rows.join("\n");
    }
    function mac(a) {
        var phone = ipc.network().getDevice(a.phone);
        check(matches(a.phone, phone) && phone.getModel() === "7960" &&
            phone.getType() === 12 && a.phone_port === "Switch" &&
            a.mac_port === "Vlan1", "STARTUP_PHONE");
        function strict(value) {
            check(typeof value === "string" &&
                /^([a-f\d]{12}|[a-f\d]{4}(\.[a-f\d]{4}){2}|[a-f\d]{2}([:-][a-f\d]{2}){5})$/i.test(value),
                "STARTUP_MAC");
            var text = value.toLowerCase().replace(/[.:-]/g, "");
            check(text !== "000000000000" && !(parseInt(text.slice(0, 2), 16) & 1), "STARTUP_MAC");
            return text;
        }
        // Repeat the source rule. Do not trust the configuration reader.
        var raw = null;
        for (var i = 0, total = 1; i < total && raw === null; i++) {
            var p = phone.getPortAt(i);
            check(p && matches(a.phone, p.getOwnerDevice()), "STARTUP_PHONE");
            var value = typeof p.getMacAddress === "function" ? p.getMacAddress() : "";
            var text = String(value).replace(/[.:-]/g, "");
            if (/^[a-f\d]{12}$/i.test(text) && !/^0+$/.test(text)) {
                check(p.getName() === a.mac_port, "STARTUP_MAC_SOURCE");
                raw = strict(value);
            } else if (!i) {
                total = phone.getPortCount();
                check(total % 1 === 0 && total > 0 && total <= 32, "STARTUP_MAC_SOURCE");
            }
        }
        var port = phone.getPort(a.phone_port);
        check(port && port.getName() === a.phone_port &&
            matches(a.phone, port.getOwnerDevice()), "STARTUP_PHONE");
        check(raw && strict(port.getMacAddress()) !== raw, "STARTUP_MAC_SOURCE");
        check(!seenMac[raw], "STARTUP_MAC");
        seenMac[raw] = true;
        return raw.slice(0, 4) + "." + raw.slice(4, 8) + "." + raw.slice(8);
    }
    function inspect(entry) {
        var targets = entry.commands.map(function (a) {
            return {id:a.id, kind:a.kind, commands:a.commands.map(function (command) {
                return command === "mac-address {{PHONE_MAC}}" ? "mac-address " + mac(a) : command;
            })};
        });
        device(entry);
        var result;
        try {
            var text = startup(entry);
            shape.stage = "COMPARE";
            result = cmClosedRunning(text, entry.host, targets, check);
        } catch (e) {
            // Only fixed reply/format failures are inconclusive. Identity,
            // device and ownership failures remain fatal even after a pager.
            if (!e || !/^(IOS_INCOMPLETE|IOS_REJECTED|IOS_HISTORY|IOS_NOT_IDLE|IOS_STATE|IOS_FRAME|IOS_TRUNCATED|IOS_TRAILING_OUTPUT)$/.test(e.message)) {
                throw e;
            }
            device(entry);
            failed = true;
            return {code:"UNOBSERVABLE", verified:false, reason:e.message, shape:shape};
        }
        shape.stage = "POSTCHECK";
        device(entry);
        result.code = "STARTUP_LINES";
        return result;
    }
    return {
        evidence: function () {
            if (!failed || !shape) return null;
            var copy = {};
            Object.keys(shape).forEach(function (key) { copy[key] = shape[key]; });
            return copy;
        },
        names: function () { return entries.map(function (entry) { return entry.name; }); },
        write: function (i) { return guard(arguments.length === 1 ? i : null, true, save); },
        read: function (i) { return guard(arguments.length === 1 ? i : null, false, inspect); }
    };
}
