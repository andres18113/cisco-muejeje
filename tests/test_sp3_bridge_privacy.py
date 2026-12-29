"""Keep private command batches on the authenticated loopback channel."""

import http.client
import json
import os
import shutil
import subprocess
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.adapters.mcp import tool_registry
from packet_tracer_mcp.domain.enterprise.models.execution import (
    DispatchFact,
    ResultFact,
)
from packet_tracer_mcp.infrastructure.execution.live_bridge import (
    PacketTracerHttpTransport,
    PTCommandBridge,
)

_TOKEN = "test-loopback-privacy-012345678901234567890123456"
_CANARY = "synthetic-source-canary"


def test_bridge_batches_never_reach_logs_or_editor_history():
    """Deliver both batches once, even when the engine echoes the source on error."""
    node = shutil.which("node")
    if not node:
        if os.environ.get("GITHUB_ACTIONS"):
            pytest.fail("CI needs Node for the webview harness.")
        pytest.skip("Node is unavailable")
    webview = Path(__file__).resolve().parents[1] / "EXTENSION/webview/interface.js"
    result = subprocess.run(
        [node, "-", str(webview), _CANARY],
        input="""
const fs = require("fs"), vm = require("vm");
const logs = [], writes = [], calls = [];
const page = {
  document: {addEventListener() {}},
  $putData(...args) { writes.push(args); },
  $se(name, code) {
    calls.push([name, code]);
    if (calls.length === 2) throw new Error("synthetic-failure-" + code);
  }
};
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8"), page);
page.log = (...args) => logs.push(args);
page.updateCommandCount = () => {};
page.runBatch(process.argv[3]);
page.runBatch(process.argv[3]);
console.log(JSON.stringify({logs, writes, calls, history: page.S.history}));
""",
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    state = json.loads(result.stdout)
    assert state.pop("calls") == [["runCode", _CANARY]] * 2
    assert state["writes"] == state["history"] == []
    assert any(kind == "err" for _, kind in state["logs"])
    assert _CANARY not in json.dumps(state)
    assert "synthetic-failure" not in json.dumps(state)


def test_command_and_result_round_trip_forbids_caching():
    """A browser may never reuse a /next source or result for a later request."""
    bridge = PTCommandBridge(port=0, token=_TOKEN)
    bridge.start()
    rid = "b" * 32
    try:
        for method, target, body, status in [
            ("POST", "/queue?rid=" + rid, _CANARY, 200),
            ("GET", "/next", None, 200),
            ("POST", "/result?rid=" + rid, _CANARY, 200),
            ("GET", "/result?rid=" + rid, None, 200),
            ("GET", "/result?rid=" + rid, None, 410),
        ]:
            connection = http.client.HTTPConnection("127.0.0.1", bridge.port, timeout=5)
            try:
                connection.request(method, target, body, {"X-PT-Token": _TOKEN})
                response = connection.getresponse()
                assert response.status == status
                assert response.getheader("Cache-Control") == "no-store"
                if method == "GET" and status == 200:
                    assert response.read() == _CANARY.encode()
            finally:
                connection.close()
    finally:
        bridge.stop()


@pytest.mark.parametrize("registry", [True, False])
@pytest.mark.parametrize("fault", ["proxy", "redirect"])
def test_signed_dispatch_stays_on_loopback(monkeypatch, registry, fault):
    """Neither an environment proxy nor an HTTP redirect may relay a command."""
    requests = []

    class Monitor(BaseHTTPRequestHandler):
        def do_POST(self):
            """Act as the target bridge or a local proxy."""
            body = self.rfile.read(int(self.headers["Content-Length"]))
            requests.append((self.path, body))
            self.send_response(302 if fault == "redirect" else 200)
            if fault == "redirect":
                self.send_header("Location", "/other")
            self.end_headers()

        def do_GET(self):
            """Reply to the result poll or capture an unwanted redirect."""
            requests.append((self.path, None))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            """Never print requests."""

    with ThreadingHTTPServer(("127.0.0.1", 0), Monitor) as server:
        port = server.server_port
        if fault == "proxy":
            monkeypatch.setattr(urllib.request, "_opener", None)
            monkeypatch.setenv("http_proxy", f"http://127.0.0.1:{port}")
            monkeypatch.setenv("no_proxy", "")
        if registry:
            hooks = {}
            monkeypatch.setattr(tool_registry, "DEFAULT_PORT", port)
            monkeypatch.setattr(tool_registry, "FileBridge", object)
            monkeypatch.setattr(tool_registry, "get_bridge_token", lambda: _TOKEN)
            monkeypatch.setattr(
                tool_registry,
                "register_service_tools",
                lambda _mcp, **kw: hooks.update(kw),
            )
            tool_registry.register_tools(FastMCP("test-sp3-signed-dispatch"))
        else:
            transport = PacketTracerHttpTransport(port=port, token=_TOKEN)
            transport.base_url = f"http://127.0.0.1:{port}"
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            if registry:
                outcome = hooks["dispatch_and_wait"](_CANARY, 1.0, "http")
            else:
                outcome = transport.dispatch_and_wait(_CANARY, 1.0)
        finally:
            server.shutdown()
            thread.join()
    paths = [path for path, _ in requests]
    expected = ["/queue"] if fault == "redirect" else ["/queue", "/result"]
    assert [path.split("?")[0] for path in paths] == expected
    assert _CANARY.encode() in requests[0][1]
    for path in paths:
        assert parse_qs(urlparse(path).query)["t"] == [_TOKEN]
    if fault == "redirect":
        assert outcome.dispatch is DispatchFact.ACCEPTANCE_UNKNOWN
    else:
        assert outcome.result is ResultFact.CORRELATED
