# First-party Packet Tracer agent implementation plan

**Goal** — Install a Cisco-Muejeje-owned `.pts` on a clean Windows profile and use
the existing MCP tools to observe and configure Packet Tracer without Mats2208
modules or untracked PTBuilder files. The first usable delivery reads a topology
with the window closed. The first mutation creates and verifies one disposable
device. Full replacement requires the workflow gates below.

**Status** — Implementation in progress. Risk L for the implementation because it changes
execution, authorization and evidence. This document authorizes no execution.
The planning change is documentation only.

**Baseline** — `cisco-muejeje-pts` on
`feature/first-party-pts`, clean at
`1750683ca7965b79ae72515148ac6050819794da` before the plan.
`cisco/main` and the merge base both resolved to
`3656667f1597207ccb80b85e6c4dad2a3be91357`. Recheck the implementation
checkout, instructions, branch, local environment and SHAs before editing.
Keep the agent work separate from ongoing SP3 commissioning.

**Scope** — One operator, one Windows host, one active Packet Tracer
9.0.1.0858 process and one Python controller. Use the existing Python package,
a conservative JavaScript subset confirmed on that build, the Cisco authoring
UI, pytest and the existing Node harness pattern. Exclude multi-user operation,
remote access, automatic ACL changes, new network features, historical evidence
edits and public distribution.

**Execution** — For agentic workers, use the superpowers:executing-plans skill with one writer. Track progress
with the checkboxes below. The [engineering standard](../standards.md) governs
delivery. The specifications and task ledger live together here.

## Specs

### Architecture and constraints

Choose typed native operations for the first slice. Python owns policy,
planning, admission, ordering, retries, verification and records. The module
owns native capability discovery, local execution guards, IPC calls and
receipts. Adding a new orchestration of existing primitives changes Python
only. Adding a native capability requires a reviewed module build.

| Boundary | Proposed owner and contract |
| --- | --- |
| MCP | `adapters/mcp/tool_registry.py` selects the backend once at composition. Keep public tool inputs and results stable where supported. |
| Application | `application/ports/packet_tracer_agent.py` declares `identity() -> AgentIdentity`, `dispatch(request: AgentRequest) -> DispatchResult` and `settle(key: RequestKey) -> DispatchResult`. No filesystem types. |
| Domain | Reuse the execution facts and replay rules in `domain/enterprise/`. Keep wire parsing outside the domain. Extend a fact only when an existing type cannot express the observation. |
| Infrastructure | `infrastructure/agent/protocol.py` validates messages. `mailbox.py` publishes and observes them. `session.py` binds identity, ownership and outstanding work. Paths here are relative to `src/packet_tracer_mcp/`. |
| Packet Tracer | `EXTENSION/agent/main.js` owns lifecycle and polling. `protocol.js` checks the envelope and orders admission. `operations.js` maps fixed names to reviewed handlers. Split further only for cohesive responsibilities. |
| Packaging | `scripts/build_agent.py` emits ordered inputs, a manifest and manual instructions. Cisco's authoring UI produces the artifact. Record its hash separately. |

The current `infrastructure/execution/product_channel.py` accepts JavaScript
strings. Migrate callers at the point where the operation and its arguments
are known. Never infer intent by parsing generated source. Keep the old
adapter isolated until its callers have migrated.

**Single-user mailbox.** Use a fresh session directory under
`%LOCALAPPDATA%\packet-tracer-mcp\agent\v1`, separate from the old bridge.
Keep the existing machine permissions unchanged. Record the operator's trust in
the local machine and the additional inherited writers in the setup guide.
Session IDs, hashes and self-reported builds do not authenticate a writer.
A process able to change the mailbox can influence requests or results.
Use only synthetic data in the prototype. Keep credentials out of this channel.
Preserve authorization at the host and require an explicit, local, bounded
arming action in the module before a mutation. The first arm permits one
specific operation and exact arguments, expires, and is consumed once. If the
native UI cannot support this, keep the prototype read-only and revisit the
authorization design before T5. Folder hardening is optional follow-up work.

### Requirements and acceptance

