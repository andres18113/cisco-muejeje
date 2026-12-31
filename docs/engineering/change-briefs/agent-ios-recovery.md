# First-party IOS recovery and integration

Risk L. Start b89ffc3 on feature/first-party-pts in cisco-muejeje-pts,
base cisco/main 3656667. Target Windows Packet Tracer 9.0.1.0858.
Only the approved disposable CM-LAB session and matching dialogs are in scope.
Keep V5 registered and stopped in that instance. Leave other labs, credentials,
permissions and sealed records untouched. No publication.

## Specs

1. Reproduce independent terminal states from the prior native trial.
   Recover autonomous typed IOS on session-owned fresh devices. Validate
   roles, ports, input, prompts, mode transitions and results. Refuse foreign
   ownership, pending input, authentication, pager and ambiguous results.
   Generate failure cases at each command. Never replay a possible effect.
2. Verify W1–W9 on the optimized public driver with controlled installation,
   exact build and separate readback. Record refusals, timing and cleanup.
3. Integrate first-party operation through Cisco-MCP without a V5 fallback.
   Test startup, isolation, and compatibility against accepted workloads.
4. Track CP-LIVE, CP-SCALE, voice, printers and Server-PT by actual evidence.
   Retain the deployment brief's version gates. Require measured parity,
   recovery and independent installation before default replacement.

5. Scope the lab ledger to one engine and active file, network, workspace and
   canvas. Keep validated scalar identities, specs and device serials only.
   Reacquire live objects per operation. Revoke every test wrapper between
   calls and invalidate endpoints at link changes. Require zero stale reads.
6. Reject unavailable, nil, malformed, duplicate or changed object identities.
   Preserve session, model, placement, owner, endpoint, cable and authorization
   checks. Generate substitutions for each class. Failure before dispatch
   must produce zero effects. Uncertain changes quarantine the ledger without
   replay. Preserve the full successful create, connect, disconnect, delete
   and managed power lifecycle with new wrappers.
7. Require clean process exit independently of operation success. Retain
   the launch handle and process start time. Record the build, one owned
   PC creation and readback, stopped heartbeat, unloading, discard and
   normal exit. Require exit code zero and no matching application error,
   crash report or new dump for that process. A hang, forced termination
   or missing exit observation cannot pass. Repeat with a fresh authorized
   instance before qualifying shutdown. A clean diagnostic alone cannot
   qualify the installed module.

## Tasks

| Task | Specs | Commit |
| --- | --- | --- |
| 1.1.0 terminal recovery, qualification and cleanup | 1, 2 | Pending |
| 1.2.0 opt-in integration and workload regressions | 3, 4 | Pending |
| 2.0.0 replacement decision | 1–4 | Pending |
| Diagnose wrapper lifetime and replace the lab ledger | 5, 6 | 242a50cc |
| Isolate the exit failure and qualify a clean shutdown | 7 | d6fee0ab and a242f917 |

## Log

The operator requested stable autonomous enterprise configuration. The previous
candidate demanded simultaneous privileged prompts on two lines and refused
both native targets. Compare supported Cisco interfaces and the legacy host
path, keeping legacy code and artifacts out of the agent.

The legacy Python driver uses Device.getCommandLine and separate reads.
Its configureIosDevice implementation is absent. The installed CiscoDevice
reference documents separate IPC and console accessors and enterCommand with
an explicit starting mode. The approved IPC recovery uses that mode only
on an owned device with empty enable credentials, no pending input and an
individual native confirmation. It never answers a login or setup dialog.

Initial regression failed on b89ffc3. Independent review reproduced a pager
behind syslog, mode drift and status zero with authentication prompts.
Extended the fault cases and refreshed the IPC line between commands.
Only fixed queries enter the command path. Command acceptance must remain
separate from observed state or traffic.
On 69b3ccb the controller verified empty inventory and two new devices.
Read-only ios.state failed before configuration. The controller ended with
both devices still in the disposable workspace. After stopping and removing
the agent, a separate on-demand inspector measured the IPC mode as logout,
empty input and empty prompt, matching owner and no getOutput function.
Both devices had finished booting and had empty enable credentials. The
2911 console was at setup. The 2960 console was logged out. Removed the
inspector and discarded the unsaved lab. Reproduced the missing accessor
in the harness. Use the documented command result for IPC output.

### Running the integrated controller

