// Optional, local status display. No IPC wrappers or request bodies are retained.
function cmPanelStatus() {
    var a = cmAgent;
    if (!a || !a.panel) return JSON.stringify({state: "stopped"});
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

function cmPanelOpen(agent) {
    var stage = "MANAGER";
    try {
        if (typeof webViewManager === "undefined" || !webViewManager) throw new Error("Panel unavailable");
        stage = "CREATE";
        var view = webViewManager.createWebView("Muejeje", "about:blank", 880, 590);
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
        stage = "SET_HTML";
        view.setHtml(CM_PANEL_HTML);
        stage = "SHOW";
        view.show();
        stage = "SHOW_RETURNED";
    } finally {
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