| ID | Required outcome | Acceptance check | Tasks |
| --- | --- | --- | --- |
| R1 | Independent build and startup | A clean checkout plus documented tools produces an import set without V5, V6, PTBuilder, undeclared globals or network assets. A clean profile loads only the new agent alongside bundled modules. | T1, T2, T9 |
| R2 | Known target | Wrong, stale, missing, duplicate or incompatible identity refuses dispatch. Record the exact module build, protocol, host version and session on new evidence. | T2–T5 |
| R3 | Closed operation set | Reject raw source, arbitrary method names, undeclared arguments, invalid paths, unarmed mutations and mismatched authorizations before IPC. Derive effect class from the registry. | T3, T5 |
| R4 | No silent replay | An admitted request starts its handler at most once in the declared session model. Neither a timeout nor a missing observation triggers another mutation. | T0, T3–T6 |
| R5 | Honest outcomes | Distinguish publication, admission, handler completion, partial native effects and verified state. A lost receipt or missing file alone proves none of the later stages. | T0, T3–T6 |
| R6 | Usable first slice | The normal MCP query returns the expected topology with no open webview. A disposable device is created once and independently observed. | T4, T5 |
| R7 | Supported workflows preserved | Every previously accepted fixture has an expected result and an owner. Each unsupported operation has an explicit refusal and migration decision. | T6–T9 |
| R8 | Secret isolation | Preserve S2-09, SP3 authorization, fixed transport and zero-effect refusals. No secret or executable payload enters the new mailbox. | T7, T9 |
| R9 | Operational improvement | Report identity, pending request, cause and next safe action. Demonstrate the resource and performance targets below on the same workload. | T4, T8 |
| R10 | Safe recovery | Restart, upgrade and rollback leave prior ambiguous work quarantined. Recovery requires no upstream module. | T3, T8, T9 |

### Protocol v1

Start with one request in flight, one operation per request, one evaluator
and no automatic transport switching. This deliberately excludes batches,
fire-and-forget and cancellation claims. Use a versioned envelope with an
opaque fresh session ID, a strictly increasing sequence, a unique operation
ID, a deadline, an operation name and a typed argument object.

```json
{
  "v": 1,
  "session": "a7b0123490cd43ef998a3339bec674e0",
  "seq": 1,
  "op": "bf81d49b011c429da8ca06049ec58417",
  "name": "topology.observe",
  "args": {},
  "deadline_ms": 1798318300000
}
```

The example is inert. Start the sequence at 1 after the handshake. Generate fresh IDs and deadlines at dispatch. Bound
messages initially to 1 MiB in UTF-8. Reject malformed or oversized requests
before execution. An oversized result after a mutation cannot undo its effects.

1. Publish identity and negotiated capabilities. Compare expected build,
   protocol and Packet Tracer version. Require a fresh handshake, a unique
   active session and exclusive controller ownership. Never infer shutdown
   from a stale heartbeat.
2. The host records the request identity before publishing a complete file
   from a temporary file in the same directory. Use repository path helpers.
   The agent validates the complete envelope, deadline, operation and local
   authorization. Reject stale sequences, gaps and conflicting IDs.
3. Serialize admission. Reserve the sequence in memory before invoking any
   handler, publish a matching claim, confirm its contents and recheck the
   request and deadline. An uncertain claim halts dispatch. Preserve the
   high-water mark for the entire session, including after cleanup. Reject reuse of an operation ID under a new sequence. A reset
   must start a new session that never scans an old directory.
4. Run one guarded handler. The receipt binds session, sequence, operation ID,
   operation name, request identity, protocol and build. Validate all fields
   before accepting it. Retry only publication of the same retained receipt.
   Report handler errors and possible partial changes explicitly.
5. A deadline after possible publication yields `UNKNOWN` unless stronger
   evidence exists. Treat missing, inaccessible and malformed records
   separately. Never infer `WITHDRAWN` or `EXECUTED_LATE` from absence.
   Block further mutations while unresolved. Permit only settlement and
   separately authorized observations. Record observed state separately from
   attribution. A later matching state alone cannot identify who caused it.
6. Retire settled inputs before claims. Preserve unresolved evidence across
   restart. After host loss, inspect prior work before opening a new session.
   Never transfer a pending mutation into the next session.

