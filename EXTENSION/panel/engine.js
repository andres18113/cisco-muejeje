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
    var view = webViewManager.createWebView("Muejeje", "about:blank", 880, 590);
    var id;
    try { id = view.getWebViewId(); }
    finally { if (!id) view.close(); }
    if (!id) throw new Error("Panel unavailable");
    agent.panel = {id: id, count: 0, events: [], devices: null, links: null, ports: null};
    view.setHtml(CM_PANEL_HTML);
    view.show();
}

function cmPanelClose(agent) {
    var panel = agent.panel;
    agent.panel = null;
    if (panel && webViewManager.getWebView(panel.id)) webViewManager.closeWebView(panel.id);
}
