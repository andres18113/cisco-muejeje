# Packet Tracer extensions

The [first-party agent](agent/README.md) has an independent authoring kit,
three read-only MCP tools and eight optional typed tools. It is an offline-tested
candidate for Packet Tracer 9.0.1.0858. Its manual export and qualification
steps are separate from the legacy build below.

## Legacy MCP Control Center

The Packet Tracer extension that pairs with the MCP server. Packet Tracer loads it
as a compiled `.pts` script module, and this folder is its source. Cisco-Muejeje
does not publish a compiled build. The upstream project published `V5.2.pts` with
its [releases](https://github.com/Mats2208/MCP-Packet-Tracer/releases).

```
EXTENSION/
  webview/         Chromium webview UI (index.html + interface.js).
                   HTTP polling + the dashboard the user sees.
  script-engine/   Runs inside PT's script engine (main.js). The file-bridge,
                   token read, and installMcpHelpers live here — runs with or
                   without the window open.
```

## Two channels, one extension

- **Webview (HTTP)** — while the window is open, `interface.js` polls the bridge
  on `:54321` and runs commands. This is the panel with Editor / Terminal /
  Status / Quick Build.
- **Script engine (file-bridge)** — `main.js` runs whenever PT is open, even with
  the window closed. It reads a file mailbox under `%LOCALAPPDATA%` and executes
  from there. It's also where the shared helpers (`lwAddDevice`, etc.) live.

The MCP server picks one channel per command automatically.

## Tracking & license

`webview/*` and `script-engine/main.js` are this project's code and are tracked.
The other `script-engine/*.js` files are reference copies of
[PTBuilder](https://github.com/kimmknight/PTBuilder) (Kim Knight, unlicensed) and
are **git-ignored** — see [`script-engine/README.md`](script-engine/README.md) for
how to obtain them to build the `.pts`.