The guarantee assumes a single non-reentrant evaluator, unique sessions,
trusted local writers and ordinary filesystem behavior validated on Windows.
No exactly-once guarantee covers a crash between a native change and its receipt.
A handler can perform multiple native effects. Count handler starts and native
effects independently.

### Review focus

| Failure to generate | Expected observation | Owner |
| --- | --- | --- |
| Purge before evaluation, or failed removal after a response | No false execution claim and no second admission | T0, T3 |
| Duplicate publication after cleanup, reentrant timer or two controllers | At most one handler start and explicit refusal of the competing caller | T3 |
| Permission error reading a claim, truncated reply or lost receipt after effect | Uncertain outcome, no automatic retry, late receipt bound to the original request | T3, T4 |
| Host restart, stale session, mismatched build or window closure | No inherited authorization and no mutation from an old request | T2, T5 |
| Unknown interface, IOS partial acceptance or missing mail secret | No alternate port, no replay of accepted lines, zero unauthorized effects | T6, T7 |

## Tasks

Each row describes an independently testable increment. Commit IDs below cover offline implementations. Native gates remain separate.
T0 can ship separately. New-agent work starts at T1. T4 is the first useful
read-only delivery. T5 is the first guarded mutation. Legacy removal waits for T9.

| ID | Depends on | Scope | Specs | Commit |
| --- | --- | --- | --- | --- |
| T0 | Existing paths | Correct late classification and classic deployment replay in separate commits | R4, R5 | b5a4714, 0f0f17d |
| T1 | None | Build inputs, provenance and isolated harness | R1 | 1fdc11d |
| T2 | T1 | Prove module feasibility | R1, R2 | 1fdc11d (native pending) |
| T3 | T2 | Implement admission and recovery | R2–R5, R10 | 1fdc11d, 742b58a |
| T4 | T3 | Deliver the topology query and status | R2, R4–R6, R9 | 742b58a |
| T5 | T4 | Create and read back a single device | R2–R6 | 742b58a (native pending) |
| T6 | T5 | Migrate topology, endpoints, IOS and non-secret services | R4, R5, R7 | 742b58a (partial) |
| T7 | T4, before mail cutover | Preserve mail and qualify an independent replacement | R7, R8 | 742b58a (preservation only) |
| T8 | T6, T7 for full coverage | Measure performance and rehearse recovery | R7, R9, R10 | 42b7432 (offline) |
| T9 | T0–T8 | Qualify a clean installation and retire obsolete paths | R1, R7, R8, R10 | 1fdc11d (source kit) |

For each code task, write the named tests first. Run
`.venv/bin/python -m pytest -q tests/test_agent_<area>.py` with the actual
filename below. Show the expected failure against the previous behavior, implement
the smallest change, repeat to green, run affected suites, review the diff and
record the commit in the ledger. Keep native checks separate from pytest.

### T0. Contain current defects independently

- [x] In `tests/test_file_bridge_lifecycle.py`, replace the assumption that disappearance proves execution. Reproduce purge with no reply and preserve the real late-reply control. Update `FileBridge._cancel` in `infrastructure/execution/file_bridge.py` to return `IN_FLIGHT_UNKNOWN` on disappearance without evidence. Run all `tests/test_file_bridge*.py`.
- [x] In `tests/test_live_reconcile.py`, exercise the registered classic tool with a recording transport. Make a missing device, an uncertain link and an observation timeout each produce zero repeated commands, including IOS. Replace name-based resend in `pt_live_deploy` with bounded readback and explicit unresolved results. Preserve the Enterprise v2 route. Run that file and `tests/test_e95_link_transport_layout.py`.
- [x] Record that the legacy module can still repeat a request after failed deletion. Python containment cannot close TD-TRANSPORT-001 alone.

### T1. Build the smallest independent module

- [x] In `tests/test_agent_build.py`, assert that two builds from the same clean sources produce identical ordered input hashes. Fail on missing files, implicit globals, undeclared assets or upstream binaries. Inspect the import set and runtime dependencies, allowing historical references in documentation.
- [x] Write original `EXTENSION/agent/main.js` with startup, shutdown, identity and one read-only observation. Build the import list with `scripts/build_agent.py`. Record source origin, privileges, script IDs and manual export steps in `EXTENSION/agent/README.md`. Audit existing attribution separately before reusing anything.
- [x] Run the actual source under `tests/agent_engine.js` with fake Cisco objects, an isolated filesystem and no legacy globals. Assert startup and shutdown twice leave one timer while active and zero after cleanup.

