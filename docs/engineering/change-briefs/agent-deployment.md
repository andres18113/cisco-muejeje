# Independent agent qualification and write support

Risk L. Start at 34e6a23 on feature/first-party-pts, dedicated cisco-muejeje-pts
checkout, verified base cisco/main 3656667. Extend the first-party candidate
on Windows Packet Tracer 9.0.1.0858. Preserve the current API, existing labs,
credentials, legacy configuration and immutable evidence. Work only in an
owned blank lab. No publication or default cutover.

## Specs

1. Independently build and exercise the public read path from declared files.
   Verify V5 absence in the actual running instance separately from the offline
   test. Never equate a closed window with an unloaded module.
2. Resolve the third feasibility check (exact loaded code). Test vendor support
   and wrong build, missing evidence, substitution and stale operation cases.
   Record the integrity decision below. No self-assertion grants write authority.
3. A mutation needs verified prerequisites, a fixed typed program, explicit
   local approval, session ownership and a unique operation. Require a fresh
   observation for verification. A partial or uncertain effect blocks replay.
4. W1–W4 target a single laboratory. Delete only exclusively owned, unchanged
   objects in the same session. Refuse collisions, connected device deletion,
   replacements, wrong endpoints and unobserved target ports.
5. W5–W8 use closed, validated commands and service operations. Test invalid
   input, unsupported models and partial execution. Do not send passwords on
   disk or add raw command or source execution.
6. W9 retains uncertainty across restarts, reconciles without mutation,
   and never treats a lost receipt as permission to repeat.
7. W10 records evidence separately by workload. Compare identical CP-SCALE
   inputs and outputs before claiming a speedup. Include transport and end-to-end
   costs separately, report sample counts and reject any parity loss.
8. Ship an installable candidate only with verified build inputs and explicit
   evidence for its claims. Release requires native qualification, recovery,
   removal and repeatable installation independent of legacy state.

### Version and release boundaries

| Version | Acceptance before advancing |
| --- | --- |
| 1.0.0 Read only | A fresh controller and a known artifact complete a public query with V5 stopped. Retain runtime-integrity limitations. |
| 1.1.0 Controlled Write | W1–W9 slices in a disposable blank lab. Bind the external artifact, session and source. Local approval, verified changes and cleanup must run natively before deployment. |
| 1.2.0 Integration | Reuse qualified Muejeje planning, policy and evidence paths. Compare accepted workflows, service gates and CP-SCALE results with the existing backend. |
| 2.0.0 Full Replacement | W10 parity across the qualified scope, independent clean-profile installation, recovery drills, performance acceptance, rollback and support. Retire earlier routes only after every required contract passes. |

### ADR 001 — Establishing trust in Packet Tracer code

Decision for this delivery. Treat automatic runtime attestation as unavailable.
An untrusted module can echo any identifier, hash, source or status. The
read-only client uses identity for compatibility. A controlled lab installation
needs external evidence from a trusted operator, on top of per-operation approval
and lab ownership. A policy requiring proof of executing bytes must reject the
installation. The controlled path cannot provide that guarantee.

The third check concerns whether the module can return **its own exact source**.
Cisco's installed reference at help/default for 9.0.1.0858 identifies the API
as 8.1.0. IpcAPI/class_c_script_module.html documents getScriptCode(QString)
at lines 260–281 and hasScript at 329–350. It gives no documented JavaScript
binding for the current CScriptModule. getScript applies translations.
IpcAPI/class_ipc_manager.html lines 515–530 return CepInstance for
thisInstance. No documented API examined verifies current executable memory,
the full set of executed scripts or a signature on the running instance.

At commit 69c4a23, the 1.0.0 module ran while MCP-BUILDER was stopped.
In Cisco's own Debug dialog, the three property types for getScriptCode,
hasScript and getScript on the current module object were undefined. Calling
getScriptCode on our own main.js reported a non-callable member.
thisInstance was denied for lack of IPC privilege. No extra privileges were
granted to this build. The result is scoped to this binding and privilege set.
Even a successful alternative binding would return stored text.
scriptModules_scriptEngine.htm lines 12–15 and
scriptModules_scriptingInterface.htm lines 72, 88 and 116 distinguish stored
files, startup evaluation and further execution from Run File or Debug.
Never open a debug console in a write session.

| Control | Guarantee under the stated assumptions | Limit or refusal |
| --- | --- | --- |
| Self-reported build, protocol, capabilities and live challenge | Detects accidental incompatibility and stale requests from a cooperative peer | Can be forged. Never establishes origin or grants write permission. |
| External artifact SHA-256 | A separately trusted expected digest identifies the exact opaque .pts bytes checked before installation and before each change | Hashing an arbitrary file and accepting that same digest as trusted is circular. Does not bind the loaded module to that path. Reject substitution, redirection, missing or changed input. |
| Controlled installation | Operator observes a fresh process, approved single file, required privileges only, an empty disposable workspace and one new session. Export main.js with Cisco's editor and compare against independently built source. | Requires a trusted operator and host. A manual record cannot rule out later runtime edits. Close the editor and forbid additional scripts, Run File, Debug and session changes. Prefer a clean profile. |
| Independent source comparison | An editor export with only CRLF changed to LF can establish equivalent stored text for the one reviewed file. Separately record the original raw hash. | Does not prove byte equality when normalized. Never synthesize loaded.txt. A mismatch beyond newline policy refuses the candidate. |
| Environment protection | A dedicated standard user, controlled install path, protected release pins, a private local mailbox and an isolated desktop reduce unauthorized changes | Another process with equivalent rights, an administrator or a compromised simulator can forge observations or change code. No ACL changes made. Single-user convenience does not protect the mailbox. |
| Vendor signing | May bind publisher to an artifact when the target verifies it and trust roots are managed | The installed signing discussion does not establish enforcement or host verification of the executing module. No production signing claim. |
| Trusted external execution | Moving policy and validation outside the simulator reduces code and enables independent testing | Cisco IPC still needs a trusted endpoint, installation controls and qualification of each operation. |

A deployment operator must pin the artifact digest through an independent
release channel, verify local installation and compare the registered editor
export to the release sources. Inspect the script list, privileges and target
profile, close editing tools, then bind one fresh session. Deny writes on
identity disagreement, changed files, unsafe installation or uncertainty.
Use a separate observation to check the effect. Preserve the journal and
stop changing the lab on ambiguity. Roll back by stopping this agent and
using the previously qualified read-only pair. An integrity policy requiring
stronger runtime proof stays read-only until a vendor trust mechanism can
be independently tested. Do not extract, decrypt or modify .pts containers.

### W10 compatibility baseline

At `34e6a23` the public MCP tool catalog was compared offline using
`list_tools()` on the enterprise server and on both forms of
`agent_server.create_server`. The enterprise server advertised 64 tools, the
read-only agent three and the opt-in agent eleven. Only `pt_query_topology`
shared its name and both JSON schemas. Even this requires populated snapshots
to establish behavioral equivalence. `pt_add_device` adds `allow_existing`
and changes the result. `pt_add_link` changes the result. The other 61
enterprise names were absent. The separate mail host and CP-LIVE runner
are outside those counts. Earlier product evidence belongs to the earlier
backend. The candidate demonstrated only an empty topology and session
identity through MCP.

Each row gives a baseline contract and a candidate acceptance check. Paths
below are relative to `tests/`. Freeze the target version, artifact, lab
ownership and permitted behaviors before running each fixture. Record direct
observations after each change, the negative control, cleanup and the
transport used. Reject any legacy transport call on an agent-selected run.

| Capability | Baseline fixture | Candidate gap and pass condition |
| --- | --- | --- |
| CP-LIVE, W9–W10 | `test_cp_live_data_integrity.py`, `test_cp_scale_live_coordinator.py` | No agent-backed coordinator. Preserve source and target authorization, state, stage order, refusal before effects and cleanup attestation. |
| CP-SCALE, W9–W10 | `test_cp_scale_canonical_physical.py`, `test_cp_scale_full_qualification.py`, `test_cp_scale_user_forwarding.py` | Reproduce 314 devices and 219 links across three sites, bidirectional forwarding for all three site pairs, terminal zero delta and verified cleanup. The canonical runner requires target and exact SHA authorization. |
| Design and construction, W1–W3 | `test_enterprise_reference_composition.py`, `test_live_reconcile.py`, `test_agent_device.py` | Individual create and link primitives exist. Compare plan, validation, manifest, device and port identity, delete and reconciliation through the deployment path. Never repeat uncertain writes. |
| Routers and switches, W3–W5 | `test_ios_terminal.py`, `test_agent_tools.py` | Hostname, module operations and three registered show commands cover a subset. Require owned targets, exact slots, power, prompt, command status and independent interface readback. |
| VLANs, trunks and routing, W6 | `test_vlan.py`, `test_trunk_continuity_window.py`, `test_typed_ripv2_control_plane.py`, `test_eigrp_runtime_qualification.py` | Require correct VLAN membership, forwarding trunks, static routes and existing model-specific routing evidence including RIPv2 on 2911 and EIGRP on 1941. A CLI acknowledgment alone cannot establish forwarding. |
| PCs and printers, W4/W7 | `test_endpoint_addressing_readback.py`, `test_port_inventory_evidence.py` | Compare IPv4, mask, gateway and resolver on the addressed port. Include the eight Printer-PT devices and their FastEthernet0 ports. Check IPv6 separately. No print-job support is inferred. |
| IoT, W7 | `test_cp_scale_intent.py`, `test_cp_scale_canonical_live_product.py` | Preserve 95 wireless sensor and webcam models with no invented wired links, addresses or association claim. None of the 14 canonical model names is missing from the agent's model/type lookup. |
| DHCP and relay, W4/W6/W8 | `test_native_dhcp_product_node_flow.py`, `test_sp2_relay_readback.py`, `test_dhcp_lease_evidence.py` | A DHCP client request cannot prove a lease. Require qualified pool shape, helper address, gateway, client binding and negative controls per cohort. |
| DNS, HTTP, HTTPS and Server-PT, W8 | `test_server_pt_commissioning_end_to_end.py`, `test_sp1_dns_window.py`, `test_service_https_content.py`, `test_web_listener_guard.py` | No first-party service operations at baseline. Preserve commissioning, server and client identity, exact DNS positive and negative results, fresh IP and name fetches, content, protocol and listener isolation. |
| SMTP and POP3, W8 | `test_agent_mail.py`, `test_sp3b6b_tools.py`, `test_sp3_mail_replay.py` | Agent files reject mail. Preserve paired state-only setup, narrowly qualified isolated-host dispatch, server observation and stored status. Keep authentication unknown and POP3 client receipt unobservable. Preserve refusals and secret containment. |
| Voice, W7–W8 | `test_cp_scale_canonical_voice_verification.py`, `test_cp_scale_registration_observation.py` | Preserve PoE, configuration, phone registration and extension binding for 69 phones. Keep call behavior and wireless association unqualified. |
| Recovery, W9 | `test_agent_protocol.py`, `test_cp_scale_missing_topology_cleanup.py` | Verify ownership on every destructive action, hold uncertain mutations, permit observation, prohibit replay and attest a clean lab after faults. |

