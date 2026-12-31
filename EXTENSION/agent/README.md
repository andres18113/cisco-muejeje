# Cisco-Muejeje Agent 1.1.0

This is an experimental standalone PT Script Module for **Windows Packet Tracer
9.0.1.0858**. It has a fixed operation registry. The default build runs
without a webview.
There is no V5, V6, PTBuilder, raw JavaScript or legacy HTTP dependency in
this module. The existing server and mail workflows remain separate.

## Build locally

Use a clean checkout with its own editable installation and Node for the tests.
In PowerShell at the repository root, run the following.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_agent_build.py tests/test_agent_query.py
.\.venv\Scripts\python.exe -m scripts.build_agent --output dist/lab
.\.venv\Scripts\python.exe -m scripts.package_agent --output dist/lab
```

The generated `dist/lab/main.js` is the **only** import into Packet Tracer.
The script of the same name under `EXTENSION/agent/` is just one component.
The offline build concatenates original reviewed sources in a fixed order.
The build ID identifies those inputs. The manifest also hashes the assembled
bytes. Cisco's authoring UI must save the actual encrypted `.pts` separately.
Keep a trusted local copy of the manifest outside the mailbox.

### Check an independent export

Run the diagnostic comparison from the **original checkout** used to build
the kit. Export the script from a separate stopped import to a new file.
Keep the original exports and record their raw hashes. Use separate regular
files without hard links or a byte order mark. A staged file cannot serve
as its own export.

```powershell
.\.venv\Scripts\python.exe -m scripts.build_agent --output dist/lab --verify-loaded readback/main.js
```

For the default and embedded builds, this command requires byte equality.
Exit status 1 reports either missing or unusable input, or content that
differs from the build. Stop in either case and check the file origins
and selected kit. The controller's separate admission rules appear below.

### Experimental status panel

For a separate experimental build, pass `--panel` to both build and package
commands and choose a separate output directory. Import only that build's
assembled `main.js`. The read-only design displays counts from the last
topology observation and up to 12 recent operations. It has no control for
sending commands. On `fe75aed6` and `78c123cf`, the embedded page stopped at
`CREATE` with unchanged permissions. A ready engine alone does not
establish a visible panel.

To test Cisco's local Custom Interfaces mechanism, use `--panel-resource`
for both commands in a separate directory. Import exactly `main.js` in
Script Engine and `Interface0.htm` in Custom Interfaces, with those IDs.
Keep all global and file interface settings unchanged. From a separate
stopped import, export both assets and check them before starting.
The resource check rebuilds the manifest and both assets in memory from
the original checkout. Only the exported files may differ by CRLF to LF
conversion. The comparison preserves their bytes.

```bash
python -m scripts.build_agent --panel-resource --output dist/agent-resource \
  --verify-loaded readback/main.js --verify-interface readback/Interface0.htm
