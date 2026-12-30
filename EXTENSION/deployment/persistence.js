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
    var steps = cmClosedConfiguration(ipc, plan).steps(), owned = config.steps();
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

    // Only primitive strings and dense own data properties are input.
    // Commas belong to IOS (notably trunk VLANs), never to the framing.
    // A null result denotes an unreadable representation, not a match.
    function startup(d, host) {
        shape.stage = "CALL";
        var vector = d.getStartupFile(), lines = [], size = 0;
        shape.stage = "VECTOR";
        shape.form = form(vector);
        function own(key) {
            var field = Object.getOwnPropertyDescriptor(vector, key);
            return field && field.value;
        }
        var scalar = typeof vector === "string";
        var count = scalar || Array.isArray(vector) ? vector.length :
            shape.form === "OBJECT" ? own("length") : null;
        shape.length = typeof count === "number" && count % 1 === 0 &&
            count >= 0 && count <= 4294967295 ? count : null;
        shape.strings = shape.chars = shape.longest = shape.lines = 0;
        shape.lf = shape.cr = shape.embedded = shape.indented = false;
        shape.hostname = shape.end = shape.trailing = shape.percent = shape.hash = false;
        if (shape.length === null || !count || (!scalar && count > 8192)) return null;
        if (shape.form === "OBJECT") shape.form = "INDEXED";
        function append(line) {
            size += line.length + 1;
            if (++shape.lines > 8192 || line.length > 4096 || size > 262144) return false;
            if (/^[ \t]+\S/.test(line)) shape.indented = true;
            if (/^hostname(?:[ \t]|$)/i.test(line)) {
                var identity = /^hostname[ \t]+(\S+)[ \t]*$/i.exec(line);
                check(!shape.hostname && identity && identity[1] === host, "IOS_HOST_CHANGED");
                shape.hostname = true;
            }
            if (shape.end && line.trim()) shape.trailing = true;
            if (line.trim() === "end") shape.end = true;
            if (line.indexOf("%") >= 0) shape.percent = true;
            if (line.indexOf("#") >= 0) shape.hash = true;
            if (shape.hash || shape.percent || /^show running-config$/i.test(line.trim())) return false;
            lines.push(line);
            return true;
        }
        for (var i = 0; i < (scalar ? 1 : count); ++i) {
            var chunk = scalar ? vector : own(i);
            if (typeof chunk !== "string") return null;
            shape.strings++;
            shape.chars = Math.min(262145, shape.chars + chunk.length);
            shape.longest = Math.min(262145, Math.max(shape.longest, chunk.length));
            if (shape.chars > 262144) return null;
            if (chunk.indexOf("\r") >= 0) shape.cr = true;
            if (chunk.indexOf("\n") >= 0) shape.lf = true;
            if (scalar && !shape.cr && !shape.lf) return null;
            // Stream line breaks so a long string of newlines cannot allocate
            // an unbounded list. A vector boundary is itself a line boundary.
            var separator = /\r\n?|\n/g, start = 0, found;
            while ((found = separator.exec(chunk))) {
                if (separator.lastIndex < chunk.length) shape.embedded = true;
                if (!append(chunk.slice(start, found.index))) return null;
                start = separator.lastIndex;
            }
            if ((!start || start < chunk.length) && !append(chunk.slice(start))) return null;
        }
        return lines.join("\n");
    }
    function mac(a) {
        var phone = ipc.network().getDevice(a.phone);
        check(matches(a.phone, phone) && phone.getModel() === "7960" &&
            phone.getType() === 12 && a.phone_port === "Switch", "STARTUP_PHONE");
        var port = phone.getPort(a.phone_port);
        check(port && port.getName() === a.phone_port &&
            matches(a.phone, port.getOwnerDevice()), "STARTUP_PHONE");
        var value = port.getMacAddress();
        check(typeof value === "string" &&
            /^([a-f\d]{12}|[a-f\d]{4}(\.[a-f\d]{4}){2}|[a-f\d]{2}([:-][a-f\d]{2}){5})$/i.test(value),
            "STARTUP_MAC");
        var raw = value.toLowerCase().replace(/[.:-]/g, "");
        check(raw !== "000000000000" && !(parseInt(raw.slice(0, 2), 16) & 1) &&
            !seenMac[raw], "STARTUP_MAC");
        seenMac[raw] = true;
        return raw.slice(0, 4) + "." + raw.slice(4, 8) + "." + raw.slice(8);
    }
    function inspect(entry) {
        var targets = entry.commands.map(function (a) {
            return {id:a.id, kind:a.kind, commands:a.commands.map(function (command) {
                return command === "mac-address {{PHONE_MAC}}" ? "mac-address " + mac(a) : command;
            })};
        });
        var text = startup(device(entry), entry.host);
        shape.stage = "POSTCHECK";
        device(entry);
        if (text === null) {
            // The single read is spent. Only the next independent device may
            // be inspected. Any identity or native error still blocks the run.
            shape.stage = "VECTOR";
            return {code:"UNOBSERVABLE", verified:false, reason:"STARTUP_VECTOR", shape:shape};
        }
        shape.stage = "COMPARE";
        check(shape.hostname, "IOS_HOST_CHANGED");
        check(shape.end, "IOS_TRUNCATED");
        var result = cmClosedRunning(text, entry.host, targets, check);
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
