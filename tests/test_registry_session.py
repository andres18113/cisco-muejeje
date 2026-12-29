"""Keep one lazy bridge per MCP server across classic and service tools."""

from mcp.server.fastmcp import FastMCP

from packet_tracer_mcp.adapters.mcp import tool_registry
from packet_tracer_mcp.adapters.mcp.public_surface import PublicMcpSurface


def test_each_server_owns_one_lazy_session(monkeypatch, tmp_path):
    """File traffic and later HTTP bootstrap stay local to each registration."""
    mailboxes, owners, contacts, services = [], [], [], []

    class Mailbox:
        def __init__(self):
            self.dir = tmp_path
            self.active = True
            self.name = f"mailbox-{len(mailboxes)}"
            mailboxes.append(self)

        def pt_alive(self):
            return self.active

        def send_and_wait(self, script, timeout):
            assert self.active
            return self.name

    class Owner:
        saw_recent_unauthorized = True

        def start(self):
            owners.append(self)

    def offline(url, timeout):
        contacts.append(url)
        raise OSError("offline")

    monkeypatch.setattr(tool_registry, "FileBridge", Mailbox)
    monkeypatch.setattr(tool_registry, "PTCommandBridge", Owner)
    monkeypatch.setattr(tool_registry, "get_bridge_token", lambda: "test")
    monkeypatch.setattr(tool_registry, "bridge_urlopen", offline)
    monkeypatch.setattr(
        tool_registry, "register_service_tools", lambda mcp, **kw: services.append(kw)
    )
    servers = []
    for surface in PublicMcpSurface:
        server = FastMCP(surface.value)
        tool_registry.register_tools(server, public_surface=surface)
        servers.append(server)

    assert len(services) == len(mailboxes) == len(servers) == 2
    assert not contacts and not owners
    for index, (server, mailbox, hooks) in enumerate(
        zip(servers, mailboxes, services, strict=True)
    ):
        query = server._tool_manager.get_tool("pt_query_topology").fn
        assert query().strip() == mailbox.name
        assert hooks["send_and_wait"]("reportResult(1)", channel="file") == mailbox.name
        assert len(owners) == index
        mailbox.active = False
        assert "REJECTED" in query()
        export = server._tool_manager.get_tool("pt_export_topology").fn
        assert "REJECTED" in export()
        assert len(owners) == index + 1