Use the checkout's installed `pt-mcp` command or its Python module equivalent.
Configure the MCP client for stdio with a separate process for each fresh
session. The controller reads `LOCALAPPDATA` from its environment. Under WSL
set it to the absolute Linux mount path of the Windows user's local app data.

```text
pt-mcp agent --manifest dist/ios/manifest.json
python -m packet_tracer_mcp agent --manifest dist/ios/manifest.json
```

Select one command. The default agent surface provides device and template
catalogs, model details, plan estimation, generation, validation, automatic
plan repair and explanation alongside inventory, status and settlement. These
eight planning tools operate offline and retain their existing MCP schemas.
Plan repair changes only the returned plan. Start with `pt_list_devices`,
`pt_list_templates`, `pt_get_device_details`, `pt_plan_topology` and
`pt_validate_plan`. Planning success grants no deployment authority.

For an authorized disposable lab follow the controlled installation procedure
in `EXTENSION/agent/README.md`. Supply all of these additional arguments at
startup with paths and digests obtained from the selected installation.

```text
--operations --artifact <absolute-pts-path> --artifact-sha256 <independent-sha256> --registered-source <absolute-editor-export> --session <fresh-32-hex-session>
```

Registration exposes the typed operations. It does not prove a live session
or validate the artifact bytes. Per-mutation checks still enforce the
installation, process and session bindings. Use `pt_agent_status` to inspect
the selected session. A pending operation must be settled before another
request. Never restart a controller to replay an uncertain mutation.

The explicit agent route has no raw execution, HTTP bridge, automatic plan
deployment or enterprise reference orchestration. `pt-mcp` without the agent
subcommand continues to select the original enterprise server. The standalone
`python -m packet_tracer_mcp.agent_server` retains its narrower agent surface.

### Baseline evidence

The original console and module entry paths failed all three new integration
tests. AST comparison at b89ffc3 confirmed identical function bodies for
all 64 named handlers, with eight moved into the shared offline adapter.

Independent review reproduced a foreign-session handshake and false MATCH for
missing or duplicate ports. Added pre-claim session pinning and checked port
existence and multiplicity on both ends. Regression coverage includes all
eight CP-LIVE projections, 314 devices, 219 cable pairs, 132 endpoint targets,
69 phones and eight printers in the final synthetic CP-SCALE workload.
A separate Server-PT fixture covers listener flags. No native traffic claim.

The first trial process 43244 raised a Cisco crash dialog after exit. Its
local dump reports an execute access violation outside the loaded module
ranges. A previous dump for 40696 has the same broad classification. The
metadata does not establish a common fault or an agent cause. No dumps or
application logs are included in the release kit.

On 4b61759, a clean 2911 and 2960-24TT reported the expected idle IPC
state. The first command returned an object with first equal to zero and a
string second. The 2911 entered (config-if)#, with native mode intG. The
operation remains UNKNOWN. A separate read-only inspector after controlled
shutdown observed 0.0.0.0. No replay. Discarded the unsaved workspace after
removing both test registrations. The process raised an exit crash again.
The second local dump also shows an execute access violation outside listed
modules. Test the matching port family and refuse mismatches.

### W9 discarded laboratory disposition

Extend spec 2 for a confirmed discarded disposable lab. Preserve every
original file, retain UNKNOWN and forbid replay. Permit future work only
with an explicit operator disposition bound to a stopped engine, exact
terminal UNKNOWN receipt, known installation pin, and later successful
ownership observation of the same CM-LAB target. Reject outstanding inputs,
malformed evidence, substitutions, other labs and unconfirmed disposal.
This assertion about disposal cannot prove an effect absent or repair a
production topology. Test tampering and omissions before recording a decision.

### Native sequence regression and independent port checks

Start bc20c4a, risk L. The first successful four-device trial exposed a stale
IPC prompt after setHostName. Reproduce it in the existing Node harness.
Use typed hostname input with the documented global command path and end.
Require current ownership, empty input, matching new hostname and exact modes
at both transitions. A failure after entry stays uncertain. Test another IOS
action on the same device immediately after rename. Add automatic same-session
readback for router address and administrative switch access/trunk settings.
Leave operational state and forwarding to separate queries.

### Integration regression and controlled qualification

At 365bba2 extend the CP-LIVE checks through a real stdio client and a
temporary mailbox using the existing synthetic Cisco network fixture.
Require plan binding before publication, exact receipt order, a final
four-target page after the first 128 and detection of one wrong gateway
on that last page. The unchanged empty network control failed all three
cases. Also cover the observed split between console and no-history IPC
lines on a renamed device. These are offline guards for specs 3 and 4.

