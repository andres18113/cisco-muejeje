/* One non-reentrant evaluator per session. A new engine always gets a new folder. */
function cmOwn(obj, key) {
    return Object.prototype.hasOwnProperty.call(obj, key);
}

function cmRecord(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
}

function cmInteger(value) {
    return typeof value === "number" && isFinite(value) &&
        value >= 0 && value < 9007199254740992 && Math.floor(value) === value;
}

/* All variable filename components must pass this check before path resolution. */
function cmId(value) {
    return typeof value === "string" && /^[a-f0-9]{32}$/.test(value);
}

function cmEnvelope(raw, id, agent) {
    var request;
    try { request = JSON.parse(raw); } catch (invalid) { return null; }
    if (!cmRecord(request)) return null;
    var pinned = cmOwn(request, "install");
    var keys = pinned ? "args,deadline_ms,install,name,op,seq,session,v" :
        "args,deadline_ms,name,op,seq,session,v";
    if (Object.keys(request).sort().join(",") !== keys ||
        (pinned && (typeof request.install !== "string" || !/^[0-9a-f]{64}$/.test(request.install))) ||
        request.v !== 1 || request.session !== agent.session ||
        request.op !== id || typeof request.name !== "string" ||
        !/^[a-z][a-z0-9_.]{0,63}$/.test(request.name) ||
        !cmRecord(request.args) || !cmInteger(request.deadline_ms) ||
        request.seq !== agent.last + 1 || request.seq > 10000 ||
        (request.seq === 1) !== (request.name === "hello")) return null;
    return request;
}

function cmFits(text, bytes) {
    if (text.length > bytes) return false;
    try { return encodeURIComponent(text).replace(/%[A-F0-9]{2}/g, "_").length <= bytes; }
    catch (invalid) { return false; }
}

function cmReceipt(agent, request, raw, started, outcome, code, value) {
    var result = {
        v: 1, session: agent.session, seq: request.seq, op: request.op,
        name: request.name, build: CM_BUILD, request: raw,
        outcome: outcome, started: started, code: code, value: value, end: request.op
    };
    var text;
    try {
        if (value === undefined) throw new Error("No value");
        text = JSON.stringify(result);
        if (cmFits(text, 1048576)) return text;
        result.code = "RESULT_TOO_LARGE";
    } catch (invalid) {
        result.code = "RESULT_NOT_SERIALIZABLE";
    }
    result.outcome = started ? "UNKNOWN" : "REFUSED";
    result.value = null;
    return JSON.stringify(result);
}

/* Detect missing or changed readback. The host independently compares the
 * loaded bytes to the trusted build manifest. This is not authentication. */
function cmSourceMatches(agent, request) {
    // Only the controller can verify independently exported files.
    // The digest in the dialog is for the operator to compare.
    if (!request.install) return false;
    try {
        if (agent.source === null) return agent.files.fileExists(agent.readback) === false;
        return !!agent.source && cmRead(agent.files, agent.readback) === agent.source;
    }
    catch (unavailable) { return false; }
}

function cmConfirm(agent, request) {
    /* Disallow markup and ambiguous display controls in the native question. */
    var detail = JSON.stringify(request.args);
    if (detail.length > 1200 || /[<>&\u202a-\u202e\u2066-\u2069]/.test(detail)) return false;
    var yes = 0x00004000;
    var no = 0x00010000;
    return agent.app.showMessageBox(
        "Cisco-Muejeje", "Allow one " + request.name + " operation?",
        detail + "\nOperation " + request.op + (request.install ?
            "\nCompare with trusted .pts SHA-256 before accepting\n" + request.install : ""),
        4, yes | no, no, no
    ) === yes;
}

/* No global approval flag. A modal response is valid only inside this call. */
function cmExecute(agent, request, raw, paths, marker) {
    function refuse(code) {
        return cmReceipt(agent, request, raw, false, "REFUSED", code, null);
    }
    var hello = request.name === "hello";
    var operation = cmOwn(agent.operations, request.name) ? agent.operations[request.name] : null;
    if (Date.now() >= request.deadline_ms) return refuse("EXPIRED");
    if (hello) {
        if (Object.keys(request.args).length) return refuse("INVALID_ARGUMENTS");
    } else {
        if (!agent.greeted) return refuse("HELLO_REQUIRED");
        if (!operation) return refuse("UNSUPPORTED_OPERATION");
        try {
            if (typeof operation.mutates !== "boolean" ||
                operation.validate(request.args) !== true) return refuse("INVALID_ARGUMENTS");
            if (operation.mutates && !cmSourceMatches(agent, request)) return refuse("SOURCE_UNVERIFIED");
            if (operation.mutates && (agent.uncertain || !cmConfirm(agent, request))) {
                return refuse("NOT_AUTHORIZED");
            }
        } catch (error) {
            return refuse("AUTHORIZATION_UNAVAILABLE");
        }
    }

    /* An event loop can run during the native confirmation dialog. */
    if (agent.state !== "ready") return refuse("SESSION_CLOSED");
    if (operation && operation.mutates && !cmSourceMatches(agent, request)) return refuse("SOURCE_UNVERIFIED");
    if (cmRead(agent.files, paths.input) !== raw ||
        cmRead(agent.files, paths.marker) !== marker) {
        agent.state = "blocked";
        return refuse("REQUEST_CHANGED");
    }
    if (Date.now() >= request.deadline_ms) return refuse("EXPIRED");
    if (hello) {
        agent.greeted = true;
        return cmReceipt(agent, request, raw, false, "COMPLETED", "OK", cmIdentity(agent));
    }

    var value;
    var effectPossible = false;
    function beforeMutation() { effectPossible = true; }
    try { value = operation.run(request.args, beforeMutation); }
    catch (failure) {
        /* A handler start is observable even when a typed prerequisite refuses
         * the operation. Never infer safety from a native exception's text. */
        if ((operation.mutates || request.name === "module.observe") &&
                !effectPossible && typeof operation.refusalCode === "function") {
            var reason = null;
            try { reason = operation.refusalCode(failure); }
            catch (unreadable) { /* Keep the result ambiguous. */ }
            if (typeof reason === "string" && /^[A-Z][A-Z0-9_]{0,63}$/.test(reason) && reason !== "OK") {
                return cmReceipt(agent, request, raw, true, "REFUSED", reason, null);
            }
        }
        if (operation.mutates) agent.uncertain = true;
        return cmReceipt(agent, request, raw, true, "UNKNOWN", "HANDLER_FAILED", null);
    }
    var reply = cmReceipt(agent, request, raw, true, "COMPLETED", "OK", value);
    if (operation.mutates && JSON.parse(reply).outcome === "UNKNOWN") agent.uncertain = true;
    return reply;
}

/* Reserve before crossing an IPC boundary. A failed claim closes this session. */
function cmAdmit(agent, paths, request, raw) {
    agent.last = request.seq;
    agent.seen[request.op] = true;
    var marker = JSON.stringify({
        v: 1, session: agent.session, seq: request.seq, op: request.op, end: request.op
    });
    if (agent.files.fileExists(paths.marker) !== false ||
        agent.files.fileExists(paths.output) !== false ||
        !cmWrite(agent.files, paths.marker, marker)) {
        agent.state = "blocked";
        return;
    }
    var start = Date.now();
    agent.pending = {
        path: paths.output,
        body: cmExecute(agent, request, raw, paths, marker)
    };
    if (agent.panel) {
        try { cmPanelRecord(agent, request, agent.pending.body, start); }
        catch (unavailable) { /* The display cannot change a receipt. */ }
    }
}