Mail limits follow `docs/reference/server-pt/evidence/sp3b6c/README.md`.
The remaining public tools, resources, returned schemas, and negative controls
still require an explicit migration or retirement decision before cutover.

## Tasks

| Work | Acceptance | Commit |
| --- | --- | --- |
| Read-only qualification and integrity decision | 1, 2 | 69c4a23 |
| W1 device ownership and W2 lifecycle of links | 3, 4 | d83025c, bb412fc, 9548a3f, 1bf680f |
| W3 names and interfaces, W4 addressing | 3, 4 | d83025c, partial |
| W5 router and switch CLI, W6 VLANs, trunks and routes | 3, 5 | d83025c, native refusals |
| W7 endpoints and peripherals, W8 Server-PT | 3, 5 | d83025c, partial |
| W9 recovery, reconciliation and cleanup | 3, 6 | d83025c, 9548a3f, 1bf680f |
| W10 workflow parity, measurement and release | 7, 8 | pending |

## Log

- The operator requested independent V5-free validation, official API research,
  a decision on trust, native implementation across W1–W9, improved CP-SCALE
  performance and a compatibility audit. Initial native evidence at 34e6a23
  covers coexistence and an empty query only. The prior editor export differed
  by newline encoding. Runtime source readback was missing.

- Native 1.0.0 test with V5 stopped. Startup with V5 registered was
  followed by an explicit Stop of MCP-BUILDER in the owned instance.
  Both UI checks confirmed stopped before and after 31 empty reads.
  Verified one handshake and 31 correlated receipts on a fresh session.
  Median 1366.473 ms, p95 1537.14 ms over WSL. The agent stopped at
  sequence 32 with no pending request or marker and was removed. V5
  registration remained intact. This establishes operation while stopped,
  not a legacy-free launch or a clean profile. The independent review of
  the read-only path reported no blockers. Focused tests passed 45 checks.

### 1.1.0 controlled write trial

Target Windows PT 9.0.1.0858. The operator authorized the W1–W9 trial
and matching confirmation dialogs only for owned objects in the unsaved
CM-LAB workspace. V5 started automatically. It was stopped in the owned
instance before authoring or using the agent. Its registration was preserved.
No Debug or Run File was used in a session that submitted a mutation.

The bounded review of d83025c identified backend-created devices, transformed
coordinates and heartbeat loss. Replicated in the harness and corrected in
bb412fc. The first native build then refused before writing. A separate
diagnostic session showed distinct JavaScript proxies yet matching native
UUIDs across four lookups. The captured UUID and refreshed handles are checked
at each effect in 9548a3f. A 2911 creation exposed type 45 in native readback.
Its original verification result remains unobservable. Host correction 1bf680f
accepts type 45 solely as observed zero-port Power Distribution Device data.
Re-evaluating the original evidence matched the result. The new trial began
with a fresh empty lab.

Cisco exported the 9548a3f build from one main.js with On Demand startup,
Application, File Operations, Get Network Info and Change Network Info.
A separate reinstall on 1bf680f used the same artifact. Both editor exports
matched the assembled source after CRLF normalization. No publisher signing
or running code attestation was established.

| Item | Value |
| --- | --- |
| .pts SHA-256 | `429e17c9ac669a33a80e68b92c0421095b3aa9a6a60045af84d1e1175b35ff2a` |
| Build | `c73cc5229e5044ab297f6f4ae653cb374ba99cd03137e13247ef4614413b2cd5` |
| Normalized source | `d46903c8c5100b8076199c2634cefc4debc18e30dfa9b64f467db8de42dc117c` |
| Controller | `1bf680fffa6abad8fdf56cb4488ad02340ec89b0` |
| Session | `1a2b5f069d5bc1ba6aa741981b20dae4` |
| Native result | 81 bound receipts, 77 completed and four typed refusals. Zero pending files, inputs and markers after stop. |

| Scope | Evidence and limit |
| --- | --- |
| W1–W2 | Created and removed PC-PT, 2960-24TT, Server-PT and 2911. One copper link completed. The initial host follow-up hit SESSION_UNREADABLE. A separate reconciliation verified both ports and cable 8100 with no replay. Disconnect passed. |
| W3–W4 | Router hostname confirmed by the new visible prompt. Static IPv4, subnet, gateway, DNS and DHCP flag read back on the PC and server. Router interface addressing refused. |
| W5–W6 | VLAN and trunk refused with CONSOLE_BUSY and PROMPT_NOT_READY. Link status messages followed the switch prompt. Fresh enable prompts on the router and switch still produced IPC_LINE_BUSY on address and access commands. Keep both guards. No route, forwarding or IOS parity claim. |
| W7–W8 | Wired PC and server observations succeeded. DNS changed from off to on and a fresh read confirmed it. HTTP, HTTPS, SMTP and POP3 flags were on. No application traffic, credentials, DHCP leases, printers, IoT or voice qualified. |
| W9 | Final reconciliation returned EMPTY. The only remaining item in raw inventory was the simulator's own zero-port power device. Stopped and removed the test module and discarded the disposable workspace. Crash recovery remains offline only. |
| W10 | Three default and 29 opt-in MCP tools. Only one name and schema match across 64 enterprise tools. Integration and cutover are pending. |

### Performance and recovery follow-up

The reader issues typed endpoint requests. No V5 execution loop or raw
JavaScript channel is involved. With synthetic addresses and a 100 ms tick
the 113 direct CP-SCALE endpoints gave matching results across five paired
sweeps. Median time was 11450.588 ms for individual calls and 103.366 ms
for one page. The three native paired PC and server reads over WSL gave
4421.48 ms versus 3661.46 ms. One pair was slower when paged. These are
observation timings only. No deployment or forwarding speedup is established.

Session discovery accounted for 1744 ms median in four live WSL scans.
To keep authorization independent of history length, avoid repeated ancestor
resolution for each inactive session. Scan only direct directory entries,
reject redirects and inspect every mutation journal. Recheck active paths,
ambiguity and identity. A transient metadata failure allows one new complete
scan before publication. Never retry a submitted operation. Five alternating
paired scans of stopped Windows sessions reduced median scan time from
1237.979 to 159.323 ms for reads and 1408.585 to 153.253 ms with mutation
checks. The optimization changes the host only and needs separate native
qualification. The controlled trial results belong to 1bf680f.

Keep the product server unchanged. An automated IOS solution needs a
separate supported way to drive the IPC terminal within the approved
privilege boundary. A visible prompt alone is insufficient. Defer 1.2.0
integration and 2.0.0 replacement until the gates above are demonstrated.

## V5 replacement qualification after SP-5

Risk L. Start at 7f2c685c with SP-5 base 6373dac3. Keep the existing
enterprise default and V5 installation. The owner retains final selection,
acceptance, release and merge. Inventory both the tracked V5 helper and
webview surfaces and their MCP callers. Compare typed inputs, outputs,
side effects and independent observations. Identify dependencies that
cannot be inventoried from tracked sources. Log compatibility per model
and operation, separating offline, observed, missing and refused outcomes.
Never treat a similar tool name or successful dispatch as proof of parity.

Use the existing adapters and explicit first-party route. No evaluating
source, passing credentials, fallback, or automatic retries. Prove
hardware expansion on an owned stock device with a vacant compatible
slot, explicit power-cycle approval and independent module, power and
port observations. Avoid the previously crashing factory path. Refuse
other combinations before entry. Exercise wrong identity, unknown slot,
failed power restoration, partial effects and ambiguous replies.
Use an optional local status panel with no write authority or external
resources. Check its import, launch, close and idle behavior. Require
independent review before native effects. Preserve all prior custody,
permission, one-use approval, process exit and delayed fault checks.
Stop on unexpected UI, foreign inventory, missing observations or uncertain
effects. Reconcile read-only and discard only the bound disposable lab.
Keep V5 in place until all replacement gates above are met.

For TD-MODULE-SLOT-001, only the change in exposed ports can qualify
the expansion. On the measured 2911 Cisco may show only onboard module 0.
Keep exact module identity and placement unobservable. Require one newly
owned unconfigured 2911 without links, stock ports, compatible 0/0 type 2,
explicit HWIC-2T power cycle, confirmed off and restored on. Wait for
boot through bounded independent reads. Compare fresh observations of
both inventories and both Serial0/0 ports. Quarantine uncertainty. Never
infer placement from interface labels. Claude Opus 5.6 High challenged
the original tree and boot assumptions before implementation.

Measure SP-5 and canonical CP-SCALE with equal results before reporting
latency. Compare the tracked V5 read contract with the typed adapter over
the same fixture. Separate simulation, native observations and deployment.
Use shorter polling only during bounded bursts following completed work.
Preserve idle duty, full validation, claim and receipt semantics, one
outstanding request, per-operation admission and independent reads.
The panel is read-only by reviewed code. Keep network changes and control
requests out of the view. Test the panel separately from expansion.
Pause status reads while hidden. On return, clear the previous build,
counts and rows before starting a fresh read. A previous request still
in flight leaves the panel Unavailable until it settles. Invalidate
pending samples on hide or after 4.5 seconds without a reply. A timeout
clears stale results and shows Unavailable. Wait for the existing call to
settle before another read, even if it never returns. An explicit stopped
state or final page exit ends this view's polling. A visible document
without either signal cannot infer a close. Neither a timeout nor page
exit proves native shutdown. If the view stays unavailable, check the
host separately.

For a completed agent link creation, compare the requested pair in one
independent, bound topology read. Require a single port per endpoint on
the requested pair and on any competing cable touching that pair. Strip
only a valid IPv4 and mask suffix from a device port. Missing, duplicated
or reused bindings leave verification UNOBSERVABLE. A unique different
peer or no link between two clearly identified ports is CONTRADICTED.
Retain the write receipt and reconcile by observation only. Never replay
the write. This check does not establish cable media, orientation or
forwarding, or validate unrelated links.

For the separate `Interface0.htm` experiment, restrict the controller to
observation. The script pin covers a declaration of the expected page hash.
It cannot establish the page installed by Cisco. Refuse operation mode for
a manifest declaring a separate interface and refuse a registered script
declaring the resource at the single-script installation check. Preserve
the existing single-script and embedded modes. Compare both editor exports
against the trusted local build. Retain both raw hashes and allow only
CRLF to LF conversion in editor exports. Reject lone carriage returns and
any other difference. Inspect the registered resource ID separately. A missing, renamed or mismatched resource requires
stopping qualification and checking the selected package. No installation
claim follows from a successful read-only handshake.