### T2. Test the assumptions most likely to invalidate the design

- [x] Check signatures against Cisco's installed reference. Record edition mismatches. In `tests/test_agent_identity.py`, inject wrong build, missing capabilities, two live sessions and a prior-session response. Each must prevent mutation.
- [ ] After separate authorization, build manually in a clean Windows profile. Verify startup, one inventory read, file visibility between processes, script readback by ID, privileges and timer behavior with the webview closed. Record every observation against the exact artifact hash.
- [ ] Compare the loaded source with the manifest. If readback is unavailable, document the weaker build evidence and keep mutations disabled until an alternative is accepted. If file visibility fails, stop the mailbox design. A slow timer calls for measurement and tuning.

### T3. Implement and test the protocol

- [ ] In `tests/test_agent_protocol.py`, generate ordering, cleanup, replay, partial writes, restart and concurrent-controller faults from the review table. Count actual calls independently in the stub. Prove the legacy failed-delete case and a deliberately disabled sequence guard both violate the rule.
- [x] Implement the session, protocol and mailbox boundaries above. Define `RequestKey` as session, sequence and operation ID. Bind the complete original request to its receipt. Retain admitted IDs until session close. Cap a session at a proposed 10,000 admissions and refuse additional work until the session is closed and settled. Persist the last unresolved operation before dispatch. Implement `settle` without any publishing path for a new command.
- [ ] In `tests/test_agent_windows.py`, exercise two real Windows processes with held handles, delayed reads, interrupted publication and failed cleanup. Require zero duplicate starts and zero false non-execution claims across deterministic cases and 100,000 seeded model sequences. Keep minimal failing traces. A skipped Windows test remains pending.

### T4. Deliver observation through the public tool

- [x] In `tests/test_agent_query.py`, call `pt_query_topology` through the registered adapter. Compare empty, populated, Unicode, quoted-name and closed-window fixtures with the accepted public output. Refuse unknown build, stale session and oversized response.
- [x] Implement `topology.observe` and expose agent status through the existing diagnostic surface. Report build, session, pending ID, typed cause and next safe action without payloads. Select the agent explicitly. Never switch to legacy on failure.
- [ ] Qualify the same MCP query on the target host under separate authorization. Require an exact inventory match and zero changes. This delivery can remain installed for read-only use while later work proceeds.

### T5. Prove one bounded mutation

- [x] In `tests/test_agent_device.py`, test `device.create` for a duplicate name, wrong model, changed arguments after arming, expired approval, unknown receipt and restart. Expect zero effects on refusal and exactly one native creation for the accepted fixture.
- [ ] Implement the one-use confirmation and native handler. Use the existing deployment use case and a single-device plan. Verify the device by a separate `topology.observe` call. Preserve partial or conflicting evidence.
- [ ] With explicit authorization covering creation and cleanup, create one disposable device in an empty lab. Remove only the confirmed owned device and compare final inventory. Stop on ambiguity and preserve evidence for operator-directed recovery.

### T6. Migrate one operation family per delivery

- [ ] In `tests/test_agent_parity.py`, inventory callers of `ptbuilder_generator.py`, legacy helpers, `reportResult`, clipboard generation, raw tools and direct JavaScript sends. Record the accepted fixture and replacement for each. Fail if a production route silently falls back.
- [ ] Migrate device and link operations, then hardware modules, then endpoint addressing. Validate exact ports, restore prior power state on failure and retain duplicate-name refusal. Exercise inventory and link convergence after each family.
- [ ] Migrate IOS through bounded typed requests, keeping the prompt check and command submission together. Preserve the parsers in `infrastructure/execution/ios_terminal.py`. Run `tests/test_ios_terminal.py` plus pager, timeout, partial acceptance and observation fixtures.
- [ ] Migrate non-secret service, qualification, voice and security callers individually. Extend the local authorization design for a reviewed plan with explicit scope before enabling multi-device mutations. Keep clipboard output self-contained. Refuse `pt_send_raw` on the agent and document the compatibility decision before cutover.

### T7. Keep mail working during migration

