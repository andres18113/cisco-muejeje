# SP-4 · HTTPS and server lookup by name

**Step 2b · Measure after switch convergence.** Base `cisco/main` at
`68ac337980b2c84c75644c7986b4c1654efe402e` (PR #1), branch
`feature/server-pt-sp4-https-dns`. Step 1 added the brief.
The planned work affects the public service contract and native evidence.

Each selected fixed-address PC must find the intended server with `nslookup`
and retrieve this run's page over HTTPS by IP and by name, locally, across
VLANs and across sites. Include HTTP coexistence and a reusable name check.
Exclude mail traffic (SP-3), new DHCP layouts, certificate or encryption
claims, and changes to sealed records. No SP-2 permission carries forward.

## Specs

Keep the plan's R1–R10 identifiers. The checks below are prospective.

| ID | Requirement | Acceptance check |
| --- | --- | --- |
| R1 | Verify HTTPS by IP, then by hostname after that PC's IP fetch and exact lookup both pass. | For every selected pair in HTTPS-01–03, record ordered requests, URL, actual client mode, fresh page and release. Break either prerequisite and observe no dependent dispatch. |
| R2 | Distinguish HTTP only, HTTPS only and both on the server. | Read both switches in each state. HTTPS-04 works with HTTP off, HTTPS-05 shows two independent requests in their respective modes, HTTPS-07 observes HTTPS off. A missing reading or wrong mode cannot pass. |
| R3 | Publish a fresh identifier per execution and server in its shared HTTP/HTTPS page. | Run the same intent twice. Reject prior, default, empty, other-host and pre-request content, even at the correct URL. Check the identifier and mode separately. |
| R4 | Read the PC's configured resolver and require the exact planned address for the queried name. | Accept only a fresh answer from the planned resolver with exactly the expected address set. Fail a different or extra address. A resolver header, echo, stale window or another client's answer cannot satisfy the lookup. |
| R5 | Make native `nslookup` opt-in and separate from legacy `ping`. | Replay the probe's three raw cases. Inspect the command trace for each option. A missing command or unreadable result records why and stops qualification. Never substitute one check for the other. |
| R6 | Preserve a reason and the complete sanitized reading for every attempted check. Account for every selected pair. | Generate all four outcomes below and dependency blocks. Reload the durable record and compare identities, outcomes and causes with the public result. A missing or duplicate row cannot pass. |
| R7 | Confirm each required network path before service traffic. | Remove or obscure each VLAN, access port, trunk, gateway or forward/return route in turn. Require fresh evidence for applicable hops, zero affected service requests and a named blocker for each skipped check. |
| R8 | Share one opt-in name-to-server binding across HTTP and HTTPS, reusable by SP-3. | Resolve the intended server and record in the domain plan. Missing, conflicting or wrong-target records refuse the entire invalid intent before effects. Verify identical decisions for both protocols. |
| R9 | Use the registered `pt_apply_enterprise_services(intent_json, deployment_id, packet_tracer_version, run_label)` and production defaults. | Capture the four inputs, verified deployment, actual handler, effective device and service catalog identities, matched admission evidence and reloaded output. Reject a substituted catalog, foreign build or direct use-case call as acceptance. |
| R10 | Without the new options, preserve accepted plans byte for byte, including ping, request order and IDs. | Compare serialized plans against the base across legacy fixtures. Replay sealed SP-1 and SP-2 evidence read-only and run their offline suites. Include unchanged refusals and the existing DHCP limits. |

**Observation rules (R6).** Verified means fresh evidence meets the expectation.
Failed means a fresh observation contradicts it. Inconclusive means the check
ran but its reading cannot decide, including unfamiliar wording. Non-observable
means no usable observation was available. A blocked row names its unmet
prerequisite and has no attempted outcome. An unreadable reply never proves a
negative. A failed branch cannot erase an independent result.

**Design.** Put opt-ins inside the intent. Keep binding and dependencies in
the domain compiler, sequencing and effect guards in the application, and
native capture, parsing and owned-client release in infrastructure. Reuse
the registered adapter, operation ledger and durable record. The base catalog
reports HTTPS client behavior as unknown. Use the sealed probe to bound any
default admission to observed behavior. Stop if the defaults cannot admit the
requested profile. Record probe observations and public acceptance separately.

### Fault model and proof

| Source | Generate before implementing the corresponding behavior |
| --- | --- |
| SP-1 routed checks and R4, R7, R8 | Missing or inconsistent bindings, wrong resolver, incomplete paths in either direction and reordered client dependencies. |
| Unmeasured command format and SP-2 E20 | Absent command, cut, duplicated, delayed or stale replies, unexpected wording and crossed client windows. Derive valid syntax only from the probe. |
| Shared page store and Packet Tracer's ambiguous negative response | Old markers, swapped hosts, mode mismatch, wrong switch state, missing release, refusal and slow response. |
| SP-2 E28, S30 and the bridge timeout contract | Lost reply before or after an effect, expired budget, interrupted cleanup, changed windows, duplicate launch or close, missing authority or mismatched evidence. |

Generate permutations at 2, 20 and 200 simulated PCs on one and several
VLANs. Exercise accepted and refused inputs, each outcome and every blocked
edge. Check the reader and planner in isolation, then the registered handler
with injected observations. Demonstrate new rules failing on the prior
behavior and retain positive controls. Keep full sanitized traces on refusal.

### LIVE work order · SERVER-PT-SP4-04

**Approved scope.** The user authorized SP-4 execution and necessary repeats under these controls. Each repeat needs a new, recorded allocation. Never reopen a spent attempt. One measurement probe
and two acceptance episodes, each in a fresh disposable lab. Freeze the
topology, client list, commands, input hashes and budgets before launch. Validate ceilings with offline traces first. Reserve amounts are
included in the caps and available only for release and cleanup.

| Stage | Expected minutes | Maximum minutes | Maximum operations | Protected minutes / operations |
| --- | ---: | ---: | ---: | ---: |
| P · measurement | 10–15 | 30 | 600 | 5 / 60 |
| E1 · one site | 20–30 | 60 | 3,200 | 10 / 200 |
| E2 · three sites | 30–45 | 90 | 4,800 | 15 / 300 |

Count wall time from opening through retirement and every engine dispatch,
including failures. Cap each wait at the remaining allowance. No transfers,
extensions or retries of uncertain effects. Charge one durable attempt per
stage before launch, keyed to the campaign and stage across restarts and
source changes. A failed, interrupted or ambiguous attempt is spent.

**Before LIVE.** Reproduce each defect offline and test the correction.
Use native Codex agents for parallel implementation work where useful.
Require a bounded adversarial Claude PASS on the candidate before launch.
If a run stops, report the cause, preserve the record and address it under
the existing authorization. Review any correction before the next launch.
Report scope, source, duration and limits. No separate closing audit.

**Before each launch.** Verify explicit approval covering that stage, clean
published commit and tree, passing affected Linux and Windows checks and
local gate on that source. Hosted CI is separate. Use an otherwise idle
host, build `9.0.1.0858`, fixed `file` channel, empty baseline, owned process,
mailbox and workspace. Prove the local virtual environment and package origin
in the mutating process and exclude the retired namespace and pytest. Refuse
uncertain identity, ownership, budget or evidence before effects.

1. **P** uses one Server-PT and two PCs. Capture raw command windows for
   a valid name, a nonexistent name and a stopped DNS service. Restore and
   verify DNS. If `nslookup` is unavailable or unreadable, stop, seal and
   bring the decision to the user. Otherwise try HTTPS with HTTP on and off,
   recording both switches, mode, page and release. P cannot establish
   public support.
2. **E1** requires a usable sealed P and completed offline proof. Use two
   VLANs with PCs on both and three web servers (HTTP only, HTTPS only,
   both). Confirm an HTTP fetch on the HTTP-only host. Cover same-VLAN
   HTTPS-01 and routed HTTPS-02 by IP and name,
   HTTPS-04 and HTTPS-05, then wrong-domain HTTPS-06. Run HTTPS-07 last.
3. **E2** requires a sealed, passing, cleanly retired E1 on the same acceptance
   source. Run HTTPS-03 by IP and name and repeat HTTPS-06 from each of three
   sites. Require evidence from every selected PC.

**Controls.** The tool enables listeners. Record fixture changes to disable
HTTP for HTTPS-04 and HTTPS for HTTPS-07. The fixture issues the disabled
HTTPS request so the tool cannot re-enable it. For HTTPS-06, use an isolated
wrong-name control after the same PC's positive check. Preserve the production
DNS gate and R8. A skipped request proves nothing. For either negative,
record an actual bounded observation of whether expected content arrived.
Receipt fails the control. Absence alone cannot distinguish refusal from delay.

**Close every attempt.** Stop dependent work on uncertainty. Release owned
clients, restore the lab and retire only the owned session through the guard.
Allow at most one close, no forced exit or repeated prompt answer. Record
residue, exit and fresh process, mailbox and coordination observations. Seal
successes and stops in separate immutable archives with a SHA-256 manifest
covering approval, work order, attempt, commit/tree, environment, inputs,
checks, raw sanitized observations, operation ledger, minutes by phase,
result and cleanup. Verify the seal before advancing. Missing evidence or
unconfirmed cleanup prevents passage.

## Tasks

| Task | Specs | Commit / state |
| --- | --- | --- |
| 1. Open the brief and prospective work order | R1–R10 | `0352b7a` |
| 2a. Prove the probe controls offline, self-review and close the initial findings | R1–R10 | `64b1054` |
| 2b. Measure and seal P under the user's approval | R1–R7, R9 | Three stops sealed, fourth allocation prepared |
| 3. Derive the opt-in reader and its generated tests from P | R4–R6, R10 | Pending |
| 4. Add HTTPS by name, freshness and release checks | R1–R7, R10 | Pending |
| 5. Share the server binding and prove pre-effect refusals | R4, R7, R8 | Pending |
| 6. Run offline scale, compatibility and registered-path proof, then self-review the complete diff | R1–R10 | Pending |
| 7. Run E1 then E2 under explicit authorization and verify both seals | R1–R9 | Pending |
| 8. Close regressions, record limits, run hosted checks once on the delivery commit and report gaps | R1–R10 | Pending |

## Log

- **2026-12-25.** The user requested a new branch from merged main, step 1,
  review before Packet Tracer and an explicit question before the first run.
  The fetched merge tree is `32978d079797de467597fa453b3853089aa4dcf5`.
  The local plan supplied no numeric budgets. The estimates above need offline
  validation. The one review precedes measurement, so later capture-derived
  code needs its own tests and self-review. Record exactly what the independent
  reviewer saw. No independent review, native attempt or support claim yet.
- **Step 1 evidence.** The two documentation suites passed (12 tests).
  MkDocs built the brief with two pre-existing CP-SCALE link warnings.
  The local quality gate selected no Python files. Runtime tests and native
  verification apply to later increments.
- **Step 2a design.** The user approved offline preparation. Start
  at `0352b7a`. Rehearse P on the isolated Node engine with the production
  ledger, topology, endpoint, web and release paths. Reuse the Q1 wiring
  with static DNS on both PCs. Capture good and missing names on PC1 and
  query the good name with DNS off on PC2 to avoid a warmed cache. Restore
  DNS before HTTPS. Use opaque simulated bodies to test attribution and
  completeness. Keep the grammar open until native capture.
- **Authorization update.** The user approved necessary SP-4 runs, with
  time, cost and quality as priorities. P uses campaign `SERVER-PT-SP4-01`,
  episode 1, stage `SP4-P` on the branch above. Charge one opening with
  540 operations and 1,500 seconds. The qualification uses at most 1,200
  of those seconds and protects 60 operations and 300 seconds inside it.
  The campaign keeps another 60 operations and 300 seconds for cleanup.
  Use the fixed commands `nslookup web.sp4.test`, `nslookup missing.sp4.test`,
  then `nslookup web.sp4.test` on the second PC with DNS stopped.
  Use the existing qualification and commissioning commands with an owned
  blank launch, verified source and one graceful retirement. No forced close.
- **Closure decision.** Run the full offline SP-1, SP-2, Voice, Printer and
  CP-SCALE suites and verify the historical service seals on the final source.
  A CP-SCALE repeat remains the user's decision after E2 passes. It requires
  a separate disposable lab, work order, budget, explicit target and SHA
  authorization and seal. Leave the original lab untouched. No other native
  regression is planned. Limit support to measured profiles.

- **First P closed.** On `64b1054`, all three VLAN 1 ports were still
  listening after two samples at 4.214 seconds. No lookup or web request ran.
  Campaign `SERVER-PT-SP4-01` closed cleanly after 44 operations. Its sealed
  index is required before opening the next campaign.
- **Second P allocation.** The user authorized necessary repeats after a
  passing adversarial review. Use `SERVER-PT-SP4-02`, episode 1, with the
  same fixture, commands and caps. Allow one readiness observation of up to
  181 calls and 120 seconds, including the existing conditional simulation
  clock extension. Only a fresh complete forwarding sample for all three
  access ports permits lookup. Expect 268 operations for the experiment.

- **Second P closed.** On `5cc029f`, the three ports forwarded after 12
  samples. Positive and missing names both returned complete answers.
  With DNS stopped, the PC reported two 15-second timeouts and had yet to
  return its prompt on read 12. No web request ran. The campaign closed
  cleanly after 104 operations. Require its sealed index for the next launch.
- **Third P allocation.** Use `SERVER-PT-SP4-03`, episode 1, with the same
  commands, targets, forwarding gate, limits and reserves. Send each command
  once. Keep 12 reads for each ordinary lookup. For the stopped service only,
  allow 48 reads spaced two seconds apart after the first, under the stage
  clock. Require a complete attributed window. Plan 304 experiment operations.

- **Third P closed.** On `a2bca68` all three ports showed forwarding at
  29.869 seconds. The auxiliary read crossed the 30-second group boundary
  at 31.626 seconds. The gate refused the observation. No lookup ran.
  Cleanup was verified after 84 operations. Require its sealed index.
- **Fourth P allocation.** Use `SERVER-PT-SP4-04`, episode 1. This single
  VLAN gets one observation window covering the switch and auxiliary read.
  Keep the existing total of 120 seconds and 181 calls, capped by the ledger.
  Sample at most 120 times, one second apart, with no extension. Keep the
  third allocation's fixture, commands, evidence requirements, 304 planned
  experiment operations, caps and reserves.

### WEB-05 incident and containment

Two disposable WEB controls lost contact around HTTP disablement on build
9.0.1.858. Windows recorded matching native access violations for both.
The second acknowledged the setter, then lost the server read before
any client request. The failing method remains unknown. Both scripts attempted
page reads on a potentially disabled handle. Retire both scripts.

Under the existing execution risk, require a typed true flag from the selected
listener before accessing its page in product and qualification scripts.
Disabled is a contradiction of required enablement. Unknown is unobservable.
Do not switch a listener on as a side effect of checking it. Exercise generated
scripts against disabled, malformed, throwing and enabled handles for each
protocol. Preserve shared storage and independent HTTPS operation. No new LIVE
while the crashed lab is held. WEB-05 cannot pass from a missing response.

Both attempts ran on `a82e9d0` on 25 December 2026. The times below are
Bogotá file write times from the command recorder, not native fault times.

| Attempt and local archive ID | Last confirmed result | Missing result |
| --- | --- | --- |
| WEB-C01 `4f787bcbc028d553851a6a803939a7cf` | HTTP content and mode verified, client released, server checked at 18:48:35 | Combined listener change and read at 18:48:44 |
| WEB-C02 `22724108c07799495961fbb0efe76043` | Both listeners on, then `setEnable(false)` acknowledged at 19:04:47 | Separate identity, flags and page read at 19:04:54 |

The first process logged Windows event 1000 after dialog handling, with
exception `0xc0000005` at `PacketTracer.exe+0x19ae2c4`. Its local Windows
exception record reports a near-null read. The event does not establish the
time of the original fault. The second process logged event 1000 at
19:15:15 with the same build, exception, offset and near-null read. The OS
reported no remaining Packet Tracer processes at 19:16:22. Neither
attempt established restoration in the crashed session. Both Packet Tracer
logs contain 128 encoded records. No readable native method trace was
available. No dump was uploaded.

The leading suspect is reading the disabled HTTP handle. A delayed effect of
switching the listener remains possible. SP4-P04 observed flags and served
the expected page via HTTPS with HTTP off. E1 also used the enabled HTTPS
handle in that state. Neither path requires reading through the disabled
handle. The earlier Q1 HTTP-off request timed out with no same-mode positive
control. Record WEB-05 as inconclusive. Any future control must use flag
readback, a positive control and an independent client observation. Do not
reproduce the suspected unsafe getter to isolate the native fault.

### Cross-branch transport and listener regression

From SP-4 `7bc81bb` and SP-3 `ec53fc1`, the shared follow-up closes a
second mismatch at the admission boundary. Both a file selection with
HTTP provenance and an HTTP selection with file provenance were admitted
when the injected runtime fingerprint matched the manifest. Require an
asserted deployment channel to agree with the fixed selection before
retaining E5, resolving credentials or applying any action. Keep the
file-only SP-4 and DHCP rules and authenticated HTTP secret rules. No
combined execution inherits a grant from the other channel.

Twelve offline cases exercise independent HTTP and HTTPS listeners,
distinct or shared service handles and page tables. Each case checks the
actual handle and native operations, fresh address and name requests, and
release. Swapping the two process mappings failed all twelve. The separate
WEB-C03 control on the SP-3 candidate confirmed fresh HTTPS content while
HTTP was disabled. The HTTP-off request timed out and remains inconclusive.