The diagnostic resource comparison requires two independent editor exports
and three staged files, each a regular file with one link. Use the checkout
that produced the kit to recalculate the full manifest and both assets.
Reject a BOM, ambiguous JSON or a different identity before accepting the
comparison. On failure preserve the original exports and check the kit,
revision and file origins. This offline comparison cannot attest the
registration, installed privileges or running code.

For all three diagnostic modes, a staged file cannot serve as its own
export. A missing or unusable file and a content mismatch both produce
exit status 1 with separate diagnostics. Single-script comparisons
require exact bytes. The editor newline exception above applies only to
the two-file resource comparison in this CLI. Admission checks for the
running controller remain separate.

### CP-SCALE readback and panel acceptance

The risk is an apparently complete deployment when a response contains only
counts or a subset of the plan. Keep the public inputs and existing status
codes. For a valid plan, include an additive `scope` object counting the
configuration actions supplied, eligible for field comparison, compared and
left unexamined. Count a contradiction as a comparison. Never infer an
address from a missing getter. Count endpoint actions only after the whole
bound sweep returns. A `MATCH` still has `verified=false`. These reads do
not authorize installation, mutation, recovery or migration from V5.

Reject malformed inventory, impossible port bindings and serial media in
conflict with the plan. Compare device types only for exact model and type
pairs supported by the engine. Preserve unknown integral types in the
topology preview and comparison, independent of creation bounds. Only
exclude a managed power device with the exact type, model and empty ports.
Keep the original write guards. Reject repeated device names and unbound
links before reporting totals. Test missing metadata, a rewired equal-count graph, the
112 one-ended radio signals, contradictory router addresses, real duplicate
addresses and unassigned DHCP clients. Keep the timing fixture reproducible.

For the private Windows panel trial, require separate Cisco export and
stopped import, two independently matching editor exports, one activation
and only the status handshake and empty topology read. Check repeated
visible samples against the receipts, stop, removal, restored inventory
and both process exits. Preserve an inconclusive result on disagreement.
The temporary permission profile is specific to this trial. Never include
that registration or an authorized binary in the source kit.

A routing-core control with incorrect IPv4 addresses on all nine
subinterfaces previously returned `MATCH`. Reuse the compiler's exact
device and IOS interface identity for routed ports, subinterfaces and
switch virtual interfaces. Count a Layer 3 action only when its own
IPv4 and dotted netmask are present. Check swapped gateways, an address
on another switch, missing fields and a contradictory mask. This adds
no request and grants no configuration capability.

### Template port exhaustion

Five offline inputs yielded disconnected plans without a warning. Further
review found that a failed link to a full hub can also reserve a free
spoke port, preventing a later WAN connection. This is a medium-risk
planner correction. Allocate each pair together. Preserve link order,
cable choices and speeds on complete plans. An incomplete plan can now
use a port previously consumed by a failed request for a later requested
link. Do not invent connections, substitute speeds or change admission.

Record each attempted connection that could not be allocated. Recheck
both ends on validation and issue one `INSUFFICIENT_PORTS` warning per
missing connection when the required port is still unavailable. Exercise
the MCP round trip, the 2950 without gigabit ports, the last WAN link of
a five-router star, clients beyond switch capacity, wireless exceptions,
repaired plans and partial plans. These warnings leave validity unchanged.

## Closed CP-SCALE deployment profile

Risk L. The operator authorized isolated, unattended trials of closed
plans, hardware experiments and saving and reopening new projects in
the background on 2026-12-29. Keep the ordinary per-operation approval
contract and V5 unchanged. No existing project or active desktop is a
target. Never answer an approval dialog. No release is authorized.

Compile only the reviewed production CP-SCALE plan and explicit smaller
hardware and routing trials. Bind an opt-in Script Module to one plan,
its typed steps and a unique private run. No incoming IOS, JavaScript,
model, filename or destination is executable input. Require a matching
one-use local authorization, installation and independent source readback
before effects. Use only the pinned Windows Packet Tracer 9.0.1.0858,
one isolated instance, one blank workspace and a bounded execution.
Reject unexpected inventory or UI, duplicate starts and uncertain delivery.
Retain the journal and never retry a possibly applied step. Keep the
loop responsive while awaiting boot, convergence or a terminal response.
Abort on loss of ownership. Stop only the identified module and dispose
only the owned process through normal UI. Record any unresolved effects.

Compare the 314 devices, three serial expansions, 219 physical links
and their endpoints with independent reads. Bind all 445 configuration,
217 control-plane and 153 voice actions to their typed renderers or
explicit endpoint programs. Use observed phone MACs. Check running state,
leases, forwarding, registrations, power and call evidence separately.
Never promote acceptance of a command, simulation or historical evidence
to present behavior. Exercise wrong builds, stale authorization, partial
effects, incorrect slot and topology, interrupted issuance and ambiguous
receipts. A single save may target a new absent private .pkt only.
Hash it, close the owned process, reopen an isolated copy, inspect again,
restore prior registrations and keep V5's original artifact intact.
Independent review is required before each materially new native effect.

The fixed trial slot permits one deployment and a separate read-only
reopen of a hashed copy. A failed deployment with known partial inventory
may preserve evidence once under a distinct, absent partial.pkt in the
same slot. Require an active supervisor, the same blank-origin document,
no prior save attempt and only in-plan devices or managed PDUs. Never use
partial evidence as a deployment, open it as the scheduled copy or retry
the effect. Do not answer a save dialog.

The operator subsequently authorized selecting No on the exact Packet
Tracer exit question about saving work in these isolated new labs. Bind
it to the original process, run, owned project, stopped agent and restored
module list. Preserve the independently hashed file unchanged. Never answer
an operational approval, choose Yes to overwrite, or target an unrelated
window. This exception covers only the exit question.

The first hardware build at b6f894be was exported with 11 privileges On
Demand. The editor and its fresh import returned the expected source and
page. Two creations returned AccessPoint-PT (7) and 7960 (12). The next
request, Motion Detector with the legacy category 27, was unconfirmed.
The immediate graph contained only those two devices, one managed PDU
and the AP antenna. A partial project was saved. The process monitor
lost continuous custody during that interval. This run is unqualified.
The reason for the monitor transition was not captured. The next profile
tests the alternate 9.0 DeviceType ordinals for IoE, laptop and printer
and records planned, submitted and observed values separately. No
automatic alternate submission is permitted.

### Controller and readback decisions

The first partial stayed byte-identical after the explicitly approved
exit choice. Both processes exited with code zero and the seven prior
registrations matched. The loss of continuous supervision remains on
record. For the next lab keep both handles and validate the parent,
identity and private desktop of a temporarily visible progress helper.
The independent Opus review reproduced the unchanged-count save and
evidence path at dab8575d, and exercised the helper gate with stubs.
A changed count after an empty return still blocks preservation.

After each successful file operation in either routing profile, collect
the six serial roles and clock readings, interface state, running lines by
device, and planned registration tables. Read each table once on a
separate timer turn after boot and settling time. Keep raw terminal text
out of the journal. Reject uncertain or paginated responses without
issuing a continuation or another command. Any incomplete verification
must be visible independently of a successful save. A routing-core test
can show serial state but has no connected access LANs or phones.

### Connected things and shutdown

The alternate Motion Detector type 28 at dab8575d returned an empty name.
The observed device count stayed at three including the managed PDU.
The saved partial stayed unchanged. Both exits were zero, but supervision
failed at termination within 12 ms of the recorded process exit. Retain
the unverified verdict. For later monitors check the retained owner
handle and concurrent PIDs before classifying a vanishing process image.
Keep a record of the last observation in case of a mismatch.