- [x] Pin the current HTTP-only behavior in `tests/test_service_mail_integration.py`, `tests/test_sp3_fixed_transport.py` and `tests/test_sp3a_public.py`. Preserve [S2-09](server-pt-services.md) and the [single-operator host](server-pt-sp3b6c.md). A file-only mail attempt must stop before any effect.
- [x] Keep existing mail on its explicitly selected legacy deployment during development. The independent prototype reports mail unavailable. Do not require V5 for building or testing the agent.
- [ ] First evaluate a first-party authenticated HTTP adapter for typed mail operations under the existing contract. Preserve authorization, secret resolution before mutation, execution claims and evidence. If a split transport is necessary, obtain a separate contract decision before changing channel rules.
- [ ] In `tests/test_agent_mail.py`, verify expired authorization, closed window, lost replies, duplicate effects and canary secrets across logs, files and receipts. Require the normal public mail path to qualify independently of V5 before retiring the old route.

### T8. Measure and rehearse recovery

- [ ] Create `scripts/benchmark_agent.py` and `tests/test_agent_recovery.py`. Compare 1,000 empty round trips and ten minutes idle at 50, 100 and 250 ms polling intervals. Record p50, p95, p99, CPU, memory, UI responsiveness and total verified deployment time.
- [ ] Treat p95 below 150 ms, incremental idle CPU below 1% of one core and at most 10% slower verified deployment as proposed budgets. Use a small lab and the repository's representative CP-SCALE workload. Use trusted historical baselines only when comparable. Mark missing baselines unmeasured. Never install V5 to satisfy a benchmark.
- [ ] Rehearse failed upgrades and first-install rollback. Quarantine unsettled work, disable LIVE and preserve offline planning when no earlier first-party release exists. Otherwise restore the compatible previous agent and server pair. Never reuse an old session.

### T9. Cut over and close

- [ ] In `tests/test_agent_independence.py`, run a clean checkout with no legacy module, ignored reference files or cached state. Require install, startup, query, qualified mutations, diagnostics, upgrade and uninstall using declared inputs alone.
- [ ] Retire legacy components only after every caller has migrated or has an approved retirement. Update `README.md`, `NOTICE.md`, `EXTENSION/README.md`, installation, LIVE setup and TD-TRANSPORT-001. Keep historical evidence unchanged.
- [x] Publish a local build sheet, compatibility matrix and rollback runbook. Keep public distribution out of scope pending a separate decision on Cisco terms and provenance.

### Verification and stop rules

Run focused and affected checks first, then the local quality gate, full suite,
MkDocs and whitespace check. Use the checkout-local interpreter. Capture long
output in logs. Self-review the complete diff and trace every requirement.
After committing, verify a clean tree and the exact delivery SHA.

```bash
git rev-parse --verify 'cisco/main^{commit}'
.venv/bin/python scripts/quality_gate.py --base cisco/main
.venv/bin/python -m pytest -q -n auto --dist worksteal
.venv/bin/python -m mkdocs build --site-dir _site
git diff --check
# Clean delivery commit only
.venv/bin/python scripts/quality_gate.py --base cisco/main --delivery-commit HEAD
```

Stop before either gate if the base cannot be verified. Run exact-commit CI
for delivery. Hosted CI does not gate LIVE. Complete one bounded independent
review per L delivery before any native attempt. Record failures, correct
defects within scope and rerun affected checks. Keep native work within its
explicit authorization.

Each native attempt needs its own explicit scope, expected duration, isolated
host and cleanup agreement. Use the actual user path. Before mutation, prove
in the executing process the local interpreter and package origin, absence of
the retired namespace and absence of pytest. Capture build, session, authorization,
observations, cleanup and minutes per phase. For T2 budget 5 minutes for
preflight, 10 for authoring, 10 for observation, 10 for idle measurement and
5 for cleanup. Re-estimate after T1. T2 excludes topology changes.

### Migration inventory

Target source baseline `1750683`. Production paths below are relative to
`src/packet_tracer_mcp/`. The registry names describe implemented JavaScript
primitives. A primitive alone establishes neither Python integration nor
native qualification.

#### Route selection

