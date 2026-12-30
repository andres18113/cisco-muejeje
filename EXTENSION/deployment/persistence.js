// Private to the sealed controller. The caller binds one instance to the
// authorized role, keeps the lease, and records the attempt before write().
// Neither a successful EXEC reply nor startup lines imply working services.
function cmClosedPersistence(ipc, plan, config, role) {
    var entries = [], byName = {}, seenMac = {}, written = 0, read = 0;
    var failed = false, busy = false, fault, expectedCalls = 0;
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
            return {name:entry.name, result:work(entry)};
        } catch (e) {
            failed = true;
            if (e && e === fault) throw e;
            throw new Error("PERSISTENCE_UNCERTAIN");
        } finally { busy = false; }
    }
    function device(entry) {
        var d = ipc.network().getDevice(entry.name);
        check(d && d.getName() === entry.name && d.getModel() === entry.model &&
            d.getType() === entry.type && d.getHostName() === entry.host &&
            d.getPower() === true && d.isBooting() === false &&
            typeof d.getStartupFile === "function", "PERSISTENCE_DEVICE");
        return d;
    }
    function enabled(entry) {
        var d = device(entry), line = d.getIpcTerminalLine(), consoleLine = d.getConsoleLine();
        var prompt = entry.host + "#";
        check(d.getEnablePassword() === "" && d.getEnableSecret() === "" &&
            line.getOwnerDevice().getName() === entry.name &&
            consoleLine.getOwnerDevice().getName() === entry.name &&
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
        var pair = d.enterCommand("write memory", "enable");
        var array = Array.isArray(pair), text = array ? pair[1] : pair && pair.second;
        check((array ? pair.length === 2 && pair[0] === 0 && Object.keys(pair).length === 2 :
            pair && pair.first === 0 && Object.keys(pair).sort().join(",") === "first,second") &&
            typeof text === "string" && text.length <= 4096 &&
            !/[^\x20-\x7e\r\n]|\r(?!\n)/.test(text), "WRITE_UNCERTAIN");
        var rows = text.trim().split(/\r?\n/), prompt = entry.host + "#";
        if (rows[0] === "write memory" || rows[0] === prompt + "write memory") rows.shift();
        if (rows[rows.length - 1] === prompt) rows.pop();
        check(rows.join("\n") === "Building configuration...\n[OK]", "WRITE_UNCERTAIN");
        enabled(entry);
        return {code:"WRITE_ACCEPTED", verified:false};
    }

    // Never stringify or split a vector on commas. VLAN lists use commas too.
    function startup(d) {
        var vector = d.getStartupFile(), lines = [], size = 0;
        check(Array.isArray(vector) && vector.length > 0 && vector.length <= 8192, "STARTUP_VECTOR");
        for (var i = 0; i < vector.length; ++i) {
            var line = vector[i];
            check(typeof line === "string" && line.length <= 4096, "STARTUP_VECTOR");
            line = line.replace(/\r?\n$/, "");
            size += line.length + 1;
            check(size <= 262144 && !/[\r\n#%]|^show running-config$/i.test(line), "STARTUP_VECTOR");
            lines.push(line);
        }
        return lines.join("\n");
    }
    function mac(a) {
        var phone = ipc.network().getDevice(a.phone);
        check(phone && phone.getName() === a.phone && phone.getModel() === "7960" &&
            phone.getType() === 12 && a.phone_port === "Switch", "STARTUP_PHONE");
        var port = phone.getPort(a.phone_port);
        check(port && port.getName() === a.phone_port &&
            port.getOwnerDevice().getName() === a.phone, "STARTUP_PHONE");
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
        var text = startup(device(entry));
        device(entry);
        var result = cmClosedRunning(text, entry.host, targets, check);
        result.code = "STARTUP_LINES";
        return result;
    }
    return {
        names: function () { return entries.map(function (entry) { return entry.name; }); },
        write: function (i) { return guard(arguments.length === 1 ? i : null, true, save); },
        read: function (i) { return guard(arguments.length === 1 ? i : null, false, inspect); }
    };
}
