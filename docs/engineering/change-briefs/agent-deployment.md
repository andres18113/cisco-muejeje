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
| W1 device ownership and W2 lifecycle of links | 3, 4 | pending |
| W3 names and interfaces, W4 addressing | 3, 4 | pending |
| W5 router and switch CLI, W6 VLANs, trunks and routes | 3, 5 | pending |
| W7 endpoints and peripherals, W8 Server-PT | 3, 5 | pending |
| W9 recovery, reconciliation and cleanup | 3, 6 | pending |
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