The [public model reference](https://github.com/kimmknight/PTBuilder/blob/8185e2b13f27f152bb635887d398fc2bd9715ba7/source/devices.js#L89-L134)
lists request type 39 for the five named IoT models. Use this number in
a separate hardware run. Do not import third-party source, call the
device factory, or retry a submission. Confirm actual model, type,
identity, position and ports independently. Retain a mismatched
observation without granting permission to configure that device.

### Persistence and the routing trial

The 666b484f hardware run created one of each planned model. Each of
the five IoT names returned 39. The printer returned 10 and the laptop
18. Four serial ports appeared on the 2811, and a type 4 supply occupied
the expected 3650 bay. Its model label was unavailable. The two snapshots
agreed on 14 targets, one PDU, 111 ports and six antennas. The saved file
was 73,173 bytes. The deployment process and its helper exited normally
under supervision and restored the seven registrations. This does not
establish power delivery, full scale or persistence after opening.

For the three-router and full profiles, the deployment may issue one
write memory per configured, owned IOS target after the sealed actions.
Require an unambiguous response on the owned IPC terminal. After saving
and on reopen compare getStartupFile lines with expected fields. A fresh
engine has no write authority over reopened devices. Use passive serial
line and protocol flags in place of a paginated controller command.
A frequency reading cannot identify DCE. Treat show ip interface brief
as interface evidence only. Registration is separate from call service.
The Opus review identified uncertain native submode names, controller
paging and startup persistence. Preserve exact host and prompt checks,
reject wrong families and retain a bounded failure category. No pager
key, generic terminal, new file location or user desktop is allowed.

### Reopening hardware and adapting the full layout

The fresh import at 666b484f reopened a byte-identical copy. The two
sessions agreed on all device names, models, types, ports, antenna
bindings, serial inventory and the occupied PSU bay. Each session
finished with an empty queue, stopped module, restored inventory, zero
exit codes and no recorded faults. The independent comparison reported
DRIFT. Six icons moved one unit left and the managed PDU moved by
(-1, -15). Retain this strict result alongside the structural comparison.

Initial coordinates with x of 7760, 12800 and 8460 were clipped near
3900. To keep user devices distinct, project only the full profile to
logical centers within the observed bounds. Keep names, ordering, membership
and every cable allocation intact. Preserve the original composition hash
and separately pin the rendered profile. Check 314 distinct centers,
estimated icon and label clearance, and relative site placement. Actual
text width, links crossing icons and the simulator's anchor adjustments
still need native inspection.

### First isolated routing checkpoint

The first routing-core trial on a26800a7 used a fresh On Demand export
with the 11 approved privileges and matched both stopped readbacks on a
second instance. V5 was stopped. Three 2811s acquired NM-4A/S modules in
slot 1 and three serial links. The native IPC terminals accepted 21 planned
actions (120 configuration lines) and all three strict write memory replies.
All six serial endpoints reported line and protocol up. Fifteen interface
addresses and masks agreed. Nine LAN subinterfaces had no access links in
this profile. The three brief tables showed those LAN interfaces down.
No routes, calls or forwarding were inferred.

The stable 42,149-byte file and the preceding graph agreed on the planned
devices, links and addresses. The first startup read ended in STARTUP_VECTOR.
The audit correctly rejected the three missing startup records and the
missing terminal result. The file remains diagnostic evidence only.
The approved exit response preserved its digest. Both monitored processes
exited with code zero, seven registrations were restored, and V5 was unchanged.

The next closed run binds each write to the UUID recorded at creation.
Compare the exact cable type on both snapshots. Keep write memory strict.
Bound the alternative indexed or multiline formats of getStartupFile,
record only structural diagnostics for unreadable content, and require
the correct host and complete IOS frame for comparison. Read startup
before optional terminal tables. An unreadable table cannot qualify a
run or authorize another terminal command. Do not advance a pager.
Keep the three-site graph, the 815 actions and the separate 69 phone
port steps bound to the reviewed full plan. Saving a document and
establishing service operation remain separate outcomes.

The full export at 32a46995 matched the script and panel in the editor
and exited cleanly. It was never launched. An independent synthetic
review reproduced a false IOS_REJECTED on the first PortFast action
when the advisory wraps between "single" and "host". Admit whitespace
in that exact location for that one command. Preserve refusal of any
additional error, other command, altered prompt or nonzero reply.
This correction has no effect on plan contents or authority.

### First native full deployment

At e9c70938 all 314 creations returned their expected types and distinct
coordinates. The expansion and power steps completed on all six targets.
The agent verified 219 cable bindings before configuration. It completed
235 actions and accepted 1,089 submissions. On MLS3 GigabitEthernet1/0/1
the next command, switchport trunk encapsulation dot1q, returned status 2.
It was never repeated. The module saved a separate 398,966-byte partial
project. This checkpoint cannot serve as the scheduled reopen input.

In the next fresh full trial omit only the encapsulation selector on
the seven 3650 trunks. Validate the original renderer sequence before
projecting it. Keep switchport mode trunk and the identical VLAN list
on every trunk. Preserve the selector on the 15 ports of the 3560s.
The compiler still pins the original topology and action hashes. The
new digest identifies the seven removed commands before the trial.
Require native acceptance and separate readback before claiming support.

The first full failure snapshot matched all 314 devices, four managed
PDUs, 219 typed cable bindings and 112 antenna bindings. Both processes
exited with zero status under continuous supervision. The seven previous
registrations matched and the saved partial hash was unchanged. The
independent comparison of the next plan found exactly seven omitted
selectors and no other changes to the configuration plan.

Read the RIP table once on each of the three 2811s after startup and
interface checks, before the optional registration queries. Authorize
only the literal show ip route rip and require the same router identity.
Compare the remote /30 to a measured peer, serial port and metric.
This does not measure end-to-end forwarding. Keep the existing block
on subsequent commands after an uncertain terminal response.

### Second native full deployment

At c5dd824f the revised 3650 trunk sequence passed all seven ports. Every
one of the 884 steps returned a record. Seventeen AP actions have no
address channel and three dial rules are local. The first 11 startup
writes succeeded. The 12th (MLS3, a 3650) returned status zero, five
lines, 91 characters including both the building message and [OK],
without controls or prompt. The engine refused the unfamiliar frame and
saved a separate 407,930-byte partial. No second write was attempted.

Test one narrowly scoped explanation on a new export. A 3650 can report
compression between the building message and final acknowledgement.
Match the whole sequence, with bounded positive byte counts and an
explicit final [OK]. Require the original status, command ownership and
pre/post terminal checks. Preserve the previous grammar on other models.
No raw terminal output goes in the diagnostics. A matching acknowledgement
does not prove startup content, project persistence or working service.

### Third native full deployment and next closed run

At fc10dde1 the native panel module created 314 devices, installed the
six modules, cabled all 219 links with matching types and recorded 112
antenna endpoints. The 18 startup writes returned acknowledgements.
All six serial lines were up and each 2811 learned its remote transit
network by RIP. The 408374-byte file was saved once. On that run 107
wired clients had no lease and zero of 69 phone bindings registered.
The startup getter supplied an opaque object for all 18 devices.
Opening a separate copy restored the graph and added Vlan20 to 69
phones. Its supervisor withheld the next lease during loading and the
agent stopped after 107 action observations. Do not grant persistence
or service credit for this incomplete reading.

High risk, new disposable full plan only. Enable DHCP once on each
measured single-interface stock client via Pc.setDhcpFlag. Check the
receiver, port identity and mode independently. Keep static addressing
and the 17 unsupported AP management reservations separate. Observe
address acquisition in bounded windows before the voice signals,
before control, after control
and in a freshly opened copy. Make no additional configuration attempts.
Do not treat elapsed time as success. Compare startup using one fixed
show startup-config per planned IOS device after existing diagnostics.
Reject identity changes and stop sending terminal commands on incomplete
output. Require new export, readback, process supervision, separate
roles and unchanged saved bytes. A graph alone cannot establish service.

During the third reopen the original deployment remained intact. The
module stopped and the registration inventory matched the initial list
before the copy's exit dialog stopped responding. The simulator had
over 93 GB of private committed memory. The operator authorized forced
exit only for that blocked process. It exited with code -1, its helper
with zero and custody failed. Preserve this as a failed reopen. Require
an independent private job with a memory ceiling from process creation
and monitor it to exit before running further native tests. Do not
issue a new watch lease until the original process, private desktop
and window identities have been checked during loading.

### Fourth native full deployment and reopening

At d64c3ba4 the closed module completed 2297 deployment steps, saved
409378 bytes, and opened a byte-identical copy in another session.
Both instances had a 5 GiB process ceiling and a 6 GiB group ceiling
from launch through shutdown. The original and helper exits were zero,
the job was empty and all seven registrations matched in both trials.
Peak group commit was 3746 MiB on deployment and 5050 MiB on reopening.
The native panel returned a newline as a single accessibility label.
Two further read-only samples matched the first two files byte for byte
before each permit. The next controller compares the arrays directly
and verifies the original process and view before and after capture.

Each snapshot matched all 314 device names and models, the six module
checks, 219 cable endpoint pairs and types, and 112 antenna owners.
All six serial endpoints were up and all three transit RIP checks passed.
The original graph had 103 distinct in-pool wired addresses. Four PCs
on Switch0 still had zero addresses. The 69 phones had only Vlan1.
The reopened graph gained Vlan20 on all 69 phones. It had 81 addressed
wired clients and 39 addressed phones, with duplicate voice addresses.
The later individual client reads reached 95 of 107. Both registration
checks reported zero of 69. Startup inspection rejected the first 515-line
reply with IOS_FRAME and refused subsequent startup reads. Do not promote
the completed steps, the 18 acknowledged writes or the clean exits into
service or persistence evidence.

The 120-second deployment windows measured only 36 to 52 seconds of
simulated progress between the first and last samples. The reopen window
measured about 40 seconds. The next full trial spaces each of 107 client
enables by a one-second yield and polls for convergence until 90
simulated seconds have elapsed from the first sample on a slow clock. The
hard limit is six minutes per window. Keep the two-minute fallback if
the clock is missing. Use the complete canonical access block for the 69 planned
voice signals. The only added commands are mode access and access VLAN
10 for those exact ports. Preserve the data-only access phase, issue
each separate signal once and make no DHCP retries. Recognize two
additional strictly framed startup size headers, still requiring the
correct hostname and final end marker. Retain only shape diagnostics.
Each trial needs its own fresh export, closed plan and private grants.

### Distinguishing the switch from its client

Risk L, separate private full trial. At 8543a985, zero of 69 phones had
Vlan20 at the end of the second 360 s window, despite the complete
access blocks. Read each planned switch port once after the final
address window and once in the fresh copy, matching its mode and both
VLAN IDs to the compiled block. Retain bounded status flags as context
only. Recalculate every code and total from the observations offline.
The switch result cannot establish telephone power, VLAN receipt,
address negotiation or registration. An unsupported getter withholds
evidence. Do not retry a write or issue new terminal commands.

### Bringing up phone uplinks on preconfigured ports

Risk L, experimental full build. The preceding reopen acquired 69
Vlan20 interfaces on phones with preconfigured links. Test that order
in a new document. Keep the same sealed commands, grant and plan
scope. Check all 150 early cables and reject unexpected endpoints.
Read the 69 phone MACs before any configuration. Reject an absent,
invalid or shared address. The stock uncabled 7960 MAC has not yet
been measured. Only proceed on direct proof in this new session.
Bind CME, send the full 69 access blocks, then make each phone
uplink once and compare its MAC with the binding. Start the two
passthrough clients only after all 219 cables have been confirmed.
Cross-check this order independently in the audit. Exercise the
ordering with synthetic receivers before spending any new grant.
No phone resets, DHCP reassertions or speculative writes.

### Fifth native deployment and a bounded DHCP start sequence

At 8543a985 the switch commands and 18 startup writes were accepted.
The simulator advanced 73, 72 and 82 seconds in three six-minute
windows. No phone showed Vlan20. The last window counted only 33
unique in-pool wired addresses and 51 holders of duplicate addresses.
The saved document was 409173 bytes. The controller withheld renewal
during saving. The module stopped after 58 out of 815 observations.
The saved graph had 83 addressed clients sharing 57 distinct addresses.
No copy was reopened. Both processes exited normally and all seven
registrations matched. The monitor lost custody at exit when its only
observed PID was that of the retained progress helper. The job emptied,
but the deployment remains unverified.

Risk L, fresh trial. Enable each of the 107 original clients once and
wait for its own address twice, at least half a simulated second apart.
Separate missing and link-local leases from valid leases. Keep a set of
assigned addresses and refuse duplicates. Cap the total initial window
and bound the two starts behind the phone uplinks separately. Omit
these two devices from the first 105-client check. Defer every further
write on cancellation or uncertain ownership. Compare the full set
again before saving and in the unmodified copy. No renewals or retries.

### Coordinating the save window with the supervisor

During the fifth deployment the file appeared 299 ms after the save
attempt. The owner check failed 1085 ms later, before the stable
document receipt. The precise transient condition is unknown. Do not
relax the owner predicate or replay any check that lost custody.
For the full profile only, finish a strict owner check after the
pre-save graph. Acknowledge that window atomically with the same
session and a fresh timestamp. The module must recheck its current
lease, blank document and inventory before the one fixed save.
Do not poll the UI during the save. Wait for the stable document
record or the bounded remainder of the existing lease, then use
the unchanged strict check. No renewal, arbitrary file choice or
unattended approval is granted by the acknowledgement.

Keep the 5 GiB process and 6 GiB job limits. Waiting for clients
individually adds time. End the early 105-client observation after
two minutes, the pre-control observation after three minutes, and
the final and reopen observations after five minutes each at most.
Missing a deadline never establishes a working service.

The fifth save needed 4.2 s to reach a stable document. The local
controller schedules the notice early in an existing lease, with at
least 16 s remaining. Wait for a fresh owner check for at most 35 s
and allow the scan and save dispatch at most 5 s from acknowledgement.
Separate an expired wait before any save attempt from a conflicting
session or filename. Only an owned, still supervised unsaved document
can take the existing partial-preservation path. Never retry a save.
The fourth reopen peaked at 4749 MiB. Shorten its separate real-time
limit to three minutes to retain headroom under the process ceiling.

### Full deployment, sixth private trial at 65ba1d7c

The new project and an identical copy opened by a fresh process both
closed cleanly. Each process pair exited normally and restored all seven
entries. The original file had 409075 bytes. Both graphs retained 314
planned devices, 219 exact cables, three NM-4A/S cards and three power
supplies. Packet Tracer added four power distributors and 112 one-ended
antenna records. Both readings found 15 router and eight printer addresses,
six up/up serial interfaces and the three expected RIP transit routes.
Neither reading proves end-to-end forwarding.

Of 445 configuration actions, 428 were accepted. The 17 management
addresses reserved for AccessPoint-PT remain unapplied. Its bridge ports
do not provide the host address channel. The module dispatched 217
control actions, 150 voice actions and 69 subsequent switch voice signals.
Three local dial rules required no CLI command. All 18 startup writes
were acknowledged. Both sets of startup readings matched 692 of 749
groups, partially checked nine and left 45 VLAN definitions and three
phone file generation commands unobservable. No command receipt alone
establishes a working service.

All 107 wired clients held distinct in-pool addresses at save and 106
did after reload. One PC on floor one in zone A still had a zero address.
All 69 switch ports reported data VLAN 10 and voice VLAN 20. No handset
showed Vlan20 during the live deployment. All 69 had it in the first
sample on reload. The later topology had 53 unique in-pool voice leases,
11 holders of shared addresses and five missing. Both sets of three CME
tables showed zero registrations. Calls, wireless association and actual
power draw remain unverified. Strict comparison also detected movement
of 109 device centers by one pixel and of the four power distributors
by one pixel horizontally and 15 vertically.

### Reducing time at peak memory

Risk L. The deployment peaked at 5079 MiB in the main process, within
41 MiB of its 5 GiB limit. The job reached 5401 MiB of 6 GiB. Reload
peaked at 4834 and 5131 MiB respectively. Keep both hard limits. An
earlier uncapped process stalled on exit and needed a separately
authorized forced close. No retry or forced close is automated.

For each of the two late deployment windows only, allow an early end
after four consecutive observations at least ten seconds apart with all
107 unique data leases, all 107 DHCP flags, no duplicates or link-local
addresses and no handset voice interface. Retain each of those samples
and report VOICE_MISSING with verification false. A single other reading
resets the count. Preserve the observation of 105 clients before phone
uplinks, the final service checks, the separate reopen window and the
existing lease, ownership and save checks. Keep all writes and their
order unchanged. Reject truncated series, contradictions, elapsed
deadlines and use outside these two windows in the independent audit.
Test changes of state and lost custody on the last poll. Claude reviewed
the memory exposure and exercised injected faults offline. Recheck the
audit against the actual runtime expiration rule before delivery. Any
memory savings are estimates until measured on this revision.

The review control accepted an impossible thirteenth sample when the
previous simulation clock was missing or had already advanced by 90
seconds. The audit now checks that previous clock at each retained
boundary. A value of 89999 ms is still below the deadline. The 168
focused tests passed, including the old deadline cases and the new
four-sample windows. This is offline evidence only.

### Selecting a handset identity independently of the cable

Risk L. Earlier deployment and reload attempts exposed voice
problems at scale. The last saved project had all 69 switch ports on
voice VLAN 20, yet neither final CME sample contained a registration.
In an isolated seven-handset control, the first usable MAC in native
port order was Vlan1 for every 7960 and differed from Switch. One
power cycle in that disposable control failed to restore registration.
Do not include power changes in the full plan.

Before changing the full workload, require the seven-phone comparison
with identical Cisco commands apart from the MAC supplied to each
ephone. Compare the registration table after loading a byte-identical
copy, checking directory number and extension, IDLE, in-pool address
and agreement with the handset SVI. Record the analogous readings on
the live deployment separately. Keep registration, address consistency
and calls distinct. Require evidence of improvement in the comparison
to justify the change.

If supported, add the pinned identity field only to the 69 bindings.
Keep Switch as the uplink and Vlan20 as the address source. Require
the first valid native MAC to be Vlan1, strict unicast syntax, two
distinct identities per phone, global uniqueness and stable assignment
around configuration and uplink creation. No alternate port or repeated
command is permitted. Independently apply the same identity rule on
startup and CME reads. Test the last handset with wrong order, format,
duplicate and swapped MACs, drift after cabling and stale CME content.
Assess cross-router collisions and missing handset readings before
crediting any end-to-end address match.

Use a new pinned build and new role-specific grants. Retain all existing
limits, supervision, partial-save restrictions, inventory checks, exit
and reconciliation rules. A partial save cannot justify a reload. Stop
on ambiguity, preserve evidence and withhold any affected claim. Audit
earlier trials with their own source. This change gives no authority
over existing files, live projects, radio clients or extra IOS commands.

The isolated comparison at 88166927 changed only the seven MAC sources
from the 19b11f10 plan. Use Vlan1 for identity, Switch for the cable and
Vlan20 for addressing. In the running lab all seven ports had the right
voice VLAN while all handsets lacked Vlan20. In the read-only copy
Router3 showed seven registrations and the same addresses as seven
distinct handset SVIs. The last 17 of 20 samples had the same valid
addresses. None of the three controls had more than two consecutive
stable samples with all seven addresses. No calls were attempted.

An earlier startup for this comparison stopped before import because
the monitor could not classify the initial process pair. The incident
remains unverified. An independent check of both processes and the
unchanged blank window allowed one normal close. Both exits were zero.
A separate fresh trial used a 400 ms observation interval during initial
helper discovery, retaining both handles and checking both identities,
paths, start times and all original predicates. Codex reviewed this
change and the blank close. Fifteen startup cases passed in simulation.

Claude supplied the MAC change and a separate in-memory check for
repeated identities and IP addresses across all three router tables.
The global count requires registration, a matching Vlan20 address
and unique MAC and IP. The reads are successive. No new native command
or raw MAC record is required. A local CME response cannot confirm a
network-wide count when a handset reading is unavailable.

Codex reproduced a false positive when the auditor discarded an earlier
table or accepted a decrease in cumulative duplicates. The correction
requires exact cumulative counts for an uninterrupted sequence and
preserves later local results after a gap without publishing a complete
summary. Twelve negative controls reproduced the fault in deployment
and reload. All 122 audit tests passed after the correction. Independent
review confirmed the result with seven synthetic cases. The reviewed
operator preparation checks the full plan pin, exactly 69 Vlan1 and
Switch pairings and the new startup check. It retains the original
controller, save protocol, closure requirements and job ceilings.

All 200 focused checks passed. The hardware, routing-core and full
profiles rendered deterministically and passed JavaScript syntax
checks. Removing exactly the 69 identity fields restored the entire
previous plan. The full manifest plan hash is
02d37c8d11729930c40a5691caa32b1a24a1044271a0f05db22d9591511b3303.

### Native full deployment and read-only reload at 6e9beb83

On Packet Tracer 9.0.1.0858 a fresh private editor exported one On
Demand module with the eleven reviewed permissions. Both roles used
that export. Each checked the stored source and interface independently.
The deployment started empty and saved one new project. A different
process opened a byte-identical copy in a separate read-only session.
The project and copy each had 409352 bytes. The following hashes apply
to the tested trial only.

| Artifact | SHA-256 |
| --- | --- |
| Assembled script | `fe40f57ae2286a1435c85760199240577e949e16b956cb2a443051feb1584f58` |
| Cisco export | `0cbc1edd07ee4f40a71d4a2d8246e03a76e3192ca785c4e37469ed6c06e4aca7` |
| Saved project and reloaded copy | `2064b4264e19cb970e32f2be5ba5a133e4d580e56ed579764738cc5b771b073b` |

The controller recorded 4436 attempts, exactly the planned minimum.
Reload issued a single open and no configuration or save. The two
sessions recorded 2297 and 856 completed steps. An independent review
reproduced the audit on copies of the 6632 and 863 sealed JSON records.

| Observation | During deployment | After reload |
| --- | --- | --- |
| Devices, two-ended cables, one-ended antenna records | 314, 219, 112 | 314, 219, 112 |
| Routers with four serial ports after NM-4A/S insertion | 3 | 3 |
| Router interfaces and subinterfaces up/up | 15 of 15, including six serial endpoints | 15 of 15, including six serial endpoints |
| RIP transit networks learned | Three, two paths each | Three, two paths each |
| Data clients with unique in-pool addresses | 107 of 107 | 107 of 107 |
| Switch access ports reporting data VLAN 10 and voice VLAN 20 | 69 | 69 |
| Phones showing Vlan20 and a unique in-pool address | 0 | 69 |
| CME registrations on Router4, Router0 and Router3 | 0, 0, 0 | 42, 20, 7 |

In both late deployment windows, four consecutive samples satisfied
the early exit rule. The first reload sample showed all 69 Vlan20
interfaces and no usable client addresses yet. After 142.616 seconds
of wall time all 107 data clients and 69 phones had usable addresses.
The separate CME reads confirmed each binding, idle state, extension
and corresponding Vlan20 address. The final network summary reported
69 comparisons, 69 confirmations and no shared MACs or addresses.
This check runs in memory. The sanitized records allow independent
checks of counts and order but omit raw MACs. No call or forwarding
test ran. One successful reload cannot establish future convergence.

The strict paired audit returned 1 with `records_consistent=false`.
Its three invalid deployment registration tables reported
`UNREGISTERED`. They failed the positive registration requirement.
The reloaded session had no audit errors. The graph and observation
comparisons differed. Of 107 wired leases, 105 changed address. All 69
phone interfaces were new. The 219 cables retained both endpoints and
types. The 109 shifted device centers moved one pixel horizontally.
The four simulator-added power distributors shifted by at most one
pixel horizontally and 15 vertically. Neither association of the 95
wireless clients nor actual power delivery was established.

The engine accepted 428 of 445 configuration actions. Exactly 332 had
a direct match. Including startup comparisons increased that union
to 374. Nine interface groups had partial startup evidence, though
their addresses, masks and line states were readable. The 45 VLAN
definitions lacked independent startup evidence, and the 17 bridge APs
still lack the management IP operation. It also accepted 217 control
actions, 150 voice actions and 69 voice signals. Three dial rules
were local. All 18 startup writes were acknowledged. Both startup
comparisons matched 692 of 749 groups, partially matched nine and left
48 unobservable, including the three phone file generation commands.

All three process pairs exited with code zero, restored the seven
inventory entries and ended with empty jobs and no recorded faults.
The main process and job peaks, rounded up in MiB, were 4321 and 4642
for deployment and 1588 and 1900 for reload. Ceilings remained 5 GiB
and 6 GiB respectively. These are single measurements at this revision.

An editor identity query failed before any export action. The operator
checked both retained identities and the original window state. A
reviewed one-use continuation completed the remaining export steps
in the same editor. Subsequent supervision permits at most three
read-only CIM queries solely on an empty failed observation of the
specified exception type. Partial rows or a changed process still stop
the run. Forty-four simulated cases covered both PowerShell versions.

A separate delivery export used the same plan, new trial identity,
new grants and the bounded observer. Its editor closed cleanly.
Controller preflight passed without starting either deployment role.
Its export bytes differ by design. The measured network results above
belong to the exercised trial. General agent operations, other topologies
and the default V5 route are unchanged.

### Isolated association pilot (risk L)

The 112 antennas from the full project are inventory only. The user
requests direct LIVE association evidence in a single new session.
Test one AccessPoint-PT, one device of each of the five planned IoT
models and a second webcam as a negative control. Use only documented
simulator calls. Give the AP and five subjects one synthetic lab SSID
and keep the control on a different one. No external network, access
credentials, host radio, module replacement, retries or file opening.
Each change must bind to the newly created owner and follow a durable
intent. A lost guard stops further effects. Never accept an IP, SSID,
antenna or proximity alone. Compare the wireless client's current AP
with the unique measured AP radio and check the control twice. Record
availability of corroborating AP observations independently. Withhold
qualification on missing readings, disagreement or an associated
control. No conclusions on management IP, IoT application behaviour,
traffic or the full topology. Preserve the documented default route.

Wait ten simulated seconds before the single probe. Observe at 30 and 60
simulated seconds after the last SSID change. Real time only bounds the
waits, at 120 seconds before the probe and 240 after the last change. An
expired wait is recorded as inconclusive. An unavailable AP receiver is
recorded as unknown, never zero, and leaves the client readings intact.

Check identity drift, control failure, missing getters, scope, builder
pins, negative tests and deterministic assembly before native use.
Use a private capped process, discard the isolated project on failure
and revert by dropping the experimental build.

#### Empty association at creation

Trial 7619a53d returned undefined from getCurrentApMac on all six fresh
clients. The probe recorded EMPTY but treated it as invalid format, and
the pilot made no SSID changes. Align both reads with the empty return
classification. An existing getter returning undefined, null or an empty
string may precede the single planned configuration. None constitutes
evidence of association or proof of disconnection. Missing or throwing
getters and malformed MACs still prevent all changes. Keep both windows
and the original plan, without retries or a new permission.

#### Two-AP differential pilot (L, review candidate)

Only the pinned radio-cross deploy, no reopen. One guarded synthetic SSID
change per device after a complete baseline. Keep the same clients. Insert
AP-02 at (600,400). AP-01 and five subjects use PT-PILOT-A. AP-02 and
CAM-02 use PT-PILOT-B. Require two distinct radio MACs, valid ownership
and same-session readings 30 and 60 simulated seconds after the last change.
Both cuts must show A on every subject and B on the control, with matching
SSID readbacks. A blank reading never proves disconnection. Retain both
receiver lists separately for diagnostics. Overlapping lists cannot prove
admission. No automatic credit, traffic, IP, IoT or management claims.
Stop on custody drift or an ambiguous write. No retry. Operator owns review,
the disposable project's closure and recovery under the existing protocol.

Observe device and port power, link status, logical radio configuration
and global physical workspace coordinates on both APs and all clients.
Unavailable diagnostics remain null. Do not alter power, authentication,
range or radio settings beyond the single planned SSID per radio.

#### Conditional radio-discovery (L, proposed for independent review)

Single deploy of the pinned cross plan and its eight SSID changes. No open.
Retain the original two observation windows. Stop interventions on the first
positive indication, take a final observation 30 simulated seconds later.
Require affirmative power and link flags, EMPTY on all stations, zero networks
and zero receivers on both sides, and matching configuration before each
extra effect. Unknown or ambiguous data cannot authorize an effect.

Apply at most once per phase, in order, channel index 5 on AP-02 Port 1,
bounded integer physical displacement of CAM-01 toward AP-01, then a single
reset of associations on the AP-01 WirelessServer. No security, power,
module, hardware or credential changes. Bound both real and simulated waits.
Record intent and recheck ownership before each effect, never replay a write.
Record actual movement return, coordinates and channel readback. Reobserve all
eight after each phase. Retain unknown readings and never award verification.
The supervisor controls the disposable project and release after any failure.

#### Fixed-position radio-profile-only (L, proposed for independent review)

Question. With position, channel, power and both APs unchanged, does replacing
the factory current profile of CAM-01 make it join AP-01.

Variable. The current profile of CAM-01, written at most once after matching
readings 30 and 60 simulated seconds from the last SSID change. The planned
SSID and the measured AP-01 Port 1 MAC replace the factory ones. Every other
argument repeats the factory value. The key, user and password go empty.

Constants. Positions, device and port power, radio band, channel, network
type, AP broadcast and MAC filter, and the DHCP flags of all six clients. The
other five clients are controls. CAM-02 is also the factory reference. The
2811 has one pool and one cable, to Port 0 of AP-01. AP-02 has no uplink.

Falsifiers. NO_EFFECT after 120 simulated seconds with a working router path
rejects a sufficient profile change at this position only. It cannot reject
one that also needs closer placement, because no network was visible there.
CONTROL_CHANGED or a signal before the call denies that the profile was the
cause. NOT_ISOLATED reports a constant or a DHCP flag that did not hold.

Evidence. The return value, the SSID, the profile MAC and the current AP of
CAM-01 may repeat the write and give no credit. Record the router table and the
AP receivers as separate facts. SUBJECT_LEASE requires both, the same pool
address on CAM-01 and in one Automatic lease for its MAC, and CAM-01 among the
receivers of AP-01 and never of AP-02. LEASE_WITHOUT_RECEIVER and
SUBJECT_RADIO_ONLY report one without the other. Judge every cut after the
call. One changed control, constant or DHCP flag denies attribution even if a
later cut is clean. Any value unread since the SSID changes, or a router path
not up after the query, is INCONCLUSIVE. Never award verification.

Table. Twenty captures of three historical runs on Router0, Router3 and
Router4 show the same two header lines and only Automatic rows, for example
canonical-cp-scale-voice-20260915T193037865890Z-6a80b24626d4-precleanup.json.
No empty table was found. NO_LINES is therefore neither a failed query nor an
absence of leases. PARTIAL keeps its counts and labels without any credit.
NO_EFFECT needs both header lines. Compare each client's current profile
with the SSID read from that client in both cuts and record fixed labels only.

Signature. The IpcAPI help lists parameter types for
setCurrentProfileStringIPs without names. The Java reference installed with
the simulator (pt-cep-java-framework-9.0.0.0-docs.zip, WirelessClientProcess)
names all fifteen in the order of setCurrentProfile. The typed variant takes a
native MAC, and no script call with one has been measured here.

Authority. Recheck lease, document, custody and role after each journal write
and before the call and the single EXEC read. A receipt never authorizes an
effect. No fallback, retry, startup write, second open or second EXEC read.

### Check the factory profile before automatic local addressing

Risk L. Trial af749aea passed the profile comparison after 30 simulated
seconds. At 60 seconds it reported NOT_FACTORY and did not call the
setter. All clients went from no address to link-local addressing during
that interval. We do not know which profile field diverged.

Change only the two pre-intervention checkpoints to 15 and 30 seconds.
Preserve full factory equivalence, the gateway, the two SSIDs, five
controls, the single permitted profile write, all late observation times
and the final automatic lease comparison. No change to radio geometry,
security, port power or DHCP settings. No file open or replay.

If the earlier windows are eligible, test for a matching automatic lease
and AP receiver with stable controls. An echoed BSSID cannot establish
association. A failed precondition is an untested intervention. Use a
new build and trial. Exercise both exact deadlines and confirm that the
post-intervention delays and hold conditions still apply.

### Compare an early factory profile with and without prior discovery

Risk L. In the sealed zero trial the stationary subject detected network A
by SSID and radio MAC at two cuts after a single zero displacement request.
Five controls did not. The method returned false and there was no evidence
of association. Do not treat the return or a configured MAC as a connection.

Compare to the early profile trial. Add only one zero displacement request
for CAM-01 immediately after the eight SSID assignments, with intent, fresh
checks and a stationary position requirement. Preserve the 15 and 30 second
preconditions, both APs, the single DHCP uplink, five controls, unchanged
security, power and channel, and the original late observation windows.
Do not proceed to the profile unless a single observed network entry matches
both identifiers of A, all controls hold and no association is present.

Use one new isolated deployment. No retries or file open. Test the complete
module, authority loss and negative controls. Withhold a conclusion if the
profile cannot be applied. After application require independently matched
automatic lease, receiver, path and control observations before claiming
service. A comparison of two sessions does not isolate all sources of delay.

Before the zero request require a known empty network list for each
station, including the final in-memory recheck. Start the two 15-second
windows at the return of that request. Require exactly one network entry
on CAM-01 matching both A fields and none on the controls at every cut
through the conditional write. Record subsequent control drift. This is a
test of profile application after detection. It does not establish why
a network was detected.

### Compare a factory SSID path without writing a station profile

Risk L. In PQ, changing the common SSID left six station profiles on a
different SSID. PE failed near a profile call. Avoid that method entirely
in the factory control. Require AP-01, CAM-01 and its current profile to
agree at baseline and leave both devices on their original SSID. Never
record the SSID or security parameters. Withhold all radio changes if
baseline does not match. Keep the other six assignments, five controls,
router uplink and isolated DHCP pool. Observe before and after a single
zero displacement request on CAM-01. No power, channel or security
changes, no file opening or retry.

A matching automatic lease and independent receiver reading on A with
stable controls would support service on the factory path. Treat a prior
signal, unreadable field or divergent control separately. The experiment
alone cannot separate SSID choice from avoiding profile writes. Check
the assembled agent for excluded setters, then run the radio tests and
the full closed suite before a fresh export.

### Match AP-01 to the factory station profile

Risk L. Use radio-align only if radio-stock stops with a failed joint
comparison of the AP, client and profile labels. It asks whether AP-01 can adopt the
label that CAM-01 already holds, without any station or profile write.

Record a baseline matrix with the type of each component and its
equalities. Null means that one side was unreadable, never an inequality.
Never record a label. Continue only for one usable profile whose label
equals the CAM-01 SSID while both APs differ from it. Every other code ends
without a radio write. Stop codes include MODE_MISMATCH, ALIGNED, PROBE, CLIENT_UNREADABLE, AP_UNREADABLE,
CONTROL_UNREADABLE, PROFILE_COUNT, PROFILE_UNUSABLE,
CLIENT_PROFILE_DIFFERENT, CONTROL_NOT_DISTINCT and NO_SETTER.

Require the pinned authentication modes on AP-01 and CAM-01 to agree.
Observe 15 and 30 simulated seconds first. Any activity, gap or router path
fault withholds the write. Set the AP-01 SSID once and wait 30 seconds. If
no station joined, send one zero displacement request to CAM-01. Observe 30,
60 and 120 seconds later and read the automatic leases once. AP-02 keeps its
factory SSID and is the negative control. The other five stations are never
written. They may hold the same profile, so their joining A supports the
match and is not a failed control.

Keep detection and association apart. Require an AP-01 receiver, an
automatic lease for the station MAC and the same address on the station.
No activity at all is inconclusive. One session cannot separate the match
from elapsed time. Never award verification, retry or open a file.

### Ask all six stations once after the AP-01 match

Risk L. In the radio-align trial no station detected A in the 30 seconds after the
AP-01 write. After one zero displacement request only CAM-01 joined A and
got a pool address. The other five held the same profile and got nothing.
Test whether one request per station is enough for all six.

Keep the radio-align plan, baseline, waits, single AP-01 write and cut at 30
seconds. Before the write also require every station to hold the measured
label, one profile and the AP-01 authentication mode. A difference or an
unread part ends the trial without a write.

Then send one zero request to each station in plan order, one per turn.
Before each, commit the intent, read all eight radios twice and check
ownership, positions, profiles, the router path and both APs. A station that
was already asked may join A or be between states without holding the next one.
An association of a station not yet asked, any contact outside A, a changed
control or an unread fact holds all later requests. Drift or lost authority
ends the session. A request is spent before its call and never repeated.

Judge each station alone 30, 60 and 120 seconds after the last request. JOINED_A
needs the A receiver, the current AP, no AP-02 receiver and a pool address.
SERVICE adds a matching automatic lease from the single table query. ALL_SIX
needs service and three equal cuts for every station and stable controls.
An unread station IP blocks its pending request. A missing link or protocol
reading on either AP during any final cut prevents ALL_SIX.
A foreign lease or loss of the router path at any of the three readings
or after the query prevents ALL_SIX, even if all six leases match.
Other codes are SOME, NO_SERVICE, HELD, CONTROL_CHANGED and INCONCLUSIVE.

AP-02 is never written or moved. No station, profile, security, channel or
power write exists. There is no unasked station left as a control here, so
elapsed time is only bounded by the radio-align trial. Never award
verification, retry or open a file. Discard the project after any failure.

### Release each request on the previous station's response

Risk L. The first six-client deployment had six associations but two
stations shared an IP. The fixed-spacing alternative was exported only.
Compare directly with the original six-client schedule. Keep its topology,
order, single AP write, single request per station and final lease query.
Use the existing nonblocking scheduler. A local response requires two
consistent readings at least 500 simulated milliseconds apart with the
expected AP, receiver, DHCP and a unique pool address. Recheck the whole
confirmed group before each new effect. Do not store addresses in response
receipts. Hold remaining requests on conflict, drift or a missing response
after 90 simulated or 120 real seconds per client. The global deadline
still applies. Report actual final sample times relative to the last
request. A response releases work only. Service requires three final
cuts, six distinct addresses before saving and a complete router table.

### Run the same radio flow in one zone of the full plan

Risk L. The six-station bench joins one AP cabled straight to a router. Test
whether four stations also join and lease when that AP sits behind MLS3 and
MLS7 in VLAN 30, as in the full plan. Start only after radio-six ends with
ALL_SIX.

Cut the MLS3 zone from the pinned full plan: one AP, four stations, MLS3,
MLS7 and Router0, with three cables and three modules. Keep each retained row
and its order. Leave out phones, PCs, serial links, RIP, voice and the other
pools. Also leave out the AP address action, which has no channel on this
build. The pool still reserves the three AP addresses of the site.

Before any radio is read, require both ends of the three cables up with line
protocol and the VLAN 30 gateway address on Router0. An amber or dark switch
port is not ready. The path must hold for 60 simulated seconds without a
break, enough for two forward delays and one maximum age. Then compare the
hostnames, VLANs, access port, trunk modes and subinterface addresses with
typed getters. The pool, trunk VLAN lists and STP lines have no typed getter
here. IOS accepted them, and the receipt says only that. No getter gives the
STP state of a port in one VLAN, so the wait is time and light, not proof of
forwarding. After five minutes of real time without a ready path, end with no
radio reading or write.

Then follow the radio-six flow: baseline, equal stations, one AP SSID write
and one zero request per station. Repeat the settings check before the write
and before the only lease query. Every radio reading also reads the wired
path. ALL_FOUR needs service and three equal cuts for every station, an
complete table with no foreign leases and a ready path at every sample.
A path or AP fault immediately after either operation counts even if it
clears by the next timed sample. Other codes are SOME,
NO_SERVICE, HELD, CONTROL_CHANGED, INCONCLUSIVE and NOT_APPLIED.

Release each request on the previous station's response, as radio-six does.
Two consistent readings at least 500 simulated milliseconds apart must show
the AP, one receiver, DHCP and a pool address that no confirmed station holds.
Recheck every confirmed station before each new effect. Hold the rest on a
repeated address, a change, or no response after 90 simulated or 120 real
seconds for that station. There is no fixed spacing between requests. The
cuts still count from the last request. A slipped cut that reaches the time of
the next one, or a confirmed station that changed by any cut, prevents
ALL_FOUR. Response receipts hold no address.

At each of the three cuts also read the VLAN 30 MAC table of MLS3 once. This
reading is optional and passive, and this build has never measured it. Keep
labels and types only: AP port, trunk, other, several, none, unrecognized or
unknown. With one AP the answer is known, so this checks the reader before a
second AP relies on it. Router0 must show on the trunk, or no station row is
compared. An absent, opaque or contradictory table changes no outcome code.

There is no second AP, so nothing here tests how a station picks one. It does
not test 17 APs, 95 stations, distance or distinct SSIDs. Startup is never
written. Never award verification, retry or open a file. Discard the project
after any failure.

### Integrated CP-SCALE in one running process

Risk L. Keep the original 314 devices and 219 cables. The owner authorizes
one new private deployment even if the bridge AP management addresses or
an in-plan server remain unobservable. Those gaps still block acceptance.
Do not replace devices, activate V5, alter its registration, or reuse an
old grant or export. Only the full, freshly pinned deployment gets the new
steps. No reload. Keep SP-5 and the default entry point unchanged.

Adapt the seven-phone CDP observation, the response-paced IoT pilots and
the paired traffic probe. Refresh discovery once per owned voice switch
only if all 69 ports match and phones have neither a voice interface nor
a CDP neighbor. Recheck each group before changing it. Require fresh
address stability and three independent CME tables for registration.
A controlled call needs two identified phones observed through ringing,
connection and termination. Audio needs separate direct evidence.
Pin both traffic rounds before the first echo, preserve reply order and
account for losses in each direction. A warm success cannot erase a cold
loss. Keep intersite, inter-VLAN and server evidence separate.

Exercise ownership drift, partial replies, delayed convergence, duplicate
leases, changed identities, interrupted commands and stale observations.
Require exact independent review, process isolation, private inventory,
editor readback, monitor custody and a fresh trial before native effects.
Stop on an uncertain effect and reconcile the original evidence only.
Seal evidence, remove only the temporary module, verify restoration,
close the owned instance normally and confirm both exits and fault checks.
Leave acceptance to the owner.


### CP-SCALE voice convergence during deployment (risk L)

After the bounded discovery and control phases, require two consecutive
complete DHCP observations of the same 69 handsets and 107 wired clients,
at least 500 simulated milliseconds apart. Compare addresses in fixed
plan order against freshly owned devices. Keep values private. Record
elapsed times, counts and any duplicate readings. Drift resets the pair.
An unavailable clock or timeout withholds readiness. Preserve the final
readings and continue independent observations without replay.

Before considering a call, audit the same deployment's three ordered
CME tables against all bindings and current Vlan20 addresses. Require no
shared identity or address. Reopening a copy cannot qualify the original
session. This check gives no call or audio credit. Exercise permutations,
missing samples, clock faults, contradictory handsets and forged totals.
Review the integrated source and private closure path before LIVE work.


### Integrated IoT convergence

Risk L. For one authorized blank-origin full deployment, keep the 314 devices
and 219 cables. Assign the 95 stations by name round-robin to the sorted APs
of their own zone before discovery. Require an empty, disabled AP filter,
owned radios, one common factory client profile label and working uplinks.
Journal each allowlist entry, allow mode, filter enable, AP label change and
zero-distance request before its only call. Reacquire and read back each
effect. Never write a station profile or change an existing installation.

One station may be pending. Require matching current AP, exclusive AP receiver
and unique DHCP address twice at least 500 simulated ms apart. Recheck prior
stations before the next request and across three final cuts. Hold on conflict
or timeout (90 simulated or 120 real seconds per response). Compare each CCTV
lease by MAC and IP against the original router once after the save, keeping pools
distinct. Retain only named outcomes and counts. Missing capabilities or
evidence leave a partial result. Custody loss and uncertain writes stop
dispatch. Use the existing supervised discard procedure without replay.
Independent review and a fresh run are required before any LIVE claim.
AP management addressing and physical coverage remain separate checks.
A pending radio may lose carrier while joining. Recheck it without a second
request. Limit the phase to 90 minutes and reserve at least 30 minutes of
the trial budget for later work. A refused IOS read ends lease collection
with its own cause, after the other terminal observations and traffic.


### Closed intersite call routing (risk L)

Only the full CP-SCALE plan may append one directed VoIP peer for each
of six site pairs. Bind each destination to its pinned four-digit extension
range and voice gateway. Keep SP-5 and generic voice rendering unchanged.
Packet Tracer 9.0.1 help, `commandReference/2800_advip_12.4.html` and
`2800_advip_15.1.html`, lists the VoIP peer, destination pattern and
session target. Cisco's [H.323 guide](https://www.cisco.com/c/en/us/td/docs/ios/voice/h323/configuration/guide/15_1/vh_15_1_book/vh_h323_gwconfig.pdf)
documents the dial-peer prompt and wildcard syntax. Their behavior on
this exact build remains unmeasured.

Admit only the complete fixed sequence. Stop on a changed peer, rejected
command or unexpected prompt and never replay. Independently compare the
section, pattern and session target in the startup read. Missing, ambiguous
or conflicting fields block a peer claim. Require new two-ended call
observations for signaling, answer and termination. Keep audio separate.
Review the new command set, grant, tests and closure before use. Discard
only the owned trial on failure.


Offline replay checks the exact typed journal against the pinned assignment,
ordered intents, response windows, cuts and all three router comparisons.
A well-formed partial remains partial. The reader cannot independently prove
the simulator's MACs or addresses from redacted records.

### Integrated deployment memory and custody

The first trial at `cc8ced4c` ended in a native crash after two stable
observations of 107 wired clients and 69 handset addresses. Registration
was never read. The process peaked 36 KiB below the 5 GiB limit. The
thirtieth AP intent has no receipt. Keep that effect unresolved. No save,
replay or acceptance credit. Memory pressure is a hypothesis.

For the newly authorized trial, bind one network receiver per synchronous
inventory check. Compare its UUID against the owner at both boundaries,
resolve every device and port again and retain no native object across
turns. Test a network change at the final check. Use a fresh private
process, export and trial, with 8 GiB process and 10 GiB job caps for
deployment. Require 12 GiB physical and virtual headroom before launch.
Preserve the same plan, evidence requirements and controlled closure.

### Controlled memory and interrupted radio operations (risk L)

The second independent trial at `7be0287e` reached the 8 GiB process
limit during the second discovery. The first response had no router
corroboration. Both trials failed. The high water marks justify preventive
controls but do not identify the allocating subsystem.

For integrated deployments only, sample the retained Windows job under
the existing owner and cap checks. Record bounded, identity-bound process
and job peaks outside the lab mailbox. Escalate monotonically from normal
to warning (slow dispatch) to drain (stop at a cooperative boundary,
retain the journal and publish a terminal failure). Require fresh
supervision and fail closed on missing telemetry. Never interrupt an
in-flight native call, replay, save a partial project or force process
exit. Quiescence is separate from authorized owner cleanup and independent
proof of restoration. No change to V5, runner authority or the plan.

Reconcile interrupted AP and discovery journals read-only against trusted
digests and identities. Distinguish missing effects, requests and stable
responses without inferring registration or acceptance. Reject gaps and
mismatches. Test each threshold, stale supervision, in-flight transitions,
journal loss and both historical prefixes. Require independent review
and a new authorized native trial before claiming efficacy.

The private provisioner dot-sources `scripts/closed_memory_controls.ps1`
and calls `Set-ClosedMemoryControls $patch $new 'diagnostic'` after the
8/10 GiB cap checks, before script validation and sealing. It replaces
the reviewed monitor, driver and both driver pins in memory. Use only a
newly assembled controller. The profile must match the reviewed scope.
Keep diagnostics outside the module. The Windows job already provides
the cap measurements. A Rust or C allocator in another process would
not govern Qt allocations.

| Profile | Warn | Drain |
| --- | ---: | ---: |
| diagnostic | 50% | 65% |
| scale | 70% | 80% |

These provisional thresholds use the higher fraction of process and job
peaks. The monitor samples every 500 ms while the retained owner is valid,
records current private bytes and peaks in `monitor/memory.csv` when
archived, and publishes a session pulse every two seconds. The engine
accepts only the current or preceding slot, slows dispatch to at least
500 ms on warning, and preserves the short read-only save handshake.
A direct jump to drain stops admission immediately at the next check.
A synchronous native call can outlast the reserve. Keep the hard limits.

Seal the trace alongside the original observations. For an interrupted
pre-save radio phase with zero active job processes, run
`python -m scripts.closed_reconcile FOLDER --trial ID --sha256 DIGEST`
using the separately retained digest of `SHA256SUMS`. A consistent prefix
classifies the last operation only. A missing receipt or response remains
unknown. Preserve the spent grant and require independent disposition.

Independent review by the native memory reviewer found log writes before
drain, stale pulses hiding drain, inconsistent pulse selection at entry
and unchecked permit copies. The revised controls reserve the stop marker
before admitting work, move it before tracing, check drain first and bind
the issued, published and recorded permits byte for byte.

### Bounded IoT observations (risk L)

The supervised diagnostic gained 1,119 MiB over its first 40 AP writes.
Test the cost of repeated IPC walks on the unchanged full plan. In the
exclusive workspace, check full physical custody at probe, transition to
discovery, final cuts and router observations. Between walks require the
same network UUID and inventory counts, fresh pinned effect endpoints,
full target filter, journal and lease guards. Same-count substitutions
outside the observed radios can be detected later at the next full walk.
A mismatch stops dispatch. Keep no native wrapper between ticks.

Reject unexpected receivers during alignment. Check all AP receivers and
station association and address on positive samples and before each request.
While awaiting carrier or DHCP, inspect the pending radio first. Retain the
two timed samples, three full cuts and router comparisons. Inject drain
during actual observation and bound IPC reads with the full fixture.
Review the exact change independently before one freshly exported scale
trial at 70% warning and 80% drain. Preserve controlled closure, unknown
effects and no replay. Only matching LIVE evidence qualifies a station.

### Radio convergence and memory pressure after save (risk L)

The full trial timed out on station 39 with a link-local address. The
saved graph matched, then observation stopped at 570 of 821 on pressure.
Keep the physical plan, factory profiles, identities, two positive samples,
three final cuts, router proof and single-use journals. Reduce duplicate
radio reads within a synchronous sample only. During a wait, use bounded
adaptive intervals and capture redacted association, receiver and address
state independently. No native references cross ticks. Never replay a
request. A timeout is partial even when a later read finds a lease.

Under warning only, group up to eight already permitted read-only action
observations within 40 ms. Check supervision and context for each, stop on
a wait, phase transition or fault and keep the 500 ms warning floor between
turns. No mutation batching. Measure synthetic call counts, stall and
pressure faults, then independently review before a fresh authorized
export. Compare native memory and the full 95-client outcome in the
original session. Retain the same drain and saved/unsaved closure rules.

In the next trial separate AP selection from accumulated load. Visit one
station per AP per round in sorted AP order, still serially. This brings
the first client of the ninth AP forward from request 39 to request 9.
The first discovery intent identifies the schedule. Keep membership,
per-router row order, factory SSID, logical and physical positions and
the single zero-displacement call unchanged. Older journals retain their
original replay order. Check the target network list only on a stalled
response, with a ceiling of 17. Keep only categorical state and elapsed
times. After a pending timeout, permit one diagnostic DHCP table read on
that site's router instead of the three normal queries, only after save
and terminal clearance. Record the intent and result separately. Neither
a row nor its absence converts a timed-out request into a success.

### Isolate AP activation order and measure visibility (risk L)

The same motion sensor stalled as request 39 and request 9. At the
second deadline it had carrier, a link-local address, no receiver and
no target in the network list. The AP was activated ninth both times.
Keep creation and station order, profiles, filters, coordinates and
assignments fixed. Rotate only the AP setup sequence by eight places.
Pin this order in the first intent and replay both journal generations.
After a confirmed allowlist insert with carrier up, yield 20 ms to the
next turn. Preserve the full readback, slower waits on transition or
carrier loss, warning floor, single outstanding effect and drain rules.

At timeout distinguish empty and incomplete scans from a visible target
using only ordinals in the original sorted AP list and counts. Treat
unavailable or ambiguous scans as unknown. Check the same symptom on
the ninth station and track whether the failure moves. No scan can
qualify an association. Test altered schedules, scan contradictions,
interruptions, prior journals and bounded dispatch before independent
review. Require fresh authorization, native export, original-session
readback and clean closure. Preserve partial outcomes without replay.

### Attribute incomplete CP-SCALE observations (risk L)

The same sensor missed its AP after changing activation order. Its final
scan was empty. A router query checked only that station. Keep all effects,
station order, memory limits and success criteria. On timeout, use the one
authorized site query to compare the already stable stations of that site
and the pending MAC. Separate exact prefix matches from full corroboration.
Reject malformed, foreign or duplicate rows as evidence of a clean prefix.
Capture only counts, plan identities and categorical results. Check the
stock AP address surface against a wired positive control and compare
physical parent and channel observations without moving or retuning a
device. Missing APIs leave those diagnostics unknown. No SVI creation.

Three first echoes were lost in both trials. Compare the last router's
ARP entry for each affected destination immediately before and after
the original first-round probe, using scoped, one-shot read-only IOS
queries. Keep all fourteen probes, order, timestamps and losses. No
prewarming, retries, cache writes or causal attribution from a table
transition. Refuse on terminal or identity drift. Exercise failure and
success fixtures, reject altered evidence and preserve older journals.

The phone worker found all devices and refused an unfamiliar auxiliary
grid. Identify public columns and link endpoints before considering
a new layout. Counts alone never authorize UI input. Keep the same
three calls conditional on registration, peers, unique inventory and
owned views. Preserve withdrawal and cleanup. Independently review the
pinned candidate and controller before a fresh blank Windows trial.
The sealed topology has no Server-PT. Qualify that integration separately.

### Compare radios at the ninth discovery timeout (risk L)

The same motion detector previously timed out with 38 and eight stable
predecessors. The last attempt lost process exclusivity before discovery.
After verified closure, require a new reviewed grant, export, exclusive
Windows session and unchanged full plan. Keep the original stop, recovery,
memory, V5 and single-use rules. Do not resume the interrupted deployment.

If request nine expires, compare the pending pair with two earlier pairs
in that same timeout walk. Request six uses the same station model.
Request eight uses the adjacent AP on Switch9 in VLAN 30. Resolve fresh
owners, ports and filters. Record channel, band, network type, closet
comparisons, distance, scan visibility, receiver, association and address
class. Store no raw identifiers from the radio or physical workspace.
Preserve identity failures and mark unavailable getters unknown. Never
move a control, change a profile, restart, resend or add a router query.

Bind both controls to prior receipts in replay. Test missing, reordered,
foreign and contradictory samples and the unchanged positive path.
A stable control with an empty scan limits the interpretation of that
scan. A difference suggests a follow-up experiment. Neither result can
satisfy the 95-client lease check or explain a failure on its own.

### Qualify the original-session phone workspace (risk L)

One run showed duplicate addresses in six of thirteen settlement samples.
Two earlier runs withheld calls on a grid of 227 links. The owner approved
one new trial on the same plan. Keep discovery order, all voice gates,
one supervisor, custody, new export, single-use grants and controlled exit.
No call with any duplicate sample. Retain sample numbers and colliding
endpoint ordinals in plan order, without addresses or native references.
Preserve the six original ARP reads. Classify unreadable table shapes
without retaining terminal text, warming traffic or inferring causation.

For the new public layout require the exact 314 device identities, one
empty grid and 227 links. Verify every endpoint twice against the frozen
219 cables and eight radio pairs. Require all eight independently matched
leases. Pin layout and repeat checks for each phone and rescan. Refuse
missing, private, duplicate, ambiguous or changing inputs. Counts cannot
authorize interaction. Test the positive path as well as drift, partial
and stale measurements. Use only the three authorized calls after
registration and routing checks. Preserve paired frames, termination
checks, withdrawal and no replay. Any unresolved effect requires separate
reconciliation. Do not upgrade audio, service or topology acceptance.
