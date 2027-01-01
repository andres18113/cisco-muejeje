// Only the generated, immutable profile is executable. No general mailbox.
function cmOperations() { return {}; }

function cmRequire(ok, code) {
    if (!ok) throw new Error(code);
}

function cmClosedContext(filename) {
    function id(obj) {
        var value = obj.getObjectUuid();
        cmRequire(typeof value === "string" &&
            /^\{[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\}$/i.test(value) &&
            /[1-9a-f]/i.test(value), "NO_IDENTITY");
        return value;
    }
    var app = ipc.appWindow(), file = app.getActiveFile(), net = ipc.network();
    var space = app.getActiveWorkspace(), sid = app.getSessionId();
    var path = file.getSavedFilename();
    cmRequire(typeof sid === "string" && sid.length && app.getVersion() === "9.0.1.0858" &&
        file.isActivityFile() === false && typeof path === "string" &&
        path.replace(/\\/g, "/").toLowerCase() === filename.toLowerCase(), "DOCUMENT_MISMATCH");
    cmRequire(id(file.getMainNetwork()) === id(net) && id(file.getWorkspace()) === id(space) &&
        id(app.getActiveFile()) === id(file), "WORKSPACE_MISMATCH");
    return JSON.stringify([sid, id(file), id(net), id(space), id(space.getLogicalWorkspace())]);
}

// Read the new slot first. Only an absent slot can fall back to the previous
// pulse. A torn or foreign marker is never permission to keep dispatching.
function cmClosedPressure(a, state) {
    var files = a.files, root = a.dir + "/memory-", slot = Math.floor(Date.now() / 2000);
    var pulse = root + slot + ".txt", warning = root + "warn";
    // Drain is durable. A slow native call may outlive the last valid pulse.
    cmRequire(files.fileExists(root + "drain") === false, "MEMORY_DRAIN");
    var present = files.fileExists(pulse);
    if (present === false) {
        pulse = root + (slot - 1) + ".txt";
        present = files.fileExists(pulse);
    }
    cmRequire(present === true && files.getFileContents(pulse) === a.session,
        "MEMORY_TELEMETRY_LOST");
    if (!state.memoryWarning && files.fileExists(warning) !== false) {
        cmRequire(files.getFileContents(warning) === a.session, "MEMORY_TELEMETRY_LOST");
        state.memoryWarning = true;
    }
    cmRequire(files.fileExists(root + "drain") === false, "MEMORY_DRAIN");
}

function cmClosedLease(a, state) {
    var now = Date.now(), files = a.files;
    var slot = Math.floor(now / 10000);
    function active(n) {
        var path = a.dir + "/watch-" + n + ".txt";
        return files.fileExists(path) === true && cmRead(files, path) === a.session;
    }
    cmRequire(a === cmAgent && a.panel && a.state === "ready" && now >= state.issued &&
        now < state.deadline && now >= state.lastClock - 1000 &&
        files.fileExists(a.dir + "/cancel") === false &&
        (active(slot) || active(slot - 1)), "SUPERVISION_LOST");
    if (typeof cmClosedIot === "function") cmClosedPressure(a, state);
    state.lastClock = now;
}

function cmClosedRecord(a, label, value) {
    var path = a.dir + "/" + label + ".json";
    cmRequire(a.files.fileExists(path) === false &&
        cmWrite(a.files, path, JSON.stringify(value)), "RECORD_UNCERTAIN");
}

function cmClosedBegin(a, raw) {
    var ticket = JSON.parse(raw);
    cmRequire(cmRecord(ticket) &&
        Object.keys(ticket).sort().join(",") === "build,issued,role,session,trial" &&
        ticket.build === CM_BUILD && ticket.session === a.session && ticket.trial === CM_TRIAL &&
        (ticket.role === "deploy" || (typeof cmClosedIot !== "function" && CM_PLAN.profile !== "radio-sample" &&
            CM_PLAN.profile !== "radio-cross" && CM_PLAN.profile !== "radio-discovery" &&
            CM_PLAN.profile !== "radio-profile-only" && CM_PLAN.profile !== "radio-stock" &&
            CM_PLAN.profile !== "radio-align" && CM_PLAN.profile !== "radio-six" &&
            CM_PLAN.profile !== "radio-zone" && ticket.role === "reopen")) && cmInteger(ticket.issued) &&
        Date.now() - ticket.issued <= 10000, "PERMIT_INVALID");
    var folder = cmRoot(a.app).slice(0, -3) + "/trials/" + CM_TRIAL;
    var state = {
        role: ticket.role, issued: ticket.issued, lastClock: ticket.issued,
        deadline: ticket.issued + (CM_PLAN.profile === "full" ? 10800000 : 1200000),
        step: "entry", position: 0, fileAttempt: false, context: cmClosedContext(""),
        target: folder + (ticket.role === "deploy" ? "/result.pkt" : "/copy.pkt"),
        filename: "", modulePending: false, physical: cmClosedPhysical(ipc, CM_PLAN),
        seq: 0
    };
    cmClosedLease(a, state);
    var claim = folder + "/" + state.role + ".claim";
    var net = ipc.network();
    cmRequire(net.getDeviceCount() === 0 && net.getLinkCount() === 0 &&
        state.context === cmClosedContext(""), "NONEMPTY");
    cmRequire(a.files.directoryExists(folder) === true &&
        a.files.directoryExists(claim) === false && a.files.fileExists(claim) === false &&
        a.files.makeDirectory(claim) === true, "SPENT");
    cmClosedRecord(a, "entry", ticket);
    return state;
}

// Once a call can have reached the simulator, no error path may re-enter it.
function cmClosedTick(a) {
    if (a !== cmAgent || a.busy || a.state !== "ready") return;
    a.busy = true;
    var wait = 250;
    try {
        var path = a.dir + "/permit.json";
        if (!a.run && !a.finished && a.files.fileExists(path) === true) {
            cmRequire(a.files.getFileSize(path) <= 512, "PERMIT_SIZE");
            a.run = cmClosedBegin(a, cmRead(a.files, path));
        }
        if (a.run && !a.finished) {
            var run = a.run, start = Date.now(), position = run.position;
            cmClosedLease(a, run);
            // A warning slows dispatch. Avoid 821 half-second waits for saved
            // readbacks. Each row still takes the ordinary lease and context path.
            var group = run.memoryWarning && typeof cmClosedIot === "function" &&
                CM_PLAN.profile === "full" && run.role === "deploy" && run.step === "observe" &&
                run.fileAttempt === true && run.filename && run.filename === run.target;
            wait = cmClosedAdvance(a, run);
            for (var rows = 1; group && rows < 8; ++rows) {
                if (a.run !== run || a.finished || run.step !== "observe" ||
                        run.position !== position + 1 || run.position >= CM_PLAN.actions.length) break;
                cmClosedLease(a, run);
                var elapsed = Date.now() - start;
                if (elapsed < 0 || elapsed >= 40) break;
                position = run.position;
                wait = cmClosedAdvance(a, run);
            }
            // Keep the supervisor's short save acknowledgement window responsive.
            if (a.run.memoryWarning && !(a.run.step === "save" && wait === 100))
                wait = Math.max(wait, 500);
        }
    } catch (error) {
        a.finished = true;
        a.uncertain = true;
        var code = error instanceof Error && /^[A-Z][A-Z_0-9]{1,60}$/.test(error.message) ?
            error.message : "NATIVE_FAILURE";
        var r = a.run || {step:"entry", position:0, seq:0};
        try {
            cmClosedRecord(a, "failure", {step:r.step, position:r.position, seq:r.seq, code:code});
            if (a.run) cmClosedPreserve(a, a.run, code);
        } catch (ioError) { /* Lost evidence requires independent inspection. */ }
        // Optional diagnostics come last. A failed readback, late formatter
        // error or unavailable journal must never resume the controller.
        try {
            var shape = r.memory && r.memory.evidence();
            if (shape) cmClosedRecord(a, "persistence-state", shape);
        } catch (unavailable) { /* Retain the original outcome and receipts. */ }
    } finally {
        a.busy = false;
    }
    if (a !== cmAgent) return;
    try {
        if (Date.now() - a.heartbeat >= 1000) {
            for (var n = 0; n < 3; n++) {
                try { cmPublish(a); break; }
                catch (io) { if (n === 2) throw io; }
            }
        }
        a.timer = setTimeout(function () { cmClosedTick(a); }, wait);
    } catch (lost) {
        if (!a.finished) {
            a.finished = true;
            try { cmClosedRecord(a, "failure", {step:"timer", code:"ENGINE_UNAVAILABLE"}); }
            catch (unavailable) { /* The controller also checks freshness. */ }
        }
        a.state = "blocked";
        a.uncertain = true;
        try { cmPublish(a); } catch (expired) { /* No further dispatch. */ }
    }
}
function cmSchedule(a) {
    a.timer = setTimeout(function () { cmClosedTick(a); }, 100);
}

// A disposable partial project is evidence, never an input to another run.
// Require the same blank-origin document, live supervisor and known inventory.
// No preservation after ownership loss, I/O ambiguity, or a prior save attempt.
function cmClosedPreserve(a, r, code) {
    if (/^MEMORY_/.test(code)) return;
    if (CM_PLAN.profile === "radio-stock" || CM_PLAN.profile === "radio-align" ||
        CM_PLAN.profile === "radio-six") return;
    if (r.step === "devices") {
        var creation = r.physical.creationEvidence();
        if (creation) cmClosedRecord(a, "creation-evidence", creation);
    }
    if (/^(apply|discovery)$/.test(r.step) && r.config && /^(IOS|CONFIG)_/.test(code)) {
        cmClosedRecord(a, "ios-state", r.config.status());
    }
    // Keep the two scalar records above, never a partial project of the zone.
    if (CM_PLAN.profile === "radio-zone" || typeof cmClosedIot === "function") return;
    if (r.role !== "deploy" || r.fileAttempt || r.filename !== "" ||
        !r.seq || /LOST|WORKSPACE|CONTEXT|INVENTORY|RECORD|CONFLICT|_CHANGED/.test(code)) return;
    function checkOwner() {
        cmClosedLease(a, r);
        cmRequire(cmClosedContext("") === r.context && r.physical.custody() === true,
            "FOREIGN_PARTIAL");
        cmClosedLease(a, r);
        cmRequire(cmClosedContext("") === r.context, "LOST_WORKSPACE");
    }
    checkOwner();
    var graph = r.physical.snapshot();
    checkOwner();
    cmClosedRecord(a, "after-failure", graph);
    if (!graph.devices.length) return;
    var path = r.target.slice(0, -10) + "partial.pkt";
    cmClosedRecord(a, "preserving", {step:r.step, index:r.position});
    checkOwner();
    cmRequire(a.files.fileExists(path) === false &&
        a.files.directoryExists(path) === false, "PARTIAL_UNSAFE");
    r.fileAttempt = true;
    a.app.fileSaveAsAsync(path);
}
