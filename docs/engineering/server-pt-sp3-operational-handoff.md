# SP-3 operational handoff · 28 December 2026

**SP-3 is open.** Start with the [operator guide](../reference/server-pt/mail-operator.md)
and the [current evidence](../reference/server-pt/evidence/sp3c/README.md).
The [mission](server-pt-sp3-mission.md) and the qualification matrix below
set the delivery criteria. Use the latest entry in the private handoff for
current custody before contacting a simulator.

| Boundary | Latest verified observation and remaining work |
| --- | --- |
| A1 | A1-29 linked one public setup and authorized SMTP request to an exact PC receipt under separate private retrieval authority. The [closed-lab reader](../reference/server-pt/evidence/sp3c/a1-29-status.json) at `79f597b` verified two identical status reads after restart. More pairs and routed receipts remain open. |
| A2 and A3 | [A2-32](../reference/server-pt/evidence/sp3c/README.md#routed-a2-investigations) established delivery. The client observation is unresolved. Its reservation stays held. Use a distinct reviewed order for each new pair. |
| DHCP | [E9-38](../reference/server-pt/evidence/sp3c/e9-38.json) and [E29-35](../reference/server-pt/evidence/sp3d/e29-35.json) stopped on unconfirmed STP reads. Both temporary exclusions were released separately. Only E29 had an observed physical restoration. Neither grants service credit. |
| Regression | [E1-34](../reference/server-pt/evidence/sp3d/README.md) verified routed web and DNS. Check the remaining regression matrix and the corrected [access timing](change-briefs/sp3c-access-forwarding-window.md) in new labs. |

## Resume from the right source

Read the active checkout's `AGENTS.md` and [engineering standard](standards.md)
before planning. Use `feature/server-pt-sp3-mail`. SP-4 was integrated in
PR 2 at `3656667`. The user's earlier merge decision covered SP-4 only.

| Boundary | Recorded identity |
| --- | --- |
| Mail discovery package published to `cisco` | `1e9def6ed6747cf434916343c04222fb9a9eabfa` |
| Mail discovery package tree | `ab95ba322c479f00b7d782478ae7b1b79888cffe` |
| Source used for LIVE 21–27 | `f61bab41573f65d6d35555ea9066d99220e2f773` |
| LIVE source tree | `97da0575adf8e4ccce0d36115f0c111ef32a85e2` |
| Run 27 Windows operator inventory, SHA-256 | `2acf0b765dfa52d529f402f10854051f28e09bc63d676700a38f2dd9abf3b89c` |
| Environment | Windows, Packet Tracer `9.0.1.0858`, Realtime, logical workspace, authenticated HTTP |
| Extension | Both V5.2.pts reference files matched. Actual loaded module digest UNKNOWN. |

Record the new HEAD and tree separately. On the maintainer machine the
SP-3 tracking ref can lag after a normal fetch. Compare the remote branch
before integrating changes. Preserve unrelated work, including the local
untracked file `typescript`.

```bash
git status -sb
git rev-parse HEAD 'HEAD^{tree}'
git rev-parse --verify 'cisco/main^{commit}'
git merge-base --is-ancestor 1e9def6 HEAD
git ls-remote cisco refs/heads/feature/server-pt-sp3-mail
```

On the original machine read the most recent entry and startup section of
`data/services/sp3-tools/HANDOFF.md` for the operator locations, review IDs
and Spanish startup notes. Older entries record earlier decisions
and failed experiments. This file and the [SP-3C log](change-briefs/server-pt-sp3c.md#direct-client-receipt)
describe the later result. The `data/` directory is local and ignored by Git.

## What the evidence supports

| Question | Answer and evidence |
| --- | --- |
| Can the public tool configure N clients? | **VERIFIED** by independent readback of [A1, A2 and A3](../reference/server-pt/evidence/sp3a/README.md). One server, respectively 2 PCs on one VLAN, 6 on two VLANs and 9 across HQ and two branches. The paired `state_only` plan has no message pairs. Run 27 required the public summary to report `status="partial"`. |
| Can SMTP and server delivery be measured without POP3? | **VERIFIED** with [POP3 disabled](../reference/server-pt/evidence/sp3b4/README.md). [B.5](../reference/server-pt/evidence/sp3b5/README.md) also covered private authorization, persisted results and replay refusal. |
| Is the public mail host usable? | **SUPPORTED** for the [isolated operator host and measured paired A1 scope](../reference/server-pt/evidence/sp3b6c/README.md). The commissioning host executed one `pt_request_mail` with `dispatch_and_observe`. The default combined path ran against a simulated bridge. The [default status host](change-briefs/server-pt-sp3b6c.md#default-host-recovery) returned identical stored results with PT closed and the witness unchanged. `dispatch_only` remains **BLOCKED**. The general MCP host gets no mail authority. |
| Does run 27 qualify public POP3? | **UNKNOWN** as a product capability. Configuration used the registered public tool. The SMTP request used a private diagnostic with the protected runtime. The GUI and mailbox reader were private. No new catalog row was admitted. |
| Did the client render the exact body? | **UNOBSERVABLE** through the qualified path. [Run 26](../reference/server-pt/evidence/sp3c/discovery-26.json) remains **INCONCLUSIVE** under its original preview criterion. The cause of the preview mismatch is **UNKNOWN**. |
| Was authentication independently proven? | **UNKNOWN**. The [negative controls](../reference/server-pt/evidence/sp3b/README.md#authentication-and-negative-controls) include errors 11 and 9 despite observed accounts. P06 saw SMTP code 2 with no recipient account. A timeout, an empty mailbox or `mailSent` cannot resolve authentication or delivery. |

Report execution, capability and evidence separately. Use VERIFIED,
SUPPORTED, UNSUPPORTED, UNKNOWN, UNOBSERVABLE, INCONCLUSIVE, FAILED and
BLOCKED for assessments. Preserve raw protocol fields as such. Green
tests alone cannot establish a native result or close the phase.

## SP-3C.1 · Diagnose the public configuration result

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

## Architecture and delivery in parallel

Follow the [architecture brief](change-briefs/sp3-architecture.md). Delegate
independent investigations to native Codex agents and request adversarial
review through Agents Muejeje with Claude. Both are required. Record what
each reviewed. Keep the classic and Enterprise routes separate and verify
the MCP contract after each extraction. Track dependency locks, type scope,
coverage, main push tests and release artifacts independently of LIVE mail.

The first increment is in `cd8e1db` (ACL registration, classic validation and
mailbox scan) and `3c4f03b` (locked CI). The run 27 evidence predates them.
No native requalification is implied. Before the next experiment, match both
checkouts to the reviewed candidate and use the lock instructions in README.
Track the remaining application imports, validation paths and independent
extension packaging in the architecture brief.

## Public integration prerequisites

The following checks originally guided the transition from discovery 27.
Use [the completed A1 checks](change-briefs/sp3c-public.md) and the
[operator session contract](change-briefs/sp3c-operator-session.md)
when changing this path. Keep the original operator and grants spent.

1. **Reproduce the contract mismatch offline.** Under
   `src/packet_tracer_mcp/adapters/cli/`, `sp3a_fixtures.py` builds
   `sp3a-a1-<12 hex>.lab.example`. In `mail_setup_authority.py`,
   `verify_mail_setup` recomposes the expected A1 fixture and compares
   it exactly after aligning the manifest timestamp. The local
   `discovery27/lab.py` function `short_domain` recomposed the actual plan
   with a two-label name. That fixture cannot simply pass the original
   comparison. Demonstrate the disagreement with matching deployment,
   manifest and readback, plus a control for the historical fixture.
2. **Keep authority exact.** Propose a deterministic, explicitly scoped
   fixture compatible with the GUI. Preserve the old fixture for old
   records, both client identities, grant restrictions, secret references,
   provenance and rollback witness. Reject an arbitrary domain or account
   substitution. The lab used `x` plus 12 letters mapped bijectively from
   the 12 hex digits, then `.com`. This name is not reserved. The isolated
   lab used a direct private server IP without external DNS or routing.
   The precise Qt grammar remains UNKNOWN.
3. **Separate old and new operations.** `scripts/sp3_mail_operator/issuer.py`
   pins `SP3B6C-A1-01`. It is spent. Never edit its witness, replace its
   ledger or resubmit the original message. Reuse the OS-authenticated
   operator design with an independent witness and a fresh, tightly
   scoped grant. Check [the host contract](change-briefs/server-pt-sp3b6c.md)
   before changing authority. The local HTTPS MCP endpoint and the
   authenticated HTTP PT bridge have separate roles.
4. **Connect the existing paths.** Trace `adapters/mcp/mail_tools.py`,
   `application/use_cases/authorized_mail.py`, `monitor_server_mail.py`
   and `infrastructure/catalog/mail_capabilities.py` under
   `src/packet_tracer_mcp/`. Plan one bounded A1 trial via
   `pt_apply_enterprise_services`, the authorized default request and
   read-only `pt_mail_status`. Bind the guarded client observation to
   the same operation and message. Keep the observation private until
   the public contract, permissions, qualification and cleanup are proven.
5. **Extend only from evidence.** Then cover remote clients, planned
   pairs without all-to-all traffic, wrong credentials, missing accounts
   and recipients, disabled services, stale mail and lost responses.
   See [pair scheduling](../architecture/sp3-observability.md#pair-identity-and-scheduling).
   The first reader assumes one message in a previously empty inbox.
   Multiple messages require a new identity and multiplicity rule.

## Qualification matrix and delivery criteria

Use these cases to assess the actual implementation. Where evidence suggests
a simpler design, test it against the same observable outcomes.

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
The owner decides acceptance, merge and SP-5 activation.

## How the native observation worked

The [experiment log](change-briefs/server-pt-sp3c.md#configured-a1-recipient-and-native-mail-browser)
preserves the failures. Runs 17–20 explored unattended access on a
private non-input Windows desktop. Run 17 remains FAILED. Restoration of
the original tab in 19 remains INCONCLUSIVE. Runs 21–22 stopped before Receive.
In 23, `getMailIpc()` returned true and the server copy disappeared while
the PC stayed empty. The button was disabled under Configure Mail. Run 24
withheld Save. In 25 the unchanged form produced Cisco's invalid-address
dialog. Run 26 accepted the shorter domain. Its mailbox findings informed
the **prospective** criterion for 27. The earlier outcomes are immutable.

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

The [operator guide](../reference/server-pt/mail-operator.md) covers the
maintained SDK session, status-only recovery and offline commands. The
[authority adapter](change-briefs/sp3c-receipt-authority.md) binds a
single approved forward A1 order. A fresh checkout needs an independent
witness, a configured lab, authorization and its own private supervisor
before any native effect.

The directory `scripts/sp3/private_qt/mail/` contains the diagnostic
`MailProbe.cs`, `MailSetup.cs`, `reader.py` and `proof.py`. The reader
is pinned to HQ-DEFAULT-PC-01, HQ-DEFAULT-PC-02 and HQ-DEFAULT-SERVER-01.
Use both `proof.matches` for the GUI and linked observations and
`reader.exact_sequence` for distinct PC challenges. Neither validates
the entire operation. The supervisor must bind the deployment, effects,
ordering, deadlines and release. The packaged C# takes a continuation
callback. The Python builder serializes the public comparison inputs.

**The full LIVE supervisor remains local.** The tracked
`scripts/sp3/private_qt/Workspace.ps1` is the empty-PC experiment. It
does not load the mail worker. Copying two C# files into that path
would omit the A1 inventory, dialog, tab, pipe and release changes.
If a fresh checkout lacks the local kit, port the guarded A1 operator
as a separate diagnostic entry before any native trial. Start from
the following references in `data/services/sp3-tools/discovery27/`
on the original machine. Treat them as spent, read-only examples.

| Local files | Responsibility |
| --- | --- |
| `SPEC.md`, `receipt.py`, `review.md` | Scope, inventory, evidence binding and reviewed decision |
| `desktop.py`, `awake.py`, `run.py` | Desktop placement, launch, lock, process ownership, deadline and retirement |
| `lab.py`, `discovery.py` | Public state-only setup, diagnostic dispatch, server and PC samples, ordered observation |
| `selector.py`, `recipient.py`, `private_contract.py`, `tab_contract.py` | Cancellable pipe, challenge correlation, controller decisions and bounded response schema |
| `Workspace.ps1`, C# sources, `SetupCheck.cs` and `test_*.py` | Owned Qt actions, diagnostics and offline fault controls |

The launch experiment used the installed Cisco IPC documentation under
`help/default/IpcAPI`. Check any additional method there first. See
[Java termination](change-briefs/server-pt-sp3-partial.md#java-termination)
for the secondary route. On the tested SDK, `isShutdown()` is local,
`isConnected()` could dereference a detached connection and
`openSessionCount()` could retain an entry. A local close, closed socket
or returning unregister call cannot prove native release or callback
drain. Native SDK release remains **UNKNOWN**. Keep Java-02 unchanged.

## Delegation and session authority

The user explicitly authorized autonomous SP-3 implementation, corrective
work, native subagents, adversarial Claude reviews, recovery and as many
reviewed LIVE experiments as necessary within the agreed scope. Carry
that authority forward without asking for each run or manual input.
It does not mint a grant, authorize a material contract change or decide
a merge. Current user instructions and the active checkout govern.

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
The original operator required the following checks.

1. Use each checkout's own editable installation and Windows Git on
   Windows. Verify the exact local interpreter, package origin, canonical
   namespace and absence of pytest in the mutating process. Match both
   host commits and trees. Recompute the **Windows** inventory, including
   the charter's actual line endings. Freeze it before review.
2. The original `receipt.py` required `PASS`, scope, commit, tree and
   inventory on separate lines. The four logs `gate`, `linux`, `windows`
   and `probes` included the exact commit and tree and ended in `exit=0`.
   The probe log also bound the inventory. Recheck immediately before
   issuing a new release. Never copy an old release, verdict or log.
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
   Authenticated HTTP carries mail secrets. Qualified native DHCP,
   opt-in `nslookup` and new SP-4 web checks use file transport.
   Coordinate separate invocations in a deployment when needed. Never
   switch a running invocation or place mail credentials in file IPC.
   [WEB-05](change-briefs/server-pt-web-05.md) requires an enabled
   matching listener before page access. Do not replay the crash probes.
   HTTPS observations do not establish TLS properties.

## Offline verification from the repository root

```bash
git rev-parse --verify 'cisco/main^{commit}'
log=$(mktemp)
export PT_MCP_BRIDGE_TOKEN="$(cat /proc/sys/kernel/random/uuid)"
.venv/bin/python -m pytest -q tests/test_sp3_private_receipt.py \
  tests/test_sp3_private_qt.py tests/test_sp3_private_ipc.py \
  tests/test_sp3b6c_operator.py tests/test_sp3b6b_tools.py >"$log" 2>&1
result=$?
tail -5 "$log"
printf 'pytest exit=%s\n' "$result"
```

Use the local Windows interpreter for the native compiler controls.
See the local build procedure in the checkout’s `AGENTS.md` for full delivery checks.
At `1e9def6` the clean delivery gates passed on Linux and Windows.
Affected tests passed 120 with two platform skips on Linux and 122 on
Windows. The full Linux run started before final documentation and test
naming edits and passed 11,411 with 25 skipped and nine warnings. The
private kit passed 144 checks on each OS. None substitutes for the
next candidate's verification.
