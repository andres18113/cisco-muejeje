# SP-3 · SMTP and POP3

Starting point `07135c832224e24d20fb9b1382705497d52a3261` on
`feature/server-pt-sp3-mail` in the `cisco-muejeje` checkout.
The SP-4 branch is still separate from main. This change covers fixed PC-PT
clients, a dedicated Server-PT and the four-input registered
`pt_apply_enterprise_services` tool. Keep existing services, the default
unqualified mail fallback and historical evidence intact outside measured
scope. Exclude internet mail, external accounts and claims about encryption.

The incident follow-up starts at `ec53fc15506d7313658d79ec61ba261e5c93e068`
on the same branch. Treat transport admission, evidence and execution as
high risk. Keep historical archives immutable. Exclude changes to the
deployment identity contract, cross-channel product admission and
promotion of unqualified mail capabilities.

P0 starts at clean `f2353d6d22608cd2174b1aa9fe9b885ecffed9bc` in this
checkout. Evidence and resource lifetime are high risk. Investigate offline
before any integration. Exclude new grants, speculative IPC calls, credential
readback, changes to seals and private process exit as product cleanup.

The parallel architectural investigation starts from clean `e54e466` on
the SP-3 branch. Treat the evidence and proposed process boundaries as high
risk. Limit the work to research, a compile-only SDK fixture and offline
plan enumeration. Exclude new connections, product changes and LIVE work.

The P0-C multiple-message study and P0-A Windows preparation start at clean
`f8d6488` on this branch. Treat potential evidence and reader boundaries
as high risk. Use only offline test models, production plan compilation,
the existing simulated engine and owned synthetic Windows controls.
No Packet Tracer session, account credentials, listener, bridge mutation,
production reader, claim change or qualification. Java stays secondary.
The one compiler correction in scope preserves the requested recipient
when multiple PCs share an account. Keep public schemas, pair selection,
configure-only behavior, service gates and all effect rules unchanged.

The P0-A1 work order, reservation investigation and secondary SDK trial
start at clean `4745d28621874b07bd64cef17f48640be67b43a4` on the SP-3 branch.
This high-risk evidence work prepares one bounded structure experiment
and evaluates P0-A2. Execute only offline probes here. No production
claim release, live observer, listener grant or transport change.

## Specs

