// One step per timer turn. Re-enter only read waits or the next command.
// Index the phone uplinks by plan position. Their only cable is created once,
// after the switch port has its complete access and voice configuration.
function cmClosedUplinks(plan) {
    var phones = {}, late = {}, used = {}, total = 0;
    plan.devices.forEach(function (d) { if (d.model === "7960") phones["#" + d.name] = true; });
    plan.links.forEach(function (e, i) {
        var name = phones["#" + e.a] && e.pa === "Switch" ? e.a :
            phones["#" + e.b] && e.pb === "Switch" ? e.b : "";
        if (!name) return;
        cmRequire(!used["#" + name], "PHONE_CABLE_PLAN");
        used["#" + name] = true;
        late[i] = name;
        total++;
    });
    cmRequire(total === (plan.profile === "full" ? 69 : 0), "PHONE_CABLE_PLAN");
    return late;
}

// With late uplinks supplied, any of them already present is an extra link.
function cmClosedGraph(graph, late) {
    var devices = {}, wires = {}, i, item, count = 0;
    function key(a, pa, b, pb) {
        return JSON.stringify([JSON.stringify([a, pa]), JSON.stringify([b, pb])].sort());
    }
    for (i = 0; i < CM_PLAN.devices.length; ++i) {
        item = CM_PLAN.devices[i];
        devices["#" + item.name] = item.model;
    }
    for (i = 0; i < graph.devices.length; ++i) {
        item = graph.devices[i];
        if (item.type === 45 && item.model === "Power Distribution Device" && !item.ports.length) continue;
        cmRequire(devices["#" + item.name] === item.model, "UNEXPECTED_MODEL");
        delete devices["#" + item.name];
        count += item.ports.length;
    }
    cmRequire(!Object.keys(devices).length, "MISSING_DEVICES");
    for (i = 0; i < CM_PLAN.links.length; ++i) {
        item = CM_PLAN.links[i];
        if (late && late[i]) continue;
        wires[key(item.a, item.pa, item.b, item.pb)] = item.type;
    }
    for (i = 0; i < graph.links.length; ++i) {
        item = graph.links[i];
        if (item.device_b === null && item.port_b === null) continue;
        var k = key(item.device_a, item.port_a, item.device_b, item.port_b);
        cmRequire(typeof wires[k] === "number", "EXTRA_LINK");
        cmRequire(wires[k] === item.type, "CABLE_TYPE_MISMATCH");
        delete wires[k];
    }
    cmRequire(!Object.keys(wires).length, "MISSING_LINKS");
    return count;
}