### Local qualification and hold

The local package is Cisco-Muejeje-1.1.0-lab.zip, SHA-256
aab95cd82a9e735e6cab3e3ac848da8f4c196d9448c326a3ff4b65bcddaecf4c.
All 162 listed checksums matched on fresh extraction. A new editable
installation started through stdio, listed 11 read-only and planning
tools and successfully planned, validated, repaired and explained the
four-device single-LAN case. References to evidence paths below are
relative to this private package. No simulator binary is tracked by Git.


**Disposition. Controlled laboratory candidate only. Do not replace the enterprise backend.**
Windows Packet Tracer 9.0.1.0858, 27 December 2026. Local private evaluation.
The WSL controller used the public FastMCP handlers and the Windows file
mailbox. The lab required one matching Cisco prompt per write or IOS query.

#### Reproduce the selection

- Source and controller commit 365bba2a0b8d823f4487be5716354bd87905013f.
  The 7d5d664 test follow-up leaves runtime files identical.
- Build 6c5581fb10660d5afebd9cf507a72e4c0ba62bf481d9302ba799578bc782148b
- Normalized main.js SHA-256 fe8a47bdd2d7c7162e31d702cc14a13d78022dc6b1089fcbb1e2a834862c6504
- Cisco export SHA-256 01bf67659a14e735fc76baddc8c6a55ba53dd57504152473222db421570cd738

Cisco's editor exported the single registered script. Its bytes matched the
reviewed assembly after CRLF normalization, including after a fresh install
of the saved artifact. The installer did not change permissions. V5 remained
registered. It auto-started before being stopped in each disposable instance.
The new agent operated with V5 stopped. This does not establish behavior on
a profile where V5 was never installed. The isolated controller was installed
without the legacy bridges or PTBuilder generator.

A module can lie about its identity. There is no independent runtime attestation.
The editor comparison checks stored code only. The exact external file pin,
fresh session and per-operation confirmation require trusted local files,
an operator-controlled editor and a protected installation. The project ADR
explains the remaining trust assumptions. Do not use secrets here.

#### Controlled native trial

The new build produced 126 consecutive COMPLETED receipts with unique operation
IDs, including handshake, observation, changes and cleanup. The controller
ledger and per-operation observations are in evidence/ios2-results.json.
The script returned to stopped with no outstanding request or marker.

| Stage | Direct evidence | Boundary |
| --- | --- | --- |
| W1 | Created and removed a 2911, 2960-24TT, PC-PT and Server-PT | Cisco offset the reported positions. No exact layout claim. |
| W2 | Connected and disconnected two links with endpoint readback | No server link or cross-site path tested. |
| W3–W5 | Renamed a fresh router and an active switch, continued configuration, read both privileged prompts, verified 192.0.2.1/24 and up/up on GigabitEthernet0/0 | No arbitrary CLI, authentication or console takeover. |
| W6 | VLAN 20 on Fa0/1, 802.1Q trunk on Gig0/1, VLANs 1 and 20 in the forwarding list, static route 198.51.100.0/24 via 192.0.2.2 | No routed packet delivery or dynamic protocol claim. |
| W7 | PC and server addresses, masks, gateway and resolver matched repeated readback | Printer, phone, IoT and DHCP lease behavior remain unqualified on Windows. |
| W8 | DNS transitioned from disabled to enabled. HTTP, HTTPS, SMTP and POP3 reported enabled. | No DNS transaction, web fetch, mail login or delivery. |
| W9 | Verified reverse cleanup, final empty lab and no pending mutations | Native inventory retained only an internal portless Power Distribution Device. Shutdown stability remains open. |

IOS command receipts record acceptance. Independent state reads establish
port settings. Separate show-command observations establish the recorded CLI
conditions. A show command's own verified flag remains false by design.
No command was reissued to resolve uncertainty.

#### Performance and integration

Ten alternating Windows pairs compared individual FastMCP endpoint reads with
a single typed page. Both targets matched for all 30 calls. Median elapsed
time decreased from 875.65 to 544.075 ms, 37.9 percent, with ten wins.
The production controller uses Python and the native module uses JavaScript.
The improvement comes from fewer IPC round trips. Neither baseline uses V5.