| Case | Evidence required |
| --- | --- |
| MAIL-01 | Observe enable flags, domain, account identity and client fields. PC1 sends one identified message. Confirm fresh delivery on the intended server and the same message retrieved by PC2. |
| MAIL-02 | Require the same observations across sites. Confirm endpoint addressing, gateways, links and both forwarding paths before traffic. |
| MAIL-03 | Derive accounts and explicit pairs or a sorted ring. Account for every selected client and planned pair. Check sizes 1, 2, 20 and 200 offline. Bound native claims by the measured population. |
| MAIL-04 | Use an isolated synthetic account with a deliberately mismatched credential. Require an observed failure to claim rejection. Silence is unobservable. |
| MAIL-05 | A missing recipient cannot pass delivery. Refuse an undeclared binding before effects. Exercise an absent mailbox separately in the disposable lab. |
| MAIL-06 | Inject stale, duplicated, mismatched and lost responses. No false success. Reserve before dispatch. Never automatically resend or repeat a retrieval after an ambiguous effect. A later read cannot clear uncertainty. |
| SEC | Resolve opaque references in memory before changes. Use only authenticated HTTP for sensitive operations, with no channel fallback. No credentials in intent, files, logs, results or evidence. Check raw and escaped canaries. Never read stored passwords or collect unrelated mail. |
| OBS | Keep configuration, SMTP and POP3 distinct. Match run, pair, sender, intended receiver, subject and body. Require a fresh, recipient-bound native observation. A command return, empty mailbox, timer or server-only match cannot prove retrieval. Missing evidence stays UNOBSERVABLE or the existing typed equivalent. |
| WEB | Recheck WEB-01 through WEB-07 against the SP-4 seals and public path. Verify protocol mode, fresh marker, identity, switches and release. Test disabled listeners separately, and refuse conflicting shared content before writes. Do not infer rejection from a timeout or claim TLS properties. |
| SP4-F01 | Refuse selected SP-4 checks outside their measured file channel before any E5 or E6 effects. Preserve legacy HTTP admission. |
| WEB-08 | Audit active native page accesses at both starting tips. Exercise switched-off siblings, aliasing, fresh client mode and release. Independently repeat with flag-only reads after HTTP is disabled. |
| CH-01 | A channel asserted in the observed deployment fingerprint must match selection before secrets, retention and effects. Exercise both contradictory selections, both mixed plans and a second invocation against the original deployment. Keep standalone and legacy fixtures. |
| CH-02 | Specify a future same-deployment handoff. Leave all existing single-channel checks in force. Use static IPs for independent mail testing. |
| MAIL-07 | Grade the SMTP acknowledgement, server copy and recipient event separately. Use the P06 counterexample, lost replies, corrupt fields and generated faults. No credential or raw message data in evidence. |
| P0-A | Replay P01, P04, P05, P06 and C03 unchanged. Trace PC-side reads in the installed IPC reference and runtime. Require target PC and account, exact sender, recipient, subject, body and run identifier, post-action freshness, clean baseline and multiplicity. |
| P0-B | If the reader is insufficient, separate listener registration, activity, deactivation, removal request, release proof, late events and retained state. Exercise duplicates, delays, foreign, stale and cross-run events, lost replies, partial registration, exceptions, unknown release, cancellation and deadline. |
| P0-C | Require documented implementable observation and safe in-session cleanup together before P1. Keep public mail blocked if either is unknown. Preserve positive private observations without converting them to production evidence. |
| P0-D | Compare the native mail browser and Java extension SDK against the existing contract. Verify the documented signatures offline, enumerate directed workloads on three PCs and identify a discriminating test for each remaining gap. Keep both P0 and P1 BLOCKED without new evidence. |
| P0-C.1 | Group only the planned pairs by recipient PC and account. Model one fetch per group. Require an exact complete server copy before fetch and an exact new client multiset afterwards. Generate missing, duplicate, foreign, stale and reordered rows, wrong identities, lost replies and unsafe cleanup. Keep unresolved sends quarantined. |
| P0-C.2 | Exercise repeated sends with the existing simulated engine. Distinguish compiled intent, attempted effect and observation. Quantify which workloads need a new settlement contract. Do not retry or free a claim. |
| P0-C.3 | Retain recipient identity from each compiled pair. Generate shared accounts, case variants, permutations, explicit and default pairs. Every recipient row must identify the requested PC even when the address is ambiguous. |
| P0-A.1 | Prepare Windows UI Automation on synthetic owned controls only. Check ownership, decoy separation, password exclusion, completeness limits and teardown. Model identity drift, cancellation and failed cleanup. No real inbox or text capture. Keep Java secondary if ownership or coverage is insufficient. |
| P0-A1 | Bound one future empty-view observation on the target and decoy. Define its ownership, allowed properties, refusals, budgets, evidence, release and restoration. Keep the synthetic fixture separate. |
| P0-C.4 | Force replay before and after simulated reservation loss with normal replies, lost replies, exceptions and a successor. Determine whether a mailbox match and sequence can authorize release. |
| P0-B.1 | Execute the Cisco Java registry offline with intercepted subscription writes. Check observer routing, silent and active removal, delayed events and exceptions. Separate local from native claims. |
| P0-A2 | Evaluate feasibility of exact client content after one fetch. Require a reliable independent count, distinct field controls, ownership, causality and safe in-session cleanup. |

## Tasks

1. Confirm the existing implementation, Cisco reference and previous measurements. Inspect the sealed WEB cases in parallel.
2. Prove observation rules and their failure cases offline. Qualify a minimal isolated native exchange. Prefer direct correlated readback. Measure callback delivery and cleanup if needed.
3. Wire only measured capabilities through the compiler, runtime, fixed transport and public admission. Preserve fallback and prior plans. Add generated faults, scale, secret and no-replay checks.
4. Verify the clean published source on Linux and Windows, self-review, and delegate adversarial review with offline test permission to Claude before each changed LIVE candidate.
5. Exercise the registered path in isolated episodes. Archive inputs without secrets, correlated results, restoration, retirement and verification. Publish measured limits and open checks.

