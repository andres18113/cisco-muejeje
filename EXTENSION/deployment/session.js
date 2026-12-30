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
        (ticket.role === "deploy" || ticket.role === "reopen") && cmInteger(ticket.issued) &&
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
        if (!a.run && a.files.fileExists(path) === true) {
            cmRequire(a.files.getFileSize(path) <= 512, "PERMIT_SIZE");
            a.run = cmClosedBegin(a, cmRead(a.files, path));
        }
        if (a.run && !a.finished) {
            cmClosedLease(a, a.run);
            wait = cmClosedAdvance(a, a.run);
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
    } finally {
        a.busy = false;
    }
    if (a !== cmAgent) return;
    try {
        if (Date.now() - a.heartbeat >= 1000) cmPublish(a);
        a.timer = setTimeout(function () { cmClosedTick(a); }, wait);
    } catch (lost) {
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
    var graph = r.physical.snapshot();
    cmClosedRecord(a, "after-failure", graph);
    if (r.role !== "deploy" || r.fileAttempt || r.filename !== "" ||
        !r.seq || !graph.devices.length || /LOST|WORKSPACE|CONTEXT|INVENTORY|RECORD|CONFLICT|CHANGED/.test(code)) return;
    var path = r.target.slice(0, -10) + "partial.pkt";
    var names = {}, i;
    for (i = 0; i < CM_PLAN.devices.length; ++i) {
        var d = CM_PLAN.devices[i];
        names["#" + d.name] = d.model;
    }
    for (i = 0; i < graph.devices.length; ++i) {
        var row = graph.devices[i];
        if (row.type === 45 && row.model === "Power Distribution Device" && !row.ports.length) continue;
        cmRequire(names["#" + row.name] === row.model, "FOREIGN_PARTIAL");
        delete names["#" + row.name];
    }
    cmClosedRecord(a, "preserving", {step:r.step, index:r.position});
    cmClosedLease(a, r);
    cmRequire(r.context === cmClosedContext("") && a.files.fileExists(path) === false &&
        a.files.directoryExists(path) === false, "PARTIAL_UNSAFE");
    r.fileAttempt = true;
    a.app.fileSaveAsAsync(path);
}