The separate offline benchmark simulated 113 endpoints over five paired
sweeps at a 100 ms engine tick. Median time was 11380.96 ms separately
and 97.63 ms in one page, with equal results. No native CP-SCALE timing or
write-speed improvement follows from that experiment. The 100,000 seeded
fault cases also ran in simulation. See evidence for raw aggregate measurements.

The explicit Cisco-MCP agent route exposes eight shared planning functions.
Synthetic CP-LIVE projections and CP-SCALE readback cover 314 devices, 219
links, 132 endpoints split 128 + 4, 69 phones and eight printers. The
gateway-drift control changed the last page and was detected. This is
inventory comparison only. Full autonomous enterprise construction, enterprise
DHCP and relay, Voice registration, printer behavior, IoT association,
Server-PT traffic, mail credentials and complete tool equivalence remain open.
Existing topology mutation and production cutover are outside this release.

Linux verification included 11,721 passed, 42 skipped and 15 warnings.
The documentation build succeeded with existing link warnings. Three parity
tests passed again after stronger pre-publication assertions. The base was
cisco/main 3656667. Clean delivery lint and formatting passed.

#### Shutdown investigation

These are separate new, empty, unsaved Windows processes. V5 automatically
loaded before being stopped. Its registration stayed intact. Temporary
Muejeje registrations were stopped and removed before exit. The controls
changed no existing labs, privileges, registry or credentials.

| Process | Activity | Shutdown evidence |
| --- | --- | --- |
| 20860 | Earlier build, four devices, verified cleanup | Event 3901 and local dump, 0xc0000374 at ntdll.dll+0x112f75 |
| 36116 | This build, authoring and four devices, 126 receipts | Exit 0xc0000005, Cisco dump, execute outside listed module ranges |
| 3204 | Blank control, no new module | Exit 0 |
| 28072 | Installed this exact export, no editor, handshake and empty read | Exit 0 |
| 11824 | Installed exact export, editor readback, one router, 24 receipts, empty lab | Exit 0xc0000374, event 3905 and local dump at ntdll.dll+0x112f75 |
| 37748 | Installed exact export, editor readback, handshake and empty read | Exit 0 |

The installation-only router test configured 192.0.2.1/24, changed the
hostname, submitted another interface command and observed a ready privileged
prompt with the new name. It then deleted the router and verified cleanup.
The read-only controls each returned an empty topology. The difference between
a normal controller exit and a failing Packet Tracer exit matters. A clean
mailbox or lack of a visible crash dialog cannot prove clean simulator exit.