6. WEB-08. Verify the incident, audit source and preserve native results. Record the post-mortem and listener isolation tests.
7. CH-01 and CH-02. Reproduce the inconsistent selection, enforce the fixed binding and describe cross-invocation prerequisites.
8. MAIL-04 through MAIL-07. Review and run disposable controls. Grade native observations with offline regressions. Keep catalog and replay grants unchanged.

9. P0-A at `e2c9ca9`. Replay the sealed controls and inventory the independent reader.
10. P0-B and P0-C at `e2c9ca9`. Test the fallback against failure sequences, document the decision and verify existing public refusals.

11. P0-D at `f8d6488`. Investigate the stock application, alternative event ownership, transport constraints and per-recipient scheduling in parallel with SP-4 verification.
12. P0-C.1 and P0-C.2 at `4745d28`. Test exact recipient batches and current send constraints offline.
13. P0-A.1 at `4745d28`. Prepare and exercise an isolated synthetic Windows reader. Record remaining conditions for a private structure-only experiment.
14. P0-C.3 at `4745d28`. Reproduce and remove the lossy reverse lookup from mailbox to PC.
15. P0-A1 and P0-A2. Record the prospective authorization and separate feasibility decision.
16. P0-C.4 and P0-B.1. Inject delayed sends and callbacks offline and record the limits.

## Log

- 2026-12-25. The user authorized SP-3, the additional SP-4 audit, reviews,
  offline tests and repeated necessary Packet Tracer runs. Hosted billing is
  being handled separately. Native Codex agents implement. Claude reviews.
- The existing mail contract records a fallback after an event-release
  experiment. The initial catalog blocks required mail. This is a capability
  investigation until a public run satisfies the independent evidence rules.
- Each native allocation uses a fresh blank owned Packet Tracer 9.0.1.0858
  on the dedicated idle host. Bind the SHA, tree, review and checks, prove
  production import isolation, hold the lifecycle lock and record one launch.
  Never attach to another lab. Require a fresh authenticated poll, empty
  semantic baseline and Realtime. Reserve time for cleanup, verify restoration
  twice and exit normally. Preserve stopped attempts and use fresh identities
  for repeats. The initial probe allows one server, one switch and two PCs,
  one isolated pair, read-only observation plus setup and teardown. Allow
  15 minutes including 4 minutes for cleanup. Record time by phase.
- The user identified a possible transport mismatch. Reproduce against the
  registered product entry and test both measured and unmeasured channels.
- SP4-F01 reproduced in six cases before correction. The public admission
  gate now checks the fixed channel against the selected operations before
  E5. Refused results retain the same capability snapshot as the durable
  record. The 134 focused cases passed, including registered E1 and E2
  refusals on HTTP, acceptance over file and unchanged legacy HTTP.
- Keep the typed opt-in nslookup reader. It can distinguish a matching
  answer from a resolver header, stale terminal output and other addresses.
  WEB-05 requires a supplemental disabled HTTP observation. Allow a separate
  15-minute file-only blank lab with the same topology, fresh content,
  both switch readbacks, bounded disabled requests between positives and
  owned retirement. No credentials or mail operation in the web lab.
- The [WEB-05 incident](server-pt-web-05.md)
  stopped both supplemental WEB attempts. Keep their records separate from
  the mail probe. Neither session reached the HTTP-off client check.

### Incident and mail controls

