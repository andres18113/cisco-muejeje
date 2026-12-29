# SP-3 operational reference · 29 December 2026

The [current decision](server-pt-sp3-mission.md) records the measured
delivery scope. See [the public SDK workflow](../reference/server-pt/public-mail.md)
and [both series of public job records](../reference/server-pt/evidence/public-mail/README.md)
for the new product-owned labs. Each completed job verified exact PC
receipts after Qt closed. The earlier [observation index](../reference/server-pt/evidence/sp3c/README.md)
separates each result from its setup and any recovery. Historical
instructions and spent grants never authorize another effect.

## Resume from the right source

Use the source, tree and inventory in each public report. The confirmation
on `5737cd6d` completed all five profiles. A separate 20-PC startup stopped
before bridge use. Its [reviewed retirement](../reference/server-pt/evidence/public-mail/README.md#stopped-startup-and-separate-retirement)
released the original lab without changing that status. The first series
has five completed jobs and two Qt stops. All 13 IDs are spent. The 20-PC ring qualifies
local traffic. Larger counts are offline exercises. Distribution
integration checks cover installed planning and denial of unauthorized
access. SP-3 merged at `9226942b`. Follow the approved [SP-5 distribution
scope](change-briefs/server-pt-sp5-distribution.md) for installation checks.

The E9-43 recovery on `9e5932a` released the isolated lab. The earlier mail
trials used feature/server-pt-sp3-mail at
`0c96134b59403d4fcd9b49c88bee80b43e822791`, tree
`b2e0b61a2f5ab8a93553a9f74ac92f37b5406d78`.
Keep the charter, inventory and approval from each recorded commit
together. A later documentation commit cannot replace those inputs.

On the original machine consult the latest checkpoint in
`data/services/sp3-tools/HANDOFF.md`. Check the operator checkout and
the published branch read-only. Keep the integration checkout separate.
Use Windows Git on Windows.

```bash
git status -sb
git rev-parse HEAD 'HEAD^{tree}'
git rev-parse --verify 'cisco/main^{commit}'
git merge-base --is-ancestor 1e9def6 HEAD
git ls-remote cisco refs/heads/feature/server-pt-sp3-mail
```

Use the [operator guide](../reference/server-pt/mail-operator.md) for the
supported SDK paths and [observation index](../reference/server-pt/evidence/sp3c/README.md)
for prior runs. The [regression index](../reference/server-pt/evidence/sp3d/README.md)
records E1-34 and E29-35. The latter and E9-38 have separate disposition
records. Neither release applies to E9-43.

## What the evidence supports

| Question | Answer and evidence |
| --- | --- |
| Can the public tool configure N clients? | **VERIFIED** by independent readback of [A1, A2 and A3](../reference/server-pt/evidence/sp3a/README.md). One server, respectively 2 PCs on one VLAN, 6 on two VLANs and 9 across HQ and two branches. The paired `state_only` plan has no message pairs. Run 27 required the public summary to report `status="partial"`. |
| Can SMTP and server delivery be measured without POP3? | **VERIFIED** with [POP3 disabled](../reference/server-pt/evidence/sp3b4/README.md). [B.5](../reference/server-pt/evidence/sp3b5/README.md) also covered private authorization, persisted results and replay refusal. |
| Can the product own the full lab and client retrieval? | **VERIFIED** for the five [public workflow profiles](../reference/server-pt/evidence/public-mail/README.md). |
| Is the earlier isolated mail host usable? | **SUPPORTED** for the [isolated operator host and measured paired A1 scope](../reference/server-pt/evidence/sp3b6c/README.md). The commissioning host executed one `pt_request_mail` with `dispatch_and_observe`. The default combined path ran against a simulated bridge. The [default status host](change-briefs/server-pt-sp3b6c.md#default-host-recovery) returned identical stored results with PT closed and the witness unchanged. `dispatch_only` remains **BLOCKED**. The general MCP host gets no mail authority. |
| Does run 27 qualify public POP3? | **UNKNOWN** as a product capability. Configuration used the registered public tool. The SMTP request used a private diagnostic with the protected runtime. The GUI and mailbox reader were private. No new catalog row was admitted. |
| Did the client render the exact body? | **UNOBSERVABLE** through the qualified path. [Run 26](../reference/server-pt/evidence/sp3c/discovery-26.json) remains **INCONCLUSIVE** under its original preview criterion. The cause of the preview mismatch is **UNKNOWN**. |
| Was authentication independently proven? | **UNKNOWN**. The [negative controls](../reference/server-pt/evidence/sp3b/README.md#authentication-and-negative-controls) include errors 11 and 9 despite observed accounts. P06 saw SMTP code 2 with no recipient account. A timeout, an empty mailbox or `mailSent` cannot resolve authentication or delivery. |

Report execution, capability and evidence separately. Use VERIFIED,
SUPPORTED, UNSUPPORTED, UNKNOWN, UNOBSERVABLE, INCONCLUSIVE, FAILED and
BLOCKED for assessments. Preserve raw protocol fields as such. Green
tests alone cannot establish a native result or close the phase.

## SP-3C.1 · Why setup is partial

The [pinned run 27 analysis](change-briefs/sp3c-public.md#log) found
two unverified account credential footprints and two unverified client
password footprints. The metadata and required client checks matched.
The runtime correctly reported `PARTIAL`. Keep state-only setup free
of transmissions. In `application/use_cases/mail_setup.py`,
`paired_mail_setup` still requires both stored statuses to be partial.
The [eligibility boundary](change-briefs/sp3-mail-eligibility.md)
keeps the account pair, deployment, source and plan tied to that result.
The private short domain is an explicit profile. Spent discovery scopes
cannot authorize a new operation.

## Public integration prerequisites

Use the [completed A1 checks](change-briefs/sp3c-public.md), [operator
session](change-briefs/sp3c-operator-session.md) and
[host contract](change-briefs/server-pt-sp3b6c.md) for changes to public
behavior. Preserve historical fixtures, exact account and deployment
identity, credential isolation, grants and the independent rollback
witness. Keep the short-domain profile inside its isolated lab. It uses
a direct private IP and a name that is not reserved. Local HTTPS for MCP
and authenticated HTTP for Packet Tracer have separate roles.

The [A1 round trip](../reference/server-pt/evidence/sp3c/a1-40.json)
used one deployment and two separate requests with private retrieval.
Bind every client observation to its own operation. The first reader
assumes one message in an empty inbox. For several messages, establish
[identity and multiplicity](../architecture/sp3-observability.md#pair-identity-and-scheduling)
before extending eligibility. Keep historical ledgers and witnesses
intact. Each old grant and launch remains spent.

Follow the [architecture brief](change-briefs/sp3-architecture.md)
in parallel when an independent change can be verified. Keep classic
and Enterprise paths distinct. Prove MCP compatibility after extraction,
verify locked builds and track types, coverage and release packaging.
Extension qualification remains separate.

## Qualification matrix and delivery criteria

The owner scoped this demonstration to sending, receiving and using
DHCP. The table below remains the broader product qualification matrix.
Track it independently of the observed mailbox results.

| Scope | Required evidence |
| --- | --- |
| SP-3C.2 · Native receipt | Preserve the observed A1 order below. Compare complete server and PC snapshots around the relevant effects. Include cancellation, lost focus and cleanup faults. Avoid dependencies on OCR, manual input, unqualified callbacks and Java sessions. |
| SP-3C.3 · Multiplicity | Cover both directions, many-to-one, one-to-many, repeated pairs, concurrent independent flows and shared or distinct inboxes. Include old, identical, duplicate and ambiguous messages. Compare consistent complete snapshots by identity and count, preserving unrelated mail. |
| SP-3C.3 · Recovery | Exercise partial failures, cancellation, timeouts, delayed commands, lost replies, simultaneous processes and restart. Demonstrate that new authorized sends can proceed without replaying pending ones. Retain reservations through handoff and reconcile read-only. |
| SP-3C.4 · Network | Progress from A1 to routed A2 and inter-site A3. Verify addressing, VLAN, gateway, DNS, R4 paths and reachability before attributing failures. Exercise domain-based servers and qualified SP-2 DHCP clients. |
| SP-3C.4 · Scale and faults | Generate planned traffic for 20 and 200 clients offline. Use measured runtime, budget and stability to select larger native trials. Test wrong SMTP and POP3 credentials separately, missing accounts, unknown recipients, disabled listeners, wrong DNS, unreachable servers and duplicate requests. |
| SP-3C.5 · Product | Use the official MCP client against the authorized host and default catalogs. Define explicit retrieval authority and bind status to each sender, recipient and operation. Prove read-only status recovery, independent rollback protection, credential isolation and resource release. Qualify each tool independently. |
| SP-3D · Regression | Recheck affected SP-1 routed DNS and HTTP, SP-2 DHCP and relay, SP-3A, SP-4 HTTPS and DNS, Voice, Printer, CP-SCALE, MCP contracts and transport boundaries. Keep first-party extension shutdown experiments separate. |

For each case index the source, tree, operator inventory, PT build, transport,
topology, operation, observed results, limitations and cleanup. Preserve the
distinction between offline and LIVE results. Use generated faults and
integration tests to challenge the boundaries. Keep a concise brief and
checkpoint current with unresolved operations, completed checks and next action.

Use **READY_FOR_REVIEW** for delivery readiness only. Require the public
end-to-end demonstration, the required matrix and regression evidence,
reproducible operator instructions, passing applicable delivery gates and
independent review of the corrected candidate with no unresolved blockers.
Run hosted CI when available and authorized. Record infrastructure failures
separately from test results. Publish focused commits to the feature branch.
The owner retains final acceptance, the SP-5 merge and release decisions.

## How the native observation worked

The [discovery history](change-briefs/server-pt-sp3c.md#configured-a1-recipient-and-native-mail-browser)
records runs 17–27 on the isolated Windows desktop. Run 23 lost the
server copy while the PC remained empty. A successful IPC return or
disappearing server message cannot prove client receipt. The following
sequence belongs to the original two-PC A1 trial.

- After public configuration and independent readback, require one
  protected send, a fresh 128-bit message nonce, complete
  account censuses and an empty decoy. The server sequence in 27 was
  empty, four exact destination copies across four readings, then
  empty twice. Each exact reading contained **one** copy. The recipient
  PC mailbox was empty before SMTP, after delivery, before Save and
  before Receive.
- Bind the original PID, creation ticks, desktop, primary thread, document
  and extension-log HWNDs. Check the reservation, process cohort and IPC
  identity at handoffs. Open Workspace List on that desktop and verify
  the four-device inventory. Match the public PC name cell twice before
  bounded, HWND-directed input. Verify the new dialog by fresh IPC,
  focused device name and absence of the other PC dialog.
- Open the recipient's Desktop tab, confirm the
  `EmailBtn` and `EmailLbl` sibling pair and invoke Email once. In the
  disposable A1 fixture require the ten role-specific controls, stable
  identity and bounds, disabled Receive and enabled Save. Check profiles
  immediately before and after one Save of the untouched form. Never
  inspect passwords or edit fields.
- Invoke Receive once. Four reads found one stable row with exact sender
  and subject. Challenge the **PC's** `EmailClient` and read
  `getEmailUser().getMailBox().getMails()` while open and after closing.
  Each read must find one matching message with independently compared
  `from`, `rcpt`, `subject` and `content`. Subject and body share the same
  synthetic marker. Bind it to the account, PC, server and operation.
  Uniqueness applies to the observed snapshots only.
- Verify prior tab, dialog and list release, original windows, free
  capture, two Realtime restoration readings, process exit, helper absence,
  claim release and desktop disposal separately. No screenshot, OCR,
  callback listener or Java session was needed for 27.

## What a clean checkout can reproduce

Use the [offline check](server-pt-sp3-mission.md#what-is-already-known)
and [testing guide](../testing.md). Tracked `scripts/sp3/private_qt/mail/`
code compares GUI and mailbox evidence. The reader has fixed A1,
A1-reply, A2 and A3 profiles. The supervisor binds the deployment, effects,
ordering, deadlines and release. The public checkout lacks the private
supervisor, independent witness, live grants and configured operator
host. The empty-PC `Workspace.ps1` does not load the mail worker.

For the original charter and launch history consult
`git show 9e5932a:docs/engineering/server-pt-sp3-operational-handoff.md`.
Native SDK release remains **UNKNOWN**. Keep the separate
[Java investigation](change-briefs/server-pt-sp3-partial.md#java-termination)
and spent discovery operators unchanged.

## Delegation and session authority

Respect the owner's latest scope, including any pause. Bind each fresh
experiment to its own grants and independent review. Only the owner can
accept a changed public contract or merge.

- Assign parallel native Codex agents separate questions, such as the
  public authorization boundary, Qt selector faults and evidence review.
  Have one writer integrate. Use read-only investigations or isolated
  scratch changes. Give one supervisor exclusive control of the live lab.
- Use the **Agents Muejeje** skill and its `delegate` tool for Claude
  Opus 5.6 High, or Xhigh if available. Send the absolute checkout as `cwd`, `provider=claude`,
  `model=claude-opus-5-6`, `effort=high`, `access=read-only`, `waitMs=0`
  and a narrow goal. Include branch, commit, tree, exact inventory,
  affected paths, tests, known faults and the proposed effects. Request
  adversarial findings before LIVE. The reviewer may run scoped offline
  tests where available. Do not send private records or credentials.
- Save the job ID. Use `poll` with a bounded wait and compact view.
  Resume with the same provider, directory and session ID when available.
  A fresh instance can also submit a new targeted review. Distinguish
  static inspection from executed checks. For a formal Muejeje receipt
  follow the skill's sharing rules and run `verify_review`. The static
  job replies from this session are separate from such receipts.
- Resolve reproduced blockers on the affected path. Continue independent
  work. Use evidence and focused regressions to guide each correction.
  Keep the review and test burden proportional to time, cost and quality.

## Before the next LIVE

Use a fresh identity for each new experiment. Preserve all prior
reservations and evidence. No previous PASS authorizes a modified kit.
For the exact mail candidate check `receipt.py` and its `snapshot` function.

1. Use each checkout's own editable installation and Windows Git on
   Windows. Verify the exact local interpreter, package origin, canonical
   namespace and absence of pytest in the mutating process. Match both
   host commits and trees. Recompute the **Windows** inventory, including
   the charter's actual line endings. Freeze it before review.
2. Require `review.md` to start with `PASS` and include the scope, SHA,
   tree and native inventory on separate lines. Require `gate.log`,
   `linux.log`, `windows.log` and `probes.log` to include the SHA and tree
   on separate lines and end in `exit=0`. The probe log must also include
   the native inventory. Recheck immediately before issuing a new release.
   Never reuse a stale release, verdict or log.
3. Check that PT, pending commands, the bridge port and ownership are
   clear. Keep the private desktop off the input desktop. Do not switch
   desktops, focus another window, use global keys, move the cursor or
   ask the user to open a PC. Do not log raw window text, messages,
   passwords or tokens. Record the broker result on Windows before
   returning it to WSL. Run 23 lost its caller during shutdown.
4. A lost reply after a possible handoff means **UNKNOWN**. Retain
   custody. Never replay a send, Save, Receive or ambiguous close.
   Inspect identity and state read-only and review compensation for
   that specific lab. [Recovery 25](../reference/server-pt/evidence/sp3c/discovery-25.json)
   verified the exact modal, PID, creation time, handles, reservation
   and graph. It left the zero-port managed power device alone. That
   recovery cannot run against a different lab.
5. Preserve [fixed transport boundaries](../architecture/enterprise-services.md#one-deployment-and-fixed-transports).
   Authenticated HTTP carries mail secrets. The separate public
   [`dhcp3` profile](change-briefs/sp3-public-flow.md) binds the entire
   lab to authenticated HTTP. The standard SP-2 DHCP catalog,
   opt-in `nslookup` and new SP-4 web checks use file transport.
   Coordinate separate invocations in a deployment when needed. Never
   switch a running invocation or place mail credentials in file IPC.
   [WEB-05](change-briefs/server-pt-web-05.md) requires an enabled
   matching listener before page access. Do not replay the crash probes.
   HTTPS observations do not establish TLS properties.