function cmClosedAdvance(a, r) {
    var plan = CM_PLAN, now = Date.now(), i = r.position, p = r.physical;
    var f = a.files, result, step, graph;
    var radio = plan.profile === "radio-sample" || plan.profile === "radio-cross" ||
        plan.profile === "radio-discovery" || plan.profile === "radio-profile-only" || plan.profile === "radio-stock" ||
        plan.profile === "radio-align" || plan.profile === "radio-six" || plan.profile === "radio-zone";
    function transition(name) {
        r.step = name;
        r.position = 0;
        r.since = Date.now();
        return 20;
    }
    function wait(limit) {
        cmRequire(Date.now() - r.since < limit, "WAIT_EXPIRED");
        return 400;
    }
    function before() {
        cmClosedRecord(a, "attempt-" + (++r.seq), {step:r.step, index:i, time:Date.now()});
        cmClosedLease(a, r);
        cmRequire(r.context === cmClosedContext(""), "LOST_WORKSPACE");
    }
    function completed(name, outcome) {
        var panel = a.panel;
        panel.count++;
        panel.events.unshift({seq:panel.count, name:name, outcome:outcome || "COMPLETED",
            ms:Math.max(0, Date.now() - now)});
        if (panel.events.length > 12) panel.events.pop();
        r.position++;
        r.since = Date.now();
        return 35;
    }
    if (r.step === "file") {
        var current = a.app.getActiveFile().getSavedFilename();
        if (current === "" || f.fileExists(r.target) === false) return wait(90000);
        var bound = cmClosedContext(r.target);
        cmRequire(r.role === "reopen" || bound === r.context, "SAVED_CONTEXT_CHANGED");
        var bytes = f.getFileSize(r.target);
        if (!cmInteger(bytes) || !bytes || bytes !== r.bytes || bound !== r.bound) {
            r.stableSince = Date.now();
            r.bytes = bytes;
            r.bound = bound;
            return wait(90000);
        }
        if (Date.now() - r.stableSince < 3500) return wait(90000);
        r.context = bound;
        r.filename = r.target;
        cmClosedRecord(a, "document", {role:r.role, size:bytes, returned:r.returned});
        completed(r.role === "deploy" ? "project.save" : "project.open");
        return transition("inspect");
    }
    cmRequire(r.context === cmClosedContext(r.filename), "LOST_WORKSPACE");
    if (r.step === "entry") {
        if (r.role === "reopen") {
            before();
            cmRequire(f.fileExists(r.target) === true && f.getFileSize(r.target) > 0 &&
                f.directoryExists(r.target) === false, "NO_COPY");
            var opened = a.app.fileOpen(r.target);
            r.returned = cmInteger(opened) ? opened : null;
            return transition("file");
        }
        cmRequire(r.role === "deploy" && f.fileExists(r.target) === false &&
            f.directoryExists(r.target) === false, "SAVE_CONFLICT");
        return transition("devices");
    }
    if (r.step === "inspect") {
        if (i < plan.modules.length) {
            var observed = plan.modules[i];
            if (!p.observed(observed)) return wait(150000);
            var supply = observed.model === "AC-POWER-SUPPLY";
            cmClosedRecord(a, "inspected-" + i, {name:observed.name,
                slot:observed.slot, supply:supply ? p.supplyIdentity(observed) : null});
            return completed("module.inspect");
        }
        if (r.role === "reopen" && plan.profile === "full" && !r.reopenSettled) {
            cmRequire(r.filename === r.target && r.filename !== "", "DOCUMENT_MISMATCH");
            if (!r.reopenSettle) r.reopenSettle = cmClosedReopenSettle(ipc, plan, r.role);
            var sample = r.reopenSettle.poll(now);
            cmClosedLease(a, r);
            cmRequire(r.context === cmClosedContext(r.filename), "LOST_WORKSPACE");
            if (!sample) return 400;
            cmClosedRecord(a, "settle", sample);
            r.reopenSettled = true;
            r.reopenSettle = null;
            return 20;
        }
        graph = p.snapshot();
        cmClosedLease(a, r);
        cmRequire(r.context === cmClosedContext(r.filename), "LOST_WORKSPACE");
        cmClosedRecord(a, "topology", graph);
        a.panel.ports = cmClosedGraph(graph);
        a.panel.devices = graph.devices.length;
        a.panel.links = graph.links.length;
        completed("topology.observe");
        return transition(plan.actions.length && !radio ? "observe" : "finish");
    }
    if (r.step === "observe") return cmClosedObserve(a, r, transition, completed);
    if (r.step === "diagnose") {
        if (i === r.inspection.count) {
            if (r.role === "deploy" && plan.profile === "full" &&
                    typeof cmClosedTraffic === "function") {
                if (!r.inspection.clearForTraffic()) {
                    cmClosedRecord(a, "traffic-held", {code:"TERMINAL_BLOCKED", verified:false});
                    return transition("finish");
                }
                return transition("traffic");
            }
            return transition("finish");
        }
        if (!r.inspection.ready(i)) return wait(150000);
        var resultRow = r.inspection.read(i, Date.now() - r.since);
        if (!resultRow) return wait(150000);
        cmClosedLease(a, r);
        cmRequire(r.context === cmClosedContext(r.filename), "LOST_WORKSPACE");
        cmClosedRecord(a, resultRow.label, resultRow.record);
        var code = resultRow.record.result.code;
        var unavailable = code === "UNOBSERVABLE" || code === "INCOMPLETE_TABLE";
        return completed(resultRow.kind + ".observe", unavailable ? "UNOBSERVABLE" : null);
    }
    if (r.step === "traffic") {
        if (!r.traffic) r.traffic = cmClosedTraffic(a, r);
        return r.traffic() ? transition("finish") : 250;
    }
    if (r.step === "finish") {
        if (r.iot && !r.iot.finish()) return 250;
        cmClosedRecord(a, "result", {role:r.role, session:a.session, trial:CM_TRIAL,
            build:CM_BUILD, attempts:r.seq, bytes:r.bytes, count:a.panel.count, verified:false});
        a.finished = true;
        return 250;
    }
    cmRequire(r.role === "deploy" && r.filename === "", "WRONG_ROLE");
    if (r.step === "devices") {
        if (i === plan.devices.length) return transition("modules");
        before();
        result = p.create(plan.devices[i]);
        cmRequire(result.created === true, "CREATE_UNCERTAIN");
        cmClosedRecord(a, "device-" + i, result);
        return completed("device.create");
    }
    if (r.step === "modules") {
        if (i === plan.modules.length) return transition("links");
        step = plan.modules[i];
        if (r.modulePending) {
            if (!p.complete(step)) return wait(150000);
            r.modulePending = false;
            cmClosedRecord(a, "module-" + i, step);
            return completed("module.install");
        }
        if (!p.ready(step)) return wait(150000);
        before();
        result = p.install(step);
        cmRequire(result.applied && result.power_restored, "INSTALL_UNCERTAIN");
        r.modulePending = true;
        r.since = Date.now();
        return 400;
    }
    if (r.step === "links") {
        if (!r.late) r.late = cmClosedUplinks(plan);
        if (i === plan.links.length) {
            cmClosedGraph(p.snapshot(), r.late);
            if (radio && !plan.actions.length) return transition("radio");
            if (!plan.actions.length) return transition("save");
            r.config = cmClosedConfiguration(ipc, plan, p.owns);
            r.steps = r.config.steps();
            cmRequire(r.config.phones() === Object.keys(r.late).length, "PHONE_COUNT");
            return transition("apply");
        }
        if (r.late[i]) {
            r.position++;
            return 20;
        }
        before();
        cmRequire(p.link(plan.links[i]).created === true, "LINK_UNCERTAIN");
        return completed("link.create");
    }
    if (r.step === "cables") {
        if (i === plan.links.length) {
            cmClosedGraph(p.snapshot());
            cmRequire(p.custody() === true, "INVENTORY_CHANGED");
            r.cabled = true;
            transition("apply");
            r.position = r.resume;
            return 20;
        }
        if (!r.late[i]) {
            r.position++;
            return 20;
        }
        before();
        cmRequire(p.link(plan.links[i]).created === true, "LINK_UNCERTAIN");
        cmRequire(r.config.linked(r.late[i]) === true, "PHONE_CHANGED");
        return completed("link.create");
    }
    if (r.step === "discovery") {
        if (i === plan.cdp_refresh.length) {
            r.discovery = null;
            transition("apply");
            r.position = r.resume;
            return 20;
        }
        step = plan.cdp_refresh[i];
        if (!r.restart) {
            r.restart = r.discovery.local(step);
            if (!r.restart.ready) {
                cmClosedLease(a, r);
                cmClosedRecord(a, "discovery-" + i, {name:step.name, code:"WITHHELD", accepted:0,
                    verified:false, before:r.restart});
                r.restart = null;
                return completed("cdp.restart", "WITHHELD");
            }
        }
        before();
        result = r.config.restart(step);
        if (!result.done) return 20;
        r.restarted = (r.restarted || 0) + 1;
        cmClosedRecord(a, "discovery-" + i, {name:step.name, code:"ACCEPTED",
            accepted:result.accepted, verified:false, before:r.restart});
        r.restart = null;
        return completed("cdp.restart");
    }
    if (r.step === "apply") {
        if (!r.cabled && i && r.steps[i - 1].kind === "voice_signal" &&
                (i === r.steps.length || r.steps[i].kind !== "voice_signal")) {
            cmRequire(p.custody() === true, "INVENTORY_CHANGED");
            r.resume = i;
            return transition("cables");
        }
        // One DHCP client is outstanding at a time. Both waits only read.
        var next = r.steps[i], waiting = r.starting !== undefined && r.starting !== null;
        if (plan.profile === "full" && (waiting ||
                (next && next.kind === "set_endpoint_dhcp" && !r.quiet))) {
            if (!r.clients) r.clients = cmClosedClients(ipc, plan, p.owns);
            var reading = waiting ? r.clients.poll(now) : r.clients.ready(now);
            cmClosedLease(a, r);
            cmRequire(r.context === cmClosedContext(""), "LOST_WORKSPACE");
            if (!reading) return waiting ? 500 : 1000;
            cmClosedRecord(a, waiting ? "client-" + r.starting : "network-ready", reading);
            r.starting = null;
            r.quiet = true;
            r.since = Date.now();
            return 20;
        }
        if (plan.profile === "full") {
            // A wait yields between reads. Never queue a second action or
            // treat the address counts as authority to change the workspace.
            var key = "";
            if (i === r.steps.length) key = "settle-after";
            else if (i && r.steps[i - 1].phase !== "control" &&
                    r.steps[i].phase === "control") key = "settle-before";
            else if (i && r.steps[i - 1].kind !== "voice_signal" &&
                    r.steps[i].kind === "voice_signal") key = "settle-wired";
            if (key && r.settled !== key) {
                if (!r.settling) r.settling = cmClosedSettle(ipc, plan, p.owns,
                    key === "settle-wired", key === "settle-before",
                    key === "settle-before", key === "settle-after");
                var windowResult = r.settling.poll(now);
                cmClosedLease(a, r);
                cmRequire(r.context === cmClosedContext(""), "LOST_WORKSPACE");
                if (!windowResult) return 400;
                cmClosedRecord(a, key, windowResult);
                r.settling = null;
                r.settled = key;
                r.since = Date.now();
                return 20;
            }
            if (key === "settle-before" && !r.discovered) {
                r.discovered = true;
                cmRequire(p.custody() === true, "INVENTORY_CHANGED");
                r.discovery = cmClosedDiscovery(ipc, plan, p.owns, r.config);
                var gate = r.discovery.gate();
                cmClosedLease(a, r);
                cmRequire(r.context === cmClosedContext(""), "LOST_WORKSPACE");
                cmClosedRecord(a, "discovery-gate", {code:gate.ready ? "READY" : "WITHHELD",
                    verified:false, before:gate});
                if (!gate.ready) {
                    r.discovery = null;
                    return 20;
                }
                r.resume = i;
                return transition("discovery");
            }
        }
        if (radio && i === r.steps.length)
            return transition(plan.profile === "radio-zone" ? "network" : "radio");
        if (i === r.steps.length) {
            if (plan.profile === "full" && typeof cmClosedIot === "function" && !r.iotDone) {
                if (!r.iot) r.iot = cmClosedIot(a, r);
                if (!r.iot.poll(now)) return r.iot.waitMs();
                r.iotDone = true;
            }
            cmClosedVoicePorts(a, r, r.config);
            r.memory = cmClosedPersistence(ipc, plan, r.config, r.role);
            r.ios = r.memory.names();
            return transition("persist");
        }
        step = r.steps[i];
        before();
        result = r.config.apply(step);
        cmRequire(result && typeof result.done === "boolean", "COMMAND_UNCERTAIN");
        // Tie this attempt to a boot poll. No command was sent for it.
        if (result.code === "WAIT_BOOT") {
            cmClosedRecord(a, "boot-wait-" + r.seq, {index:i, code:result.code});
        }
        if (!result.done) return result.code === "WAIT_BOOT" ? wait(150000) : 20;
        cmClosedRecord(a, "action-" + i, {id:step.id, result:result});
        var delay = completed(step.kind);
        if (step.kind !== "set_endpoint_dhcp") return delay;
        if (plan.profile !== "full") return 1000;
        // Hold every later step until this one client has settled.
        r.clients.started(Date.now(), step);
        r.starting = i;
        return 500;
    }
    if (r.step === "persist") {
        if (i === r.ios.length) return transition("save");
        cmRequire(r.config.available(r.ios[i]), "IOS_REBOOTED");
        before();
        var written = r.memory.write(i);
        cmRequire(written.name === r.ios[i] && written.result.code === "WRITE_ACCEPTED",
            "IOS_WRITE_UNCONFIRMED");
        cmClosedRecord(a, "persist-" + i, written);
        return completed("startup.write");
    }
    if (r.step === "network") {
        cmRequire(plan.profile === "radio-zone" && p.custody() === true, "RADIO_INVENTORY");
        cmClosedLease(a, r);
        cmRequire(r.context === cmClosedContext(""), "LOST_WORKSPACE");
        var gate = cmClosedZone(ipc, plan, a, r, now);
        cmClosedLease(a, r);
        cmRequire(r.context === cmClosedContext(""), "LOST_WORKSPACE");
        if (!gate) return 400;
        // Without a ready path the radios stay untouched and the session ends.
        return transition(gate.ready === true ? "radio" : "save");
    }
    if (r.step === "radio") {
        cmRequire(radio && p.custody() === true, "RADIO_INVENTORY");
        cmClosedLease(a, r);
        cmRequire(r.context === cmClosedContext(""), "LOST_WORKSPACE");
        var outcome = cmRadioPilot(ipc, r, a);
        cmClosedLease(a, r);
        cmRequire(r.context === cmClosedContext(""), "LOST_WORKSPACE");
        if (outcome.done === true) return transition("save");
        cmRequire(outcome.done === false && cmInteger(outcome.waitMs) &&
            outcome.waitMs >= 10 && outcome.waitMs <= 2000, "RADIO_INTERVAL");
        return outcome.waitMs;
    }
    cmRequire(r.step === "save", "INVALID_PHASE");
    // Let the current UI owner check finish before the transient save
    // progress window can appear. This hint never replaces a watch lease.
    var windowPath = a.dir + "/save-watch.txt";
    if (r.savePending === undefined) {
        cmRequire(p.custody() === true, "INVENTORY_CHANGED");
        graph = p.snapshot();
        cmClosedLease(a, r);
        cmRequire(r.context === cmClosedContext(""), "LOST_WORKSPACE");
        cmClosedGraph(graph);
        if (plan.profile === "full" || radio) {
            cmRequire(f.fileExists(windowPath) === false, "SAVE_WINDOW_CONFLICT");
            r.savePending = Date.now();
        }
        cmClosedRecord(a, "before-save", graph);
        if (plan.profile === "full" || radio) return 100;
    }
    if (plan.profile === "full" || radio) {
        cmRequire(now >= r.savePending, "SAVE_WINDOW_CONFLICT");
        cmRequire(now - r.savePending < 35000, "SAVE_ACK_EXPIRED");
        if (f.fileExists(windowPath) === false) return 100;
        cmRequire(f.getFileSize(windowPath) === 46, "SAVE_WINDOW_CONFLICT");
        var notice = cmRead(f, windowPath), sent = Number(notice.slice(33));
        now = Date.now();
        cmRequire(/^\d{13}$/.test(notice.slice(33)) && notice === a.session + ":" + sent && sent >= r.savePending &&
            now >= sent, "SAVE_WINDOW_CONFLICT");
        cmRequire(now - sent < 2500, "SAVE_ACK_EXPIRED");
    }
    cmRequire(p.custody() === true, "INVENTORY_CHANGED");
    before();
    cmRequire(f.directoryExists(r.target) === false && f.fileExists(r.target) === false, "SAVE_CONFLICT");
    if (typeof cmClosedIot === "function") cmClosedLease(a, r);
    if (plan.profile === "full" || radio) {
        now = Date.now();
        cmRequire(now >= sent && now - sent < 5000, "SAVE_ACK_EXPIRED");
    }
    r.fileAttempt = true;
    a.app.fileSaveAsAsync(r.target);
    return transition("file");
}