The user requested an incident review and authorized additional isolated
trials after review. The [WEB-05 post-mortem](../postmortems/server-pt-web-05.md)
covers the two stopped attempts, the C03 verification, and the access
inventory. The [transport design](../../architecture/enterprise-services.md#one-deployment-and-fixed-transports)
records why a required mixed workload remains inadmissible. Two injected
sessions reproduced conflicting channel selections before the new A8 check.
That check rejects a selected channel that contradicts the observed
deployment channel. Empty legacy fingerprints grant no capabilities.

Three mailbox regressions established that a prefix, suffix or extra
newline could count as supporting presence. The reader now compares the
whole body as well as the subject, sender and recipient. Even one exact
match can provide only supporting presence under the public fallback.

Each native mail trial used a fresh disposable Packet Tracer 9.0.1.0858
workspace, authenticated HTTP on loopback, static server IPs, synthetic
credentials and one pair. These are private observations. The public
catalog still requires a qualified Q2 and safe handling of subscriptions
when no callback arrives. A successful unregister call is insufficient
proof of detachment. The trials made listeners inert and retired the owned
process after checking restoration twice.
The field `release_verified: false` in every mail summary records that
callback detachment was unverified even where unregister returned without
error. The deliberately mismatched credential is a controlled input of the
reviewed launcher. The mode records which fault was requested. It provides
no evidence of authentication or of the value Packet Tracer stored.

| Attempt | Build source | Correlated SMTP event | Server copy | Recipient observation | Disposition |
| --- | --- | --- | --- | --- | --- |
| P01 | `a82e9d0` | 2 | Exact message | Matching `mailReceived` on PC2 | Observed in the lab |
| P04, wrong SMTP password | `ec53fc1` | 11 | Empty at observation | No fetch | Explicit non-success |
| P05, wrong POP3 password | `ec53fc1` | 2 | Exact message retained | `errorReceivingMail` code 9 | Explicit non-success |
| P06, absent recipient | `ec53fc1` | 2 | No recipient account | No fetch | Stopped, delivery inconclusive |

The error codes name protocol outcomes in the installed Cisco IPC
reference (`class_smtp_client.html`, `class_pop3_client.html`). Neither
code uniquely identifies a bad password. The POP3 error has no message ID.
It is scoped to the sole recipient operation and its phase after confirmed
delivery. P06 contradicts the assumption that code 2 on a matching
`mailSent` proves delivery. An absent intended account was observed both
before and after the one send. No later delivery, bounce or explicit
rejection is inferred. No message was resent.

| Attempt | Startup and measurement (min) | Cleanup (min) | Retirement (min) | Total (min) |
| --- | ---: | ---: | ---: | ---: |
| P01 | 1.36 | 0.07 | 0.84 | 2.27 |
| P04 | 1.37 | 0.06 | 0.76 | 2.19 |
| P05 | 1.34 | 0.06 | 0.77 | 2.17 |
| P06 | 1.31 | 0.06 | 0.77 | 2.13 |

Times are rounded independently. P06 uses the opening and closing timestamps
because the stopped launcher has no completed duration.

[Portable observation extracts](../../reference/server-pt/evidence/sp3-controls/README.md)
support offline replay. They preserve source, observation, authorization and
cleanup provenance. They cannot qualify the current product, site-to-site
mail, a population size or credentials in a different run.

### P0 receipt and release

**P0 BLOCKED. P1 BLOCKED.** On 25 December 2026 the user required a
documented receipt reader or an exact callback with safe in-session release
before public integration. Neither path meets both requirements. Keep
R-EVT-05 and R-MAIL-05, the fixed transport and the existing catalog.
No production observer, retry, POP3 dispatch or new grant was introduced.

**P0-A.** The installed Packet Tracer 9.0.1 help under
`help/default/IpcAPI` identifies its API as 8.1.0. The search covered 26
`search/all_*.js` indexes, 671 class/struct member lists within 2,205 HTML
files, the Script Engine event guide and the implementation. The simplest
candidate is the target PC's EmailClient → getEmailUser() → getMailBox()
→ getMails(). The similarly named user reached through EmailServer is
server-side. In `enterprise_service_runtime.py` the client reader checks
configuration and the mailbox reader uses the server user.

| Requirement | Documented surface and observation | P07 execution |
| --- | --- | --- |
| Target PC and account | `class_pc.html`, `class_email_client.html`, `class_email_user.html`, `class_process.html`. Check device and owner, username, address and configured server before and after. Both accounts were fresh. | VERIFIED |
| Sender, recipient, subject and content | `class_mail_box.html` and `struct_mail.html` expose from, rcpt, subject, content and dateTime. One exact server entry before fetch. No PC entry to compare. | VERIFIED on server, UNOBSERVABLE on PC |
| Run identity | No documented immutable message ID. Compare the full fresh random marker in both subject and body. Check the per-step response token before retaining only sanitized facts. | VERIFIED on server, UNOBSERVABLE on PC |
| Receipt after action | `class_pop3_client.html` documents that getMailIpc always returns true. A disappearing server entry and an empty client view cannot establish receipt. | UNOBSERVABLE |
| Prior messages and duplicates | Empty initial views, one matching server entry, no visible client entry in any poll. No client history or complete sequence counter establishes absence of hidden, duplicate or delayed receipts. | VERIFIED for sampled baseline, UNKNOWN for actual receipt multiplicity |

The PC configuration guide describes a human viewer. The activity assessment
items and `class_device_dialog.html` expose configuration or window controls.
There is no documented inbox mapping through `class_file_manager.html`.
Packet headers can expose credentials and cannot establish what the client
retained. Do not inspect them or call password getters.

**Private executions.** Offline replay checked the original seals before
using any grade. [Extracts](../../reference/server-pt/evidence/sp3-controls/README.md)
retain the native source identities. Historical wire values remain unchanged.

| Attempt | Scope of the result |
| --- | --- |
| P01 | VERIFIED exact server copy and matching POP callback payload. Independent receipt UNOBSERVABLE. The client list was empty in six reads, only one after fetch. |
| P04 | SMTP operation FAILED with code 11. Recipient list empty at observation. Exact error cause UNKNOWN. |
| P05 | Server copy VERIFIED. POP operation FAILED with client error 9. The exact copy remained. The error carries no message identity. |
| P06 | Delivery INCONCLUSIVE. SMTP returned 2 while the recipient was absent. No retry. |
| C03 | HTTPS mode, correct marker, endpoint and client release VERIFIED with HTTP off. HTTP rejection INCONCLUSIVE. |
| P07 | Server copy VERIFIED. Client receipt UNOBSERVABLE without listeners. |

P07 ran once on published `f2353d6`, build 9.0.1.0858, authenticated HTTP,
after a bounded review and 62 offline checks. One send, one fetch, no
registration. Both mailboxes were readable. The exact server count went
from one to zero. All 16 post-fetch PC lists were empty from 50 ms to
31.056 s after the fetch response. This bounds the observation to that
window. The launcher returned nonzero because client receipt was unobserved.
Both workspace checks and process retirement were VERIFIED. Of 148.94 s
total, launch through readiness took 72.42 s, the mail window 39.23 s,
restoration 3.39 s and retirement through closure 33.90 s. No resend.

**P0-B.** `help/default/scriptModules_scriptEngine.htm` describes
registerEvent and the callback source className, objectUuid and eventName.
`class_smtp_client.html` and `class_pop3_client.html` describe events and
cancelSend/cancelReceive. Cancellation is an operation on mail traffic.
No documented cancellation of the subscription follows from it.
mailReceived carries sender, subject, dateTime and body. It lacks recipient
and immutable message ID. Binding a callback to its own first UUID cannot
independently authenticate the intended PC.

| Fact | Required distinction | P01 |
| --- | --- | --- |
| Registration | Three calls returned. There is no subscription inventory. | VERIFIED calls, UNKNOWN inventory |
| Activity | The send and receive callbacks fired. Silence of the error listener says nothing about its installation. | VERIFIED for two, UNKNOWN for one |
| Deactivation | Three local gates were set inert. | VERIFIED for local gates |
| Unregister | Two requests ran without exception. A silent source may never provide a UUID. | VERIFIED attempts |
| Confirmed release | No independent mail subscription census or positive control for every listener. | UNKNOWN |
| Delayed callbacks | No independent queue drain. Inert callbacks can still run. | UNKNOWN |
| Native references and residual data | Deleting the local key cannot prove that native references to closures or payloads were released. | UNKNOWN |

`EXTENSION/script-engine/main.js` uses the undocumented
`_ScriptModule.unregisterIpcEventByID` with a known menu identity.
`class_i_p_c.html` describes looking up an object by a known UUID.
Neither provides an ID for a silent mail emitter. A sibling event from the
same emitter might provide an ID, but leaves a wholly silent emitter and
detachment unresolved. The [two Q0 controls](../../reference/server-pt/evidence/q-batch-0850de3/BATCH-STATUS.md)
concern HostPort.ipChanged only. In each, the inert callback ran once
and recorded zero events. Process exit in a disposable lab establishes
nothing about continued-session release.

**Executable checks.** The private P01 JavaScript ran against an instrumented
Node double. Its separate registry counted installs, invocations and source
reads before and after cleanup. With the same marker, effective removal
and silent no-op produced identical saved observations but left one versus
three inert registrations. A lost reply and a cleanup denied before dispatch
both produced an unknown receipt, with one inert versus three active.
A same-class foreign first UUID and a foreign owner also yielded identical
observations. These are offline counterexamples, not claims about native
misrouting. Keep the private assessor behind the manifest check.

- The local `data/services/sp3-tools/p0-listener` suite runs 17 original and
  39 fault cases, including registration exceptions before and after install,
  late, stale, duplicate, foreign and cross-run callbacks, release exceptions,
  cancellation and budget loss. The private harness stays with the lab.
- Portable `tests/test_sp3_native_records.py` verifies all six extracts, both
  Q0 controls and rejects all 127 nonempty P01/P05 phase swaps before grading.
  `tests/test_mail_qualification.py` enumerates 625 counter combinations,
  interrupted prefixes and field faults. Eleven new cases exposed premature
  events and conflicting presence or content flags in the private grader.
  Review also identified a synthetic empty mailbox with a matching message
  field. The original grader still credited receipt. Forty generated mutations
  now reject that contradiction. All sealed outcomes are unchanged.
- The service mail integration and script harness tests keep per-pair
  outcomes below VERIFIED, preserve the response-loss reservation and
  dispatch no event-dependent read. Offline tests do not qualify a product.

**Reopening P0.** Prefer a documented client store that exposes a stable
per-account received message and a complete bounded history. Repeat the
listener-free experiment with prior messages, duplicate deliveries and two
clients. Otherwise require an independently bound emitter, registration
handle available before any event, and observable detachment and queue
drain even on partial registration, cancellation or reply loss. Exercise a
delayed control event on a surviving session and verify no retained state.
A permanent broker would change ownership and isolation and cannot bypass
these requirements. Any viable strategy still needs fresh Q2 evidence at
its own source and a registered-path run before a product claim.

### P0-D parallel investigation

The [architecture investigation](../../architecture/sp3-observability.md)
compares the built-in mail browser and Java extension SDK. The type check
and a 511-plan compiler inventory were VERIFIED offline. Complete client
receipt and safe native release remain UNKNOWN. No runtime support or
transport change follows. P0 and P1 remain BLOCKED.

Claude Opus 5.6 reviewed the draft through Muejeje. The review was static.
It identified a stronger scheduling constraint, confirmed against the
runtime and mail harness. A completed claim also refuses a subsequent
send on the same PC. After review the report added this limit and the
reproducible SDK inventory. The fixture now checks `dateTime` too. The
local compiler checked the revised fixture without opening a connection.

### P0-C multiple messages and P0-A Windows preparation

The [research report](../../architecture/sp3-batch-research.md) records
the synthetic tests, installed references and proposed two-sender trial.
Eight generated variants exposed recipient misassignment when multiple PCs
shared an address. Carry the planned destination through compilation.
Per-pair observations alone cannot establish joint presence. Windows
UI Automation projected two equal string items as one. The offline model
therefore requires independent full counts and exact group correlation.
P0 and P1 remain BLOCKED. Java remains a secondary investigation.

Claude Opus 5.6 reviewed the compiler, synthetic model and Windows fixture
through Muejeje. Four generated post-fetch faults reproduced a lost
reservation in the model. Separate pre-fetch and post-fetch checks now
preserve the reservation on uncertainty. An additional fault reproduced
two accounts on one PC. The model refuses that input. The lead verified
these changes, the lease dependency regression, the hidden duplicate and
empty-window controls and the final report after the static review.

### P0-A1 authorization and offline trials

The user requested “Prepare the specific authorization for P0-A1” and
“Also, try it using the Java SDK.” Earlier instructions explicitly
authorized repeated SP-3 LIVE work after review and said “Do not wait
for my authorization.” The [P0-A1 work order](server-pt-sp3-p0-a1.md)
defines one future structure-only observation. The missing adapter,
fixed selectors and exact-source release checks prevent execution.
No launch receipt was issued and no attempt was spent. The
[offline findings and P0-A2 decision](../../architecture/sp3-release-research.md)
separate SDK callback behavior from native release. Forced loss of a claim
in the double allowed delayed replay. Keep production reservations intact.
P0-A2, P0 and P1 remain BLOCKED.

The static Claude review found that equal empty windows did not distinguish
swapped ownership. The revised work order requires independent assignments,
both visibility orders, a decoy refusal and fixed opening and restoration
effects. Synthetic swap and drift checks exercise that rule. The lead
checked these changes and the revised SDK assertions after review.