The metadata distinguishes heap corruption from an execute access violation.
The [Microsoft crash troubleshooting guide](https://learn.microsoft.com/en-us/troubleshoot/windows-server/performance/troubleshoot-application-service-crashing-behavior)
explains why the module reporting corruption may be different from the code
that caused it. No stack or application memory was inspected. Local dumps
and Windows logs are excluded. No single operation or module is established
as the cause. Windows denied access to the protected WER archive contents.
The evidence comes from Application events, process status and dump metadata.

Keep changes disabled outside the authorized lab. Before promotion, compare
disposable native UI creation and deletion with typed W1-only creation and
deletion under the same shutdown procedure. Separate device lifecycle from
IOS and modified-document disposal, and run on a clean profile with no V5
startup. Preserve crash records, require repeated clean process exits and
rerun the end-to-end workload. A full production release additionally needs
the missing W10 capabilities, reviewed permissions, distribution clearance
and trusted release provenance.

#### Identity-only lab investigation

Risk L, cisco-muejeje-pts, feature/first-party-pts, clean a3930a8,
base cisco/main 3656667. The operator approved replacing native references
with validated identities and fresh queries. Limit this increment to lab
ownership and the corresponding offline fixtures. Preserve the native
confirmation, hardware preflight, operation schemas and evidence contract.
No new permission, profile, V5 registration or production changes.

A prior typed PC creation in disposable process 35168 reproduced the 24-frame
heap failure after stop and discard. Native PC placement plus one topology
read in 47536 closed normally. Neither result proves a dangling reference.
The old ledger retains IPC wrappers and consults saved ports after unlink.
Revocation and replacement faults test that design directly. The registry
is instantiated per agent start. Do not invent a Cisco generation property.

The [V5.2 helper](https://github.com/Mats2208/MCP-Packet-Tracer/blob/5bb63bcfdbcd2b27c17228f4dab4d2a0dd75bba8/EXTENSION/script-engine/main.js#L249-L264),
[later core](https://github.com/Mats2208/MCP-Packet-Tracer/blob/9c4c00c97fa284bc105a73044d51060eb914f881/EXTENSION/script-engine/core.js#L29-L40)
and [psampir bridge](https://github.com/psampir/packet-tracer-mcp/blob/855640f632a264fbb2cc0d551b835924542cf4c0/bridge/bridge.js#L825-L852)
use local device lookups during creation. These paths omit the descriptor
preflight and persistent ownership checks used here. The historical V5.2
artifact hash matched the local file. The public source does not establish
binary equivalence or a clean exit under the same conditions. Preserve
descriptor validation for this comparison. Do not repeat a creation on a
missing readback.

[Cisco's Script Engine guide](https://tutorials.ptnetacad.net/help/default/scriptModules_scriptEngine.htm)
distinguishes IPC interfaces from detached data. Installed help documents
AppWindow.getSessionId, Network.getDevice and Device.getSerialNumber.
The UUID getter remains a runtime dependency. Accept only nonzero braced hex
strings and refuse unavailable identities. No serial or name alone is authority.

The original ledger failed on revoked wrappers. Fresh lookup passed the
offline creation, managed backend, deletion, reuse and link cases. Bounded
review reproduced replacement during availability checking and cross-link
reuse of a port UUID. Added regression cases on both ends and revalidated
bound ports after the inventory check, before dispatch. Both now pass.
The live comparison requires an independently exported candidate, stopped
V5, a new unsaved instance and the same single PC operation and readbacks
as 35168. Verify process exit separately from operation success.

#### Identity-only shutdown and Orca review

The independent import of the 242a50cc candidate passed the operation
checks in disposable PID 47256 on 27 December. Its stopped heartbeat
preceded module removal and discard. Windows reported heap corruption at
17:11:54 UTC, then exit code -1073740940. All 24 exception frames matched
the earlier PC-only crash. Keep this candidate out of distribution.

On 29 December two Codex reviewers, Claude Opus 5.6 High and a Grok
call-site check examined the exported sources. A separate WSL Codex
review covered integration. The simulated UUID counts depend on startup
order. On the identical rename fixture, creation after observation made
44 UUID reads in 142 calls. Direct creation made 57 in 172 calls. Both
made one descriptor lookup and two serial reads. Five GC runs retained
zero simulated registry wrappers. These observations do not isolate a
native cause.

Use the matched empty-workspace controls first. Keep file checks, timer,
dialog, V5 stop and exit sequence identical. Only the second arm resolves
the PC descriptor and reads its type and model. Both require zero devices
and links before and after. The contrast tests the group of factory calls.
Separate acquisition from getters if the outcomes differ. Preserve the
production validation and never replay a possible creation. Stop on
foreign state, missing custody or an ambiguous prior effect. Keep each
failure record and require a fresh grant before the next process.

#### SP-5 integration and native shutdown

Risk L. Integrate 79594567 on accepted 6373dac3 in feature/first-party-pts-sp5.
Keep SP-5 composition and boundary checks, all eight offline planning tools
on the explicit agent route, and the enterprise default. Require one submission
per classic deployment on both transports even when readback lags. Keep
purged requests uncertain and preserve heartbeat and atomic reply checks.
Run affected regressions and distribution checks. Use the paired empty probes
and criterion 7 above before qualifying any write. Preserve V5 and existing
sessions, withhold release and default replacement. Recover by discarding
only the identified disposable document and temporary registration. Stop
on lost custody, unexpected prompts or ambiguous effects.

#### Native descriptor isolation on 9.0.1.0858

On 29 December, independent review covered the pinned empty probes, four
identical permissions (Application, File Operations, Get Network Info and
Miscellaneous UI), export and registration, V5 startup, disposal and exit.
Orca participants were Windows Codex A and B, Claude Opus 5.6 High and Grok.
Require an empty bridge, a single owned simulator and its exact progress
helper, two retained handles, stopped V5, On Demand registration, stored
source readback and inventory restoration. Check Application errors and
dumps after process exit and again after 60 seconds. An early supervisor
mistook the progress helper for a second simulator. Another detected an
incomplete module ID before launch. Both were excluded. The operator now
reads the editor fields by automation ID and waits for the exact helper.

With controller integration aba31760 and unchanged external probes from
the identity investigation, the empty baseline in PID 28088 reported PASS
and exited 0 with no observed fault. The descriptor arm in PID 39452 also
reported PASS, then raised the native crash dialog and exited 0xC0000005
with a local diagnostic dump. Both helpers exited 0. Neither script created
a device, queried device UUID or serial, or used the mailbox. This is not
the earlier heap error code. Separate factory acquisition from descriptor
reads. Keep type and model preflight before dispatch and fresh device
validation after creation. Verify any mitigation on the installed agent.

The acquisition-only arm (45488) also produced PASS then 0xC0000005.
Requesting the device factory without any descriptor (17984) produced
PASS then event 4357, 0xC0000374 at ntdll.dll+0x112f75. Continuous
process sampling failed during the crash after inventory restoration.
Both retained handles reported the failure. This implicates the factory
path without establishing the precise IPC object or destructor.

For this opt-in lab build restrict device admission to the four previously
observed W1 type/model pairs on 9.0.1.0858. Check all mismatches and unknown
versions before entry, preserve the live ownership, model, identity and
placement checks, and never fall back to a different type. The static list
cannot establish availability on modified installations. Use only the known
stock lab. Refuse module installation before any hardware access. The
enterprise backend is unchanged. Claude Opus 5.6 High reviewed the bounded
catalog and required explicit refusal for module installation. Require
independent import and repeated clean exit before claiming a mitigation.

#### Controlled installation on Windows

The first independent import passed source checks. The WSL controller
observed a future heartbeat after three reads. No write was sent. Both
observers recorded zero and no fault was observed. Keep the freshness
rule and run the controller on the same Windows clock as the module.
On Windows Python 3.13, lstat and fstat returned the same creation and
modification times but different ctime for the same file. Compare creation
time across these APIs on Windows when available. Compare full metadata,
including each API's ctime, before and after the read within that API.
Preserve all identity, link, path and digest checks. Exercise both
stable timestamps and changes during verification before lab use.

#### Native verification on 29 December 2026

The official editor exported the On Demand 1.1.0 module from d6fee0ab.
Controller a242f917 used the same JavaScript and an isolated Windows
editable installation. All 758 files under src, scripts and EXTENSION/agent
matched the WSL checkout. The Windows regression failed on the old
installation check and passed with the fix. Each new import checked the
artifact, metadata and stored main.js against the assembled source with
only CRLF normalization. Granted Application, File Operations, Get Network
Info and Change Network Info. V5 started as usual and was stopped only
in each disposable process.

| Process | Work | Receipts | Exit and helper | Delayed fault check |
| --- | --- | --- | --- | --- |
| 23760 | Original PC case | 12/12 | 0 and 0 | Clear at 68 s |
| 2020 | Fresh repeat | 12/12 | 0 and 0 | Clear at 68 s |
| 55308 | Four stock models | 60/60 | 0 and 0 | Clear at 68 s |

Both original runs created CM-LAB-PC1 once at sequence 7. The requested
coordinates were (320, 120) and the observed coordinates (297, 102).
Each final topology contained one PC and zero links. Input then closed
without deleting the PC, as in the reproducer. The workload created all
four models, connected the PC and switch, set static addresses on the PC
and server and compared both endpoints with a separate batch observation.
It disconnected and deleted the four owned devices. The lab was empty.
The last two network observations contained only Cisco's portless type 45
power device, unchanged since switch creation, and zero links.

For each run the supervisor checked the stopped heartbeat, empty queues, removal of the
temporary registration, original inventory, discard and ordinary close.
Both observers retained the same process and recorded zero. The delayed
checks covered the Application log and local dump locations. These results
qualify the original shutdown case and the listed workload on this host.
They do not isolate a Cisco destructor, establish startup without V5,
qualify all IOS or scale scenarios, or authorize a release or default switch.

Separate authoring sessions 36708 and 54972 produced byte-identical
26,970-byte files, identical permission lists and identical authored
source readback. All three qualifying runs used new processes to import
the original file. Reproducibility applies to these exports with this
installed editor. Keep binary and diagnostic evidence private.

- Artifact SHA-256 `1f0c4902aaf1ce3a4588d196dfffe7b80499dd3f05a1bd541abf0b2408cc2c35`
- Assembled source SHA-256 `0478e00ad07aed90875d95502b3b708fe7fbb220292cafb97b6957f1bfacb83f`
- Build `19d6b4e59da9ba2f0a2ae0dcac01c8c3528e51737bca887bc886913507a821f4`