// One reading of the 69 phone-facing switch ports after the last address
// window. No console, command, wait or retry. The values are advisory and
// never decide whether to save. Lost identity still stops the session.
function cmClosedVoicePorts(a, r, reader) {
    if (CM_PLAN.profile !== "full") return;
    var signals = CM_PLAN.voice_signals;
    cmRequire(signals.length === 69, "VOICE_PORT_PLAN");
    var out = {code:"VOICE_PORTS", verified:false, expected:69, matched:0, drift:0, unobserved:0};
    out.rows = signals.map(function (signal) {
        var v = reader.observe(signal), row = {id:signal.id, code:v.code};
        ["mode", "access", "voice", "up", "protocol"].forEach(function (key) {
            row[key] = v[key] === undefined ? null : v[key];
        });
        out[v.code === "MATCH" ? "matched" : v.code === "DRIFT" ? "drift" : "unobserved"]++;
        return row;
    });
    cmClosedLease(a, r);
    cmRequire(r.context === cmClosedContext(r.filename), "LOST_WORKSPACE");
    cmClosedRecord(a, "voice-ports", out);
}

function cmClosedObserve(a, r, transition, completed) {
    if (!r.reader) {
        r.reader = cmClosedConfiguration(ipc, CM_PLAN, r.role === "deploy" ? r.physical.owns : null);
    }
    var steps = CM_PLAN.actions, i = r.position;
    if (i < steps.length) {
        var row = steps[i];
        var result = r.reader.observe(row);
        if (result.code === "WAIT_BOOT") {
            cmRequire(Date.now() - r.since < 150000, "WAIT_EXPIRED");
            return 400;
        }
        if (r.role === "deploy" && typeof cmClosedTraffic === "function" &&
                (row.kind === "set_endpoint_dhcp" || row.kind === "set_endpoint_static") &&
                result.address) {
            if (!r.trafficAddresses) r.trafficAddresses = {};
            var slot = "@" + result.address;
            r.trafficAddresses[slot] = !r.trafficAddresses[slot] && result.code === "MATCH" ?
                row.id : "DUPLICATE_OR_UNCONFIRMED";
        }
        cmClosedRecord(a, "observed-" + i, {id:row.id, result:result});
        return completed("action.observe");
    }
    if (!r.memory) {
        cmRequire(r.role === "reopen", "PERSISTENCE_MISSING");
        cmClosedVoicePorts(a, r, r.reader);
        r.memory = cmClosedPersistence(ipc, CM_PLAN, r.reader, r.role);
    }
    r.inspection = cmClosedInspection(ipc, CM_PLAN, r.reader, r.memory);
    return transition("diagnose");
}
