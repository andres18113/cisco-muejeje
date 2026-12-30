// Optional, local status display. No IPC wrappers or request bodies are retained.
function cmPanelStatus() {
    var a = cmAgent;
    if (!a) return JSON.stringify({state: "stopped"});
    if (!a.panel) return JSON.stringify({state: a.panelOpening ? "connecting" : "unavailable"});
    return JSON.stringify({
        state: a.uncertain ? "uncertain" : a.state,
        pending: a.busy || !!a.pending,
        version: a.version, build: CM_BUILD.slice(0, 10),
        count: a.panel.count, events: a.panel.events,
        devices: a.panel.devices, links: a.panel.links, ports: a.panel.ports
    });
}

function cmPanelRecord(agent, request, body, start) {
    var row = JSON.parse(body);
    var view = agent.panel;
    var known = cmOwn(agent.operations, request.name);
    var name = known || request.name === "hello" ? request.name : "unsupported";
    if (row.outcome === "COMPLETED" && name === "topology.observe") {
        var devices = row.value.devices, ports = 0;
        for (var i = 0; i < devices.length; i++) ports += devices[i].ports.length;
        view.devices = devices.length;
        view.links = row.value.links.length;
        view.ports = ports;
    }
    view.count++;
    view.events.unshift({
        seq: request.seq, name: name, outcome: row.outcome,
        ms: Math.max(0, Date.now() - start)
    });
    if (view.events.length > 12) view.events.pop();
}

// Cisco documents the signature, but no exception schema. Only report a
// bounded hint. Never stringify a native exception or emit its contents.
function cmPanelCreateStage(error) {
    var text = "";
    try {
        var code = error && error.code;
        if (code === "EACCES" || code === "EPERM" || code === "PERMISSION_DENIED") {
            return "CREATE_PERMISSION";
        }
        if (code === "ERR_INVALID_URL" || code === "INVALID_URL") return "CREATE_URL";
        if (error && error.name === "SecurityError") return "CREATE_SECURITY";
        text = typeof error === "string" ? error : error && error.message;
        text = typeof text === "string" ? text.slice(0, 256) : "";
        if (/\b(access|permissions?|privileges?) (denied|not granted)\b/i.test(text) ||
            /\b(insufficient|not enough) (security )?(permissions?|privileges?)\b/i.test(text) ||
            /\bdoes not have (the )?(required )?(security )?(permissions?|privileges?)\b/i.test(text)) {
            return "CREATE_PERMISSION";
        }
        if (/\b(invalid|unsupported|malformed) (url|uri|scheme)\b/i.test(text)) return "CREATE_URL";
        if (/\b(no matching overload(ed)?|wrong number of arguments|too few arguments)\b/i.test(text)) {
            return "CREATE_SIGNATURE";
        }
    } catch (unreadable) { /* An opaque rejection has no reliable subtype. */ }
    return text ? "CREATE" : "CREATE_OPAQUE";
}

function cmPanelOpen(agent) {
    var stage = "MANAGER";
    agent.panelOpening = true;
    try {
        if (typeof webViewManager === "undefined" || !webViewManager) throw new Error("Panel unavailable");
        // Script Modules own their manager. Never try the application manager
        // or another URL after an ambiguous or refused creation.
        var resource = typeof CM_PANEL_SHA256 === "string";
        var url = resource ? "this-sm:Interface0.htm" : "about:blank";
        var manager = webViewManager;
        var view;
        stage = "CREATE";
        try {
            if (typeof manager.createWebView !== "function") stage = "NO_CREATE_METHOD";
            else view = manager.createWebView("Muejeje", url, 880, 590);
        } catch (rejected) {
            stage = cmPanelCreateStage(rejected);
            throw new Error("Panel unavailable");
        }
        if (stage === "NO_CREATE_METHOD") throw new Error("Panel unavailable");
        if (!view) {
            stage = "NO_VIEW";
            throw new Error("Panel unavailable");
        }
        stage = "GET_ID";
        var id;
        try {
            id = view.getWebViewId();
            if (!id) stage = id === 0 ? "ZERO_ID" : "EMPTY_ID";
        } finally { if (!id) view.close(); }
        if (!id) throw new Error("Panel unavailable");
        agent.panel = {id: id, count: 0, events: [], devices: null, links: null, ports: null};
        if (!resource) {
            stage = "SET_HTML";
            view.setHtml(CM_PANEL_HTML);
        }
        stage = "SHOW";
        view.show();
        stage = "SHOW_RETURNED";
    } finally {
        agent.panelOpening = false;
        // One best-effort milestone, never an identity or proof of visibility.
        if (agent && agent === cmAgent) {
            try {
                cmWrite(agent.files, [agent.dir, "panel.json"].join("/"), JSON.stringify({stage: stage}));
            } catch (unavailable) { /* Optional diagnostics must not affect the engine. */ }
        }
    }
}

function cmPanelClose(agent) {
    var panel = agent.panel;
    agent.panel = null;
    if (panel && webViewManager.getWebView(panel.id)) webViewManager.closeWebView(panel.id);
}
