# SP-3 window and Java discovery

High risk, from clean `2b66ceede5065ed9945f90d0118408fa358b7ffd` on
`feature/server-pt-sp3-mail`. The maintainer authorized implementing the
Windows adapter and LIVE work including Java. These two private discovery
allocations investigate the inputs missing from the [A1 work order](server-pt-sp3-p0-a1.md).
They cannot spend A1, grant support, open Mail, access mailboxes, enter
credentials, send or fetch. Do not combine them or switch a product
execution's transport.

## Specs

1. **Ownership.** Bind process, exact creation ticks, executable, main
   handle, fresh session and empty document. Compare a baseline, a single
   named visibility edge and restoration. Reject a missing or second
   candidate, a reused process, a different device, handle or PID, and
   focus loss. Two separate unconfigured devices are distinct controls.
   The discovery provides candidates only. A1 still needs both challenge
   orders, account readback and independent fetch counters.
2. **Privacy.** Only inspect bounded structure on a newly attributed
   device window. No UI names, values, messages, raw trees, clipboard,
   screenshots, clicks or desktop searches. Refuse password controls
   and unknown privacy flags before descent. Compare only fixed, documented
   widget ID candidates. Never retain provider text or raw identifiers.
3. **Lifetime.** Bound client and supervisor time, check cancellation
   and focus throughout, verify helper exit. Exercise wrong owners, decoys,
   focus transitions, missing controls, provider faults, cancellation,
   timeout and cleanup offline. An uncertain result never authorizes
   another effect. Hide only an attributed dialog opened by this trial.
4. **Java.** Use a separate clean, blank lab. Require the dedicated PT
   process to own the documented loopback listener and no foreign peer.
   One Java session attempt, read-only public SDK calls, bounded close
   and independent process and connection checks. No external host,
   app registration, preference changes, listener, simulated traffic,
   account access or permission-dialog interaction. Refuse a changed
   endpoint, unsupported session or unobservable owner. A closed local
   connection cannot prove native subscription release.
5. **Evidence.** Bind the published source and tree, this order, exact
   tools and helpers, offline checks and independent review in each
   one-shot record. Preserve sanitized readings, timing, failures, lock,
   cleanup, normal retirement and final process census. No product claim
   follows. Stop and report after a second failed attempt.

## Tasks

1. Specs 1–3. Build and exercise the private Windows structure adapter.
2. Specs 4–5. Exercise the Java helper offline and check native prerequisites.
3. Specs 1–5. Review the measured tools and run eligible probes one at a time.

## Log

The user authorized LIVE deployment and parallel Java development on
25 December 2026. Keep the host idle during each native run. Each requires
a clean, fresh, owned Packet Tracer 9.0.1.0858 blank session on Windows
with no other PT instance. Require the existing production-process
isolation checks, campaign lock and durable launch reservation before
effects. No pytest in the mutating process. Confirm Realtime, authenticated
HTTP polling and the empty baseline before observation. Restore and verify
twice while the session is alive, then retire normally. Never force PT
exit or dismiss an unexpected prompt.

| Scope | Allowed effects | Expected | Hard limit | Protected cleanup |
| --- | --- | --- | --- | --- |
| SP3-DISCOVERY-01 | Authenticated HTTP setup of SP3A and SP3B, two isolated PC-PTs without links, accounts or configuration. Show and hide each named dialog once, inspect structure locally, remove owned PCs. | 4–10 min | 900 s | 240 s |
| SP3-JAVA-01 | No topology change. HTTP only for lifecycle observations. One separate local SDK observation of the owned blank session if ownership and safe close can be demonstrated. | 4–10 min | 900 s | 240 s |

Each diagnostic observation has 180 seconds maximum inside its allocation.
The Windows helper has 10 seconds of observation and an outer 35-second
deadline. Preserve the reserve. Stop if the scope, binding, budget, review
or control state no longer matches. Retirement after a negative observation
is permitted only with positive ownership and cleanup evidence.

### Observation boundary

The installed Cisco 9.0.1 reference under `help/default/IpcAPI` documents
`AppWindow.getDialogManager`, `DialogManager.getDialog` by device name,
`getFocusedDialogName`, `DeviceDialog.hasDesktop` and `setVisible`.
`class_device_dialog.html` lines 403 and 433 name `EmailBtn` and
`EmailLbl` as widget controls. Treat them only as candidate IDs. No
automatic Desktop selection, app invocation, message content or receipt
claim follows from a button count.

The launch census distinguishes the document and extension log. Windows
can report either as the main window. Keep both handles fixed. On an
owned named show expect exactly one additional visible window on the
same PID. Require agreement with IPC focus and the foreground window
before walking its tree. Bound each level to 64 children, the total to
192 nodes and depth to nine. Check privacy before inspecting IDs.
The worker returns fixed counts and one transient handle to the supervisor.
The recorded summary excludes the handle. A unique candidate still needs
a separately demonstrated inbox path. No arbitrary target or query enters
the registered tool.

The Java probe uses the installed 9.0.0.0 framework's
`PacketTracerSessionFactoryImpl.openSession`, `IPCFactory`,
`AppWindow.getSessionId`, `IPCManager.getListeningPort` and
`DialogManager.getFocusedDialogName` on the owned host only. The
supervisor checks both loopback endpoints before authorizing reads on
the private pipe. The helper may report only fixed stage codes. Exact
version and an empty focus string are hypotheses. A mismatch proves
neither failure of the protocol nor absence of a browser. A local SDK
count and a closed socket cannot demonstrate native listener removal.
No credentials or reused app identity are permitted. This allocation
does not create a Java transport for the product.

The tracked sources in `scripts/sp3/` require the private launch gate.
Run only the offline checks independently. `tests/test_sp3_window_probe.py`
exercises the supervisor. Run `tests/fixtures/sp3/OwnedViewCheck.ps1`
from the checkout root in a fresh Windows PowerShell STA process with an
outer deadline. It builds its own hidden controls and uses an MTA worker.
Compile `tests/fixtures/sp3/ProbeTest.java` with `BlankProbe.java` and
the installed Cisco SDK on JDK 17. The test injects a session factory.
The sole standalone factory check is `BlankProbe --offline`. A synthetic
success does not issue a native release.