At composition, select exactly one backend for the run. Route typed input at
the call sites below before producing JavaScript. If the agent lacks the
requested operation or its authorization, refuse before any native change.
Never parse a generated script into a typed request, silently replay it, or
switch to another transport after an ambiguous result. Preserve the original
readback and authority checks. Complete a row only after recording the paired
positive and negative outcomes on the exact approved target.

| Order | Caller and legacy dependency | Agent implementation and remaining decision | Acceptance fixture |
| --- | --- | --- | --- |
| 1 | `adapters/mcp/tool_registry.py` functions `pt_query_topology`, `pt_export_topology`, `pt_diff`, `pt_health_check` | Use `topology.observe` for the public query. Preserve formatted port strings. Before full export add typed interface, link state, cable and wireless evidence. Check empty, quoted, Unicode and closed-window snapshots. | `tests/agent_operations.js`, `tests/test_full_build.py` |
| 2 | Same registry, `pt_add_device` and `pt_add_link`, legacy `addDevice` and `addLink` | Map validated catalog entries into `device.create` and `link.create`. Require exact model, type, endpoint names, ports, local approval and fresh readback. Timeout and occupied-port cases must not repeat. | `tests/test_e95_link_transport_layout.py`, `tests/test_live_reconcile.py` |
| 3 | `pt_live_deploy` classic path, `infrastructure/generator/ptbuilder_generator.py` and `infrastructure/execution/packet_tracer_physical_runtime.py` methods `ensure_device`, `ensure_link`, `remove_device` | Split plan execution into single guarded requests with correlated evidence. Preflight every needed capability before the first request. Preserve Enterprise v2 manifest identity, existing-object ownership checks, PoE and exact link convergence. Generic device removal remains unavailable. | `tests/test_e95_packet_tracer_physical_runtime.py`, `tests/test_e95_deployment_manifest_store.py` |
| 4 | `pt_add_module`, `pt_install_modules_batch`, `ensure_module`, `factory_module_runtime.py` and `factory_module_preparation.py`, legacy `allModuleTypes` | Introduce `module.observe` and `module.install` only for empty root slots. Bind power-cycle permission explicitly. Reobserve model, slot and active ports. Nested slots, laptop card replacement and batch authority require separate contracts. | `tests/test_factory_module_occupancy_authority.py`, `tests/test_e95_module_readback.py` |
| 5 | `infrastructure/execution/configuration_runtime.py` endpoint methods and `enterprise_configuration_runtime.py` | Use `endpoint.static` or `endpoint.dhcp` on the exact port. Keep address and DHCP observers independent. Require typed observation of gateway, DNS, lease and protocol state before claiming existing acceptance. IPv6 is pending. | `tests/test_endpoint_address_observer.py`, `tests/test_endpoint_dhcp_mode_observer.py` |
| 6 | `ios_terminal.py`, `command_dispatch.py`, `shared/ios_config.py` and `enterprise_configuration_runtime.py` | `ios.query` accepts only three registered IDs. `ios.hostname` uses a typed setter. Preserve existing parser, completion and verification rules. Qualify IPC output freshness and pagination separately. No generic CLI input, automatic privilege escalation or broad configuration equivalence. | `tests/test_ios_terminal.py`, `tests/test_mutation_transport_ambiguity.py` |
| 7 | `application/use_cases/apply_acl.py`, `apply_nat.py`, related `pt_apply_*` tools and `enterprise_security_runtime.py` | Preserve authorization and domain compilers. Add explicit primitives per supported action, starting with a single non-secret configuration and exact state observer. Reject unrecognized actions before generating payloads. | `tests/test_acl.py`, `tests/test_enterprise_security_runtime.py` |
| 8 | `enterprise_service_runtime.py`, `service_qualification_probes.py`, `application/server_service_qualification/ledgered_transport.py` | Port non-secret services by family. Keep lease attribution, server identity, evidence provenance and transport pins. No mail scripts, credentials, references or user data in agent files. Keep S2-09 and SP3 HTTP unchanged until separately approved. | `tests/test_native_dhcp_product_node_flow.py`, `tests/test_sp3_fixed_transport.py` |
| 9 | `enterprise_voice_runtime.py`, `poe_delivery_runtime.py`, `poe3b_session.py`, `simulation_trace_runtime.py` and `typed_ping.py` | Define independent bounded observers before effectful calls. Preserve hardware authorization, call evidence, traffic limits, mode restoration and cleanup. Unsupported operations must refuse, including phone controls and simulator stepping. | `tests/test_e95_voice_call_operation.py`, `tests/test_poe3b_live_session_safety.py` |
| 10 | `pt_send_raw`, `pt_deploy`, `pt_generate_script`, project I/O, UI edits and screenshots | Never forward raw input to this agent. Audit public consumers before retirement. Clipboard output needs self-contained one-line source. File and UI operations require explicit scope and independent verification. | `tests/test_full_build.py`, `tests/test_module_boundaries.py` |

