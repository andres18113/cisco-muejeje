/* Cisco Packet Tracer Script Module entry points. Import the assembled main.js. */
var cmAgent = null;

function cmRead(files, path) {
    return String(files.getFileContents(path)).replace(/^\uFEFF/, "");
}

function cmWrite(files, path, text) {
    return files.writePlainTextToFile(path, text) === true && cmRead(files, path) === text;
}

function cmDirectory(files, path) {
    if (files.directoryExists(path) !== true && files.makeDirectory(path) !== true) {
        throw new Error("Agent directory unavailable");
    }
}

/* Packet Tracer supplies the user folder. Only the default Windows profile
 * layout is supported. A host with a redirected LOCALAPPDATA will not pair. */
function cmRoot(app) {
    var folder = String(app.getUserFolder()).replace(/\\/g, "/").replace(/\/+$/, "");
    folder = folder.replace(/\/Cisco Packet Tracer [0-9.]+$/i, "");
    if (!/^[A-Za-z]:\/Users\/[^\/:*?"<>|]+$/i.test(folder) || /[. ]$/.test(folder)) {
        throw new Error("Agent requires a standard Windows user profile");
    }
    return [folder, "AppData", "Local", "packet-tracer-mcp", "agent", "v1"].join("/");
}

/* Uniqueness only. The directory name is public and never grants authority. */
function cmSession(files, root) {
    var id = Date.now().toString(16);
    while (id.length < 32) id += Math.floor(Math.random() * 16).toString(16);
    var path = [root, id].join("/");
    if (!cmId(id) || files.directoryExists(path) !== false || files.makeDirectory(path) !== true) {
        throw new Error("Cannot create a fresh agent session");
    }
    return id;
}

function cmIdentity(agent) {
    return {
        v: 1, module: "org.ciscomuejeje.agent", version: "1.1.0",
        build: CM_BUILD, pt: agent.version, session: agent.session,
        heartbeat_ms: Date.now(), state: agent.state, last_seq: agent.last,
        capabilities: Object.keys(agent.operations).sort()
    };
}

function cmPublish(agent) {
    var identity = cmIdentity(agent);
    if (!cmWrite(agent.files, agent.status, JSON.stringify(identity))) {
        throw new Error("Identity publication failed");
    }
    agent.heartbeat = identity.heartbeat_ms;
}

/* Optional self-inspection. The documented ScriptModule method may be
 * unreachable on a given host. Never inspect any other module or file. */
function cmReadback(agent) {
    try {
        if (typeof _ScriptModule === "undefined" || !_ScriptModule ||
            typeof _ScriptModule.getScriptCode !== "function") return;
        agent.source = false; // A reachable but invalid readback must refuse writes.
        var text = String(_ScriptModule.getScriptCode("main.js"));
        if (text.indexOf(CM_BUILD) < 0 || text.indexOf("org.ciscomuejeje.agent") < 0) return;
        if (cmWrite(agent.files, agent.readback, text)) agent.source = text;
    } catch (unavailable) {
        /* The operator must check readback before qualifying this build. */
    }
}

function cmPoll(agent) {
    var files = agent.files;
    var names = files.getFilesInDirectory(agent.input);
    for (var i = 0; i < names.length; i++) {
        var file = String(names[i]);
        var id = file.slice(0, 32);
        if (!cmId(id) || file.slice(32) !== ".json" || cmOwn(agent.seen, id)) continue;
        var paths = {
            input: [agent.input, file].join("/"),
            marker: [agent.dir, "mark", file].join("/"),
            output: [agent.dir, "out", file].join("/")
        };
        var bytes = files.getFileSize(paths.input);
        if (!cmInteger(bytes) || bytes === 0 || bytes > 262144) continue;
        var raw = cmRead(files, paths.input);
        if (!cmFits(raw, 262144)) continue;
        var request = cmEnvelope(raw, id, agent);
        if (!request) continue;
        cmAdmit(agent, paths, request, raw);
        return;
    }
}

function cmTick(agent) {
    if (agent !== cmAgent || agent.busy || agent.state !== "ready") return;
    agent.busy = true;
    try {
        if (!agent.pending) cmPoll(agent);
        if (agent !== cmAgent) return;
        if (agent.pending || agent.state !== "ready" || Date.now() - agent.heartbeat >= 1000) {
            try { cmPublish(agent); }
            catch (unpublished) {
                if (!agent.pending) throw unpublished;
                // A heartbeat failure must not discard the completed receipt.
            }
        }
        if (agent.pending) {
            /* Retry only the retained bytes. Never re-enter the handler. */
            try {
                if (cmWrite(agent.files, agent.pending.path, agent.pending.body)) {
                    agent.pending = null;
                    agent.pollDelay = 12;
                }
            } catch (writeError) {
                /* A failed write follows the same bounded retry rule as false. */
            }
            if (agent.pending && ++agent.retries >= 3) {
                agent.state = "blocked";
                cmPublish(agent);
            }
            if (!agent.pending) agent.retries = 0;
        }
    } catch (ioError) {
        agent.state = "blocked";
        try { cmPublish(agent); } catch (unavailable) { /* Host freshness expires. */ }
    } finally {
        agent.busy = false;
    }
    if (agent === cmAgent && agent.state === "ready") cmSchedule(agent);
}

function cmSchedule(agent) {
    // A controller often reads back immediately. Decay after each idle tick.
    agent.timer = setTimeout(function () { cmTick(agent); }, agent.pollDelay);
    agent.pollDelay = Math.min(100, agent.pollDelay * 2);
}

function main() {
    if (cmAgent) return;
    var stage = "IPC";
    try {
        var files = ipc.systemFileManager();
        var app = ipc.appWindow();
        stage = "PROFILE";
        var root = cmRoot(app);
        stage = "VERSION";
        var version = String(app.getVersion());
        if (version !== "9.0.1.0858" || !/^[0-9a-f]{64}$/.test(CM_BUILD)) {
            throw new Error("Unsupported agent identity");
        }
        stage = "SESSION_DIRECTORY";
        cmDirectory(files, root);
        var session = cmSession(files, root);
        var dir = [root, session].join("/");
        stage = "CAPABILITIES";
        var agent = {
            app: app, files: files, operations: cmOperations(ipc),
            dir: dir, input: [dir, "in"].join("/"), status: [dir, "engine.json"].join("/"),
            readback: [dir, "loaded.txt"].join("/"), source: null,
            session: session, version: version, state: "ready",
            timer: null, pollDelay: 100, busy: false, last: 0, seen: {}, pending: null,
            retries: 0, greeted: false, uncertain: false
        };
        stage = "MAILBOX";
        cmDirectory(files, agent.input);
        cmDirectory(files, [dir, "mark"].join("/"));
        cmDirectory(files, [dir, "out"].join("/"));
        stage = "IDENTITY";
        cmReadback(agent);
        cmPublish(agent);
        stage = "TIMER";
        cmAgent = agent;
        cmSchedule(agent);
        if (typeof cmPanelOpen === "function") {
            try { cmPanelOpen(agent); }
            catch (unavailable) {
                if (typeof dprint === "function") dprint("Agent panel unavailable.");
            }
        }
    } catch (error) {
        if (cmAgent) cleanUp();
        if (typeof dprint === "function") dprint("Agent startup failed at " + stage + ".");
    }
}

function cleanUp() {
    if (!cmAgent) return;
    var agent = cmAgent;
    cmAgent = null;
    agent.state = "stopped";
    if (agent.panel) {
        try { cmPanelClose(agent); }
        catch (unavailable) {
            if (typeof dprint === "function") dprint("Check the agent panel.");
        }
    }
    if (agent.timer !== null) clearTimeout(agent.timer);
    try { cmPublish(agent); } catch (unavailable) { /* Host freshness expires. */ }
}