```

This variant is for observation only. Check that the panel shows Ready
and records both reads, that its own window closes when stopped, and that
Packet Tracer exits cleanly. A hash match proves only the files inspected.

## Controller

For the supported local Windows profile, configure a dedicated stdio MCP
server with the absolute checkout-local Python executable, repository root
as working directory, and these arguments.

```text
-m packet_tracer_mcp.agent_server --manifest dist/lab/manifest.json
```

Start one controller per new module session. Use `pt_agent_status` to handshake
and `pt_query_topology` to read inventory. One operator, one controller and
one active simulator are assumed. Stop if the target or active workspace is
uncertain. No automatic channel fallback is attempted.

### Controlled installation for 1.1.0

The default interface is read-only. The candidate adds lab-scoped device
and link creation and deletion, endpoint addressing,
fixed IOS changes and a subset of Server-PT settings. Use only a new empty
unsaved lab under exclusive control. A power cycle can lose unsaved changes.
The module refuses writes to pre-existing devices. No general CLI, mail
credentials or automatic recovery of partially applied changes are supported.

On stock 9.0.1.0858, the creation guard accepts eight exact model/type
pairs. These are admission rules. Confirm each native result independently.

| Native type | Models | Scope |
| --- | --- | --- |
| 0 | 2811, 2911 | Only the 2911 has a bounded expansion path. |
| 1 | 2960-24TT | Stock creation |
| 8 | PC-PT | Stock creation and separate IPv4 readback |
| 9 | Server-PT | Stock creation and a subset of service settings |
| 12 | 7960 | One stock creation on `bd99fcfd`, with PC, Switch and Vlan1. PoE and voice remain unqualified. |
| 16 | 3560-24PS, 3650-24PS | Separate native imports observed 27 and 29 ports respectively. |

The agent resolves the public alias `3650` to `3650-24PS` type 16.
The alias mapping was tested offline. The native trial used the exact pair.

Creation avoids the hardware factory because even a read-only lookup
reproduced a shutdown crash. The table cannot establish availability on
modified installations. Hardware changes require explicit power-cycle
consent and a newly created, owned, unlinked stock 2911. For HWIC-2T
requested at `0/0`, two imports of the same export verified restored power
and the addition of `Serial0/0/0` and `Serial0/0/1`. Card identity and
placement remain unobservable. The host waits for boot completion and
checks the full port inventories independently.

CP-SCALE requires NM-4A/S in slot `1` on three 2811 routers. This expansion
and serial DCE/DTE verification remain unavailable. The offline fixture
admits 191 of 314 device requests and both endpoint models for 191 of 219
links. These counts cannot establish deployment or performance. Keep V5
as the default. See `docs/engineering/v5-compatibility.md` in the repository
for each export's scope and the remaining model and workload gaps.

1. Protect the source manifest and independently recorded .pts SHA-256
   outside the mailbox. Inspect the registered On Demand module with all
   other third-party modules stopped. Ensure there is exactly one script.
   Export its source from Cisco's Script Engine editor to a separate file.
   Never substitute the original build input for that export. Never use
   Debug, Run File or edits in the session selected for controlled writes.
2. Compare the exported script against the assembly, allowing only CRLF to
   LF normalization. Start the registered agent in a fresh session. Record
   its session directory, build and version. An identity reply alone gives
   no integrity guarantee. The controller checks the external files before
   each write. A local process with the same privileges can defeat these
   checks. See ADR 001 in the agent deployment change brief.
3. Append the following arguments to the stdio command above, substituting
   trusted values and absolute paths. Recheck the selected target and
   operation ID, arguments and digest at every Cisco confirmation dialog.

```text
--operations --artifact <absolute-pts-path> --artifact-sha256 <trusted-sha256> --registered-source <absolute-editor-export> --session <fresh-32-hex-session>
```

4. Use `pt_lab_reconcile` before making changes. Confirm ownership, receipt
   and independent inventory after each change. For cleanup disconnect
   owned links first, then delete owned devices in reverse creation order.
   Treat accepted IOS lines separately from network convergence. A pending
   mutation blocks further writes. Never clear a journal to enable retries.

The separate-process benchmark `python -m scripts.benchmark_agent_scale`
uses the CP-SCALE inventory and compares individual observations to
`pt_agent_endpoints`. Its timings measure the simulator harness only.

## Trust and recovery

This deployment assumes trusted writers under `%LOCALAPPDATA%` on one
machine. The observed development profile had additional inherited permissions.
No ACLs are changed. Identity fields and digests help detect mismatches and
do not authenticate another local process. Keep secrets out of names and
arguments. A writable mailbox can contain misleading data or unauthorized
requests. A local approval protects mutations only within the typed module.

An operation uses a fresh ID, an increasing sequence number, a claim before
the first native action, and an exact request-bound receipt. Uncertain outcomes
remain unresolved. Use `pt_agent_settle` to check the same pending ID. Never
repeat a change based on a timeout. If the controller exits, preserve the
prior session directory and start a fresh session for read-only inspection.
Unresolved mutation journals prevent further changes. A matching topology
alone cannot prove that a particular command caused the result.

The proposed limits are one in-flight operation, 10,000 requests including
the handshake per session, 256 KiB per request and 1 MiB per reply. Retain
old sessions until the operator reconciles their state. The protocol does
not provide rollback of partial device effects or exactly-once execution.

## T2 — Build and read-only qualification

Treat the next steps as an operator procedure. The offline tests cannot establish
that a particular Packet Tracer build accepts the module. Allow 40 minutes on
the isolated target. Record actual minutes per phase. Use only the exact scope
authorized for the current attempt after local checks and independent review.

1. **Preflight, 5 minutes.** Use one Windows profile with a standard
   `C:\Users\<user>\AppData\Local` path, one Packet Tracer 9.0.1.0858 process
   and an empty unsaved workspace. Record the clean implementation SHA, build
   manifest, actual simulator version, authorized scope and initial inventory
   of loaded modules. If a legacy or unrelated third-party module is active,
   another controller is running or the workspace has existing devices, stop.
   Do not close an operator's lab or change ACLs to proceed.
2. **Authoring, 10 minutes.** Open the scripting interface under
   **Extensions → Scripting → New PT Script Module**. Use a blank template. Set the ID to `org.ciscomuejeje.agent` and the version to
   `1.1.0`. Select **On Demand** in this isolated profile.
   Import only the assembled `main.js` in the Script Engine tab. Keep that
   exact script ID. Record the actual privilege labels selected on General.
   Select the minimum for the window/version and user folder, local file I/O,
   and logical network inventory. Do not grant unrelated privileges. Use **Info → 6. Saving → Export** to create a
   new `.pts` and record its SHA-256. Add or start the saved module once in
   **Configure PT Script Modules**. Avoid starting a second editor copy.
3. **Identity and observation, 10 minutes.** Find one fresh `engine.json`
   under `%LOCALAPPDATA%\packet-tracer-mcp\agent\v1\<session>`. Require the
   manifest's ID, build, protocol, version and simulator version. Check the
   readback using the checkout-local interpreter with
   `scripts/build_agent.py --output dist/lab --verify-loaded <session-path>/loaded.txt`.
   Distinguish a missing readback from a byte mismatch. Read-only diagnostics
   can run without readback. A mismatch blocks mutations. For absent readback, require the controlled installation above. Run the
   normal MCP topology query through the pinned agent with no webview open.
   Expect a successful hello and an inventory of zero devices and zero links.
   Record the session and exact receipts. A reply alone does not demonstrate
   the claim was observable by the host *before* the native call. Keep that
   stronger property pending until a dedicated measurement demonstrates it.
4. **Idle, 10 minutes.** Observe heartbeat freshness and idle CPU against an
   unloaded baseline. Check UI responsiveness and continued access to the
   empty workspace. Polling starts at 100 ms. After a receipt is published,
   the requested delay drops to 12 ms and doubles on idle ticks up to 100 ms.
   Measure actual behavior before tuning. No mutation should be requested
   or confirmed during T2.
5. **Cleanup, 5 minutes.** Stop and remove only the module from this attempt,
   retain the exported artifact and evidence, and compare workspace and module
   inventory to the starting state. Observe `state: stopped` if published.
   A missing heartbeat alone cannot establish shutdown. Report any residue.

## T5 — Separate authorization for a bounded device creation

T2 does not grant this permission. Estimate 20 minutes for a stand-alone T5
attempt on the same qualified build, including cleanup. Before any mutation,
prove the checkout-local executable and package origin in the exact process,
with neither the retired namespace nor pytest loaded. Require verified external files, fresh identity, an empty disposable lab, one operator and permission
for both the chosen device and its typed removal.

1. Validate that the public path for typed creation and readback exists in
   the candidate. Stop if it is unavailable. Record the expected device name,
   model, type and coordinates before dispatch. Never substitute raw code.
2. Dispatch the single reviewed request. Confirm only the exact matching
   `lab.create` operation, arguments and ID in the simulator. **No** is the
   default and escape action. Approval expires at the original deadline.
   A missing prompt, a second prompt for that operation or a different
   target ends the attempt.
3. Keep the receipt and query inventory independently. Require exactly one
   matching device. A timeout, wrong identity, unknown result or partial
   change stops the run. Preserve the evidence and seek an operator decision.
   Never repeat a mutation on another transport.
4. Remove only the confirmed owned device within the authorized cleanup scope.
   Read the inventory again and require the original empty workspace. Record
   observed timing, cleanup and any outstanding requests. Report failures
   and continue authorized diagnosis without replaying an uncertain mutation.

## Native references and limits

The installed `help/default/` pages on the 9.0.1 target label the API **8.1.0**.
The following are documented interfaces, not observations of a running agent.

- `scriptModules.htm`, `scriptModules_scriptingInterface.htm`,
  `scriptModules_scriptEngine.htm` and `scriptModules_tips.htm` cover the
  standalone module type, privileges, lifecycle, timers and debug output.
- `IpcAPI/class_i_p_c.html` and `IpcAPI/class_app_window.html` cover
  `appWindow()`, `systemFileManager()`, `getVersion()`, `getUserFolder()`
  and `showMessageBox`. The native question uses icon 4, Yes 0x4000 and
  No 0x10000. The exact privilege labels, version suffix and folder layout
  require target confirmation. A redirected profile is unsupported.
- `IpcAPI/class_system_file_manager.html` documents directory and file
  existence, recursive directory creation, file listing, byte size, content
  reads and UTF-8 plain text writes. Atomic writes and crash durability
  remain unverified. The module never deletes requests.
- `IpcAPI/class_c_script_module.html` documents `getScriptCode(QString id)`.
  The binding of that interface through the optional `_ScriptModule` global,
  the mapping of filenames to script IDs and exact source preservation are
  uncertain. Never treat self-reported metadata as proof of publisher identity.

### T7 — Mail transport decision

Keep the two deployments separate. The agent can observe mail service flags only.
Its Python adapter rejects mail mutations, credential fields and executable payloads before the first mailbox write. The mailbox is for ordinary
topology data. A typed string field cannot recognize a password deliberately
supplied as a device label. Callers must keep credentials in the secret resolver.

S2-09 remains in force. The A7 and A9 checks in
`application/use_cases/apply_enterprise_services.py` require authenticated HTTP
and resolve every secret before effects. The existing SP3 host, authorization,
claim, recovery and evidence paths remain unchanged. Never forward a file
deployment to HTTP, even after a failed dispatch.

A first-party mail implementation still needs a separately qualified,
authenticated HTTP path with the same admission, privacy, execution and
evidence semantics. An agent-only install cannot configure, send or verify
mail. This blocks full mail cutover and retirement of legacy components.

## T8 — Offline performance and recovery rehearsal

Run `.venv/bin/python -m scripts.benchmark_agent --seed 20261226` from the
checkout. Replace the interpreter path on Windows. The default campaign runs
100,000 seeded schedules against the assembled JavaScript, with in-memory
files, simulated hardware, a virtual clock and simulated decisions. It checks
cleanup followed by duplicate publication, stale work after restart, a dropped
receipt followed by publication retry, expiration, denial and retained inputs.
Each schedule also spans one to three extra polls. An effect counter inside
the simulated workspace fails the command on any extra or missing creation.

For 0, 10 and 41 disconnected devices, the harness warms up with 20 topology
observations and reports nearest-rank p50, p95 and p99 over 1,000 samples per
size. The measured interval is one Node VM scheduler tick including synthetic
IPC and reply generation. It excludes real polling delay, controller time,
disk I/O, rendering and Cisco runtime costs. Record the build hash, Node
version, seed and host. Repeat timings under comparable load. These measurements
cannot qualify idle CPU, UI responsiveness, CP-SCALE or LIVE latency.

Before a real upgrade, rehearse in an isolated environment. Use the registered
operator path and separate authorization for each native exercise.

1. Stop new dispatch. Record the previous host, artifact and manifest hashes.
   Preserve every unsettled session before removing the old module.
2. Reconcile only with an exact matching receipt or a separate read-only
   observation. Record uncertainty in attribution. Do not clear a pending
   journal, replay a request or move it to another session to force progress.
3. Start the new pair in a clean session. Verify identity, script readback,
   fresh inventory and refusal of unresolved prior mutations.
4. On a failed upgrade, stop the new pair. Restore only the previous qualified
   first-party pair and repeat the read-only checks. Before a first release,
   disable LIVE and keep offline planning available. Record residue, elapsed
   minutes and unresolved work. Never install a legacy module to recover.

## Native operation references

Checked locally on 2026-12-26 against Cisco Packet Tracer 9.0.1, help/default/IpcAPI.
The reference reports Extensions API 8.1.0. These documented interfaces require
native validation in the target runtime. No code from PTBuilder was imported.

| Files in IpcAPI | Native surface relied on |
| --- | --- |
| class_i_p_c.html, class_app_window.html, class_workspace.html | network(), hardwareFactory(), appWindow(), getActiveWorkspace(), getLogicalWorkspace() |
| class_network.html | getDevice(name), getDeviceCount(), getDeviceAt(i), getLinkCount(), getLinkAt(i) |
| class_device.html | getName(), setName(name), getType(), getModel(), getXCoordinate(), getYCoordinate(), getPort(name), getPortCount(), getPortAt(i) |
| class_port.html, class_host_port.html | getOwnerDevice(), getName(), getLink(), getIpAddress(), getSubnetMask(), setDhcpClientFlag(bool), setIpSubnetMask(ip,ip), setDefaultGateway(ip), setDnsServerIp(ip) |
| class_cable.html, class_antenna.html | getPort1(), getPort2(), getPort() |
| class_logical_workspace.html | addDevice(DeviceType, string, double, double) returns a name. createLink(QString, string, QString, string, CONNECT_TYPES) returns bool. Use documented types 0 through 40 and creation codes 8100 through 8114. |
| class_hardware_factory.html, class_device_factory.html, class_device_descriptor.html | devices(), getDescriptor(type,model), getModel(), getType() |

The existing MCP topology and export tools establish display requirements for
port labels and antenna links. The first-party creation path uses the pairs
listed above and checks the live result after creation. The factory
references in the table are for the shutdown investigation only.

The initial operation set covers topology.observe, device.create, link.create,
endpoint.static and endpoint.dhcp. Each caller must validate arguments and check
one-use authorization before dispatch. Creation and configuration results report
the handler's completion, with final verification reserved for fresh observation.
Antenna links use null for both fields on the absent second endpoint. Require a null
getLink() return before connecting a port, and refuse mismatched port identities.
A partial native change may have occurred when an IPC method throws. No rollback
or automatic retry is attempted. These five handlers never change device power or
replace hardware.

## Additional bounded module and IOS capabilities

The extended registry also supplies module.observe, ios.query and
ios.hostname. None is qualified for production by these offline tests.

- class_device.html documents getRootModule(), getDescriptor(), getPower(),
  setPower(bool), addModule(string,ModuleType,string) and type IDs through 19.
  class_device_descriptor.html documents isModuleTypeSupported(type).
- class_device.html documents getSerialNumber() returning a string.
  class_logical_workspace.html lists removeDevice(QString) and
  deleteLink(QString, string) returning bool. class_link.html lists
  getConnectionType() returning CONNECT_TYPES. Lab creation checks device
  identity and compares two position observations. Inspect position.exact
  separately for placement. Only zero-port Power Distribution Device rows
  are excluded from the lab ledger. The full topology still reports them.
- class_module.html documents getSlotPath(), getModuleCount(), getModuleAt(i),
  getModuleType(), getSlotCount(), getSlotTypeAt(slot) and getDescriptor().
  class_hardware_factory.html and class_module_factory.html provide modules()
  and getDescriptor(type,model). class_module_descriptor.html supplies getType()
  and getModel(). These references describe Cisco's API. This build uses
  scalar inventory and a fixed request without factory or descriptor calls.
  Acknowledgement alone cannot establish a port change. Do not retry after
  a lost response, a boot timeout or a failed restoration of power.
- class_cisco_device.html documents getConsoleLine(), getIpcTerminalLine(),
  enterCommand(string,string), getHostName() and setHostName(string).
  class_terminal_line.html provides getPrompt(), getOwnerDevice(), getMode()
  and getCommandInput(). class_console_line.html provides getOutput().
  The IPC terminal on 9.0.1.0858 lacks getOutput(). A new 2911 and 2960-24TT
  both reported logout with an empty prompt and empty input. In an owned lab,
  inspect the two lines with pt_agent_ios_state. For a locally confirmed
  operation, require matching owners, empty inputs, completed boot, empty
  enable credentials and an idle IPC line. Accept the observed fresh logout
  state or a matching user or enable prompt. Use CiscoDevice.enterCommand
  with the explicit requested mode and check each result before continuing.
  Never answer a console question, supply a password or advance a pager.
  An unrecognized result or a failure after dispatch requires reconciliation.
  Use independent state reads before reporting behavior. Only registered
  query text is accepted and no console history is returned.
  The hostname operation issues the IOS hostname command followed by end.
  It checks getHostName(). This
  changes the device hostname and does not imply a saved startup configuration.
- Qualification must measure availability of those methods, terminal modes,
  pair representation, slot numbering, restoration and readback on the exact
  targeted build before relying on those effects.