#### Repeat the inventory before retirement

Use the source checkout to refresh literal occurrences. Trace each match to
its entry point, including dynamically generated operation names. A textual
scan alone cannot prove independence.

```bash
git grep -nE 'lwAdd(Device|Link)|addModule\(|allModuleTypes|swapLaptopToWireless|configure(PcIp|IosDevice)' -- src tools scripts
git grep -nE 'reportResult\(|window\.webview|__mcpE6Claims|send_and_wait\(|\.enterCommand\(' -- src tools scripts
```

Keep targeted fixtures for every admitted workflow. On an agent-selected
run, use recording fakes on legacy send functions and fail if any are called.
Retain the old deployment separately until the required parity decisions and
new release checks are complete.

## Log

- **2026-12-26** — The operator requested an implementation plan for a first-party
  replacement and accepted the single-user mailbox context. No ACL migration is
  required for the prototype.
- **Design choices for review** — Typed operations, a serialized session, one
  bounded local confirmation for the first mutation, separate legacy fixes and
  unchanged mail rules. These are proposed decisions. Earlier abstract results
  do not cover cleanup, repeated publication or multi-effect handlers.
- **Evidence boundary** — The preceding review reproduced duplicate evaluation
  and misleading late classification offline. Offline builds, fault campaigns and adapter tests now exercise the real source. Native checks remain pending.
- **Team delivery** — The coordinator owned T0, T1 integration and T4. Native
  contributors owned T2 lifecycle, both T3 protocol boundaries, T5 device
  verification, T6 native operations and typed MCP integration, T7 containment,
  T8 fault schedules and T9 packaging. The independent API check used Opus 5.6
  High. The bounded review used Opus 5.6 Xhigh.
- **Scope** — The operator authorized isolated export and empty inventory
  observation in the current Windows session, including removal of the
  temporary module. Leave existing processes and workspaces untouched. No T5
  device mutation, permission change, distribution or mail contract change.
- **T0** — Reproduced repeat dispatch on absent, timed-out or uncertain
  observations and false late classification on purge. The focused run
  passed 68 tests with one Windows-only case pending. Old modules can still
  evaluate the same file twice on failed deletion.
- **T1–T9** — The standalone stdio server targets the new module explicitly.
  Its assembled script and simulated IPC passed a cross-process MCP query.
  The 100,000 seeded schedules covered cleanup, retained input, expiration,
  operator refusal, lost reply and restart. They observed 66,841 permitted
  creations and no extra or missing effects. These are synthetic results.
  The module is a candidate for native qualification. No switch of the
  production server or removal of existing mail behavior is included.
- **Review corrections** — A terminal read error now releases the observation
  slot. Ambiguous mutations remain quarantined. A validated refusal before
  the first effect remains a refusal even if the handler started. Device
  creation distinguishes a pre-publication failure from an unbound receipt.
  Classic deployment distinguishes a missing device from an unavailable
  observation without repeating configuration. Regression tests reproduced
  these cases before correction. No new independent review of the fixes.
- **Verification history** — A documentation privacy failure was corrected.
  One SP3 mail case returned UNKNOWN during a concurrent suite. Six isolated
  runs on each revision passed. Delaying the simulated responder reproduced
  this outcome on the base and feature revisions. The original cause is
  unconfirmed. The repeat suite uses fewer workers and the same deadlines.
- **Legacy test simulator** — The concurrent suite observed an empty reply.
  Holding the simulated writer open before its first byte reproduced the
  failure on Linux. The simulator now publishes closed replies atomically.
  The Windows sharing assumption stays under separate held-handle tests.
  No production bridge change for this finding.
