# SP-3 receipt and listener investigation

**P0 BLOCKED · P1 BLOCKED.** The most useful next observation is whether the
built-in PC mail browser exposes a complete inbox on the owned recipient.
Cisco describes that display as the destination of a successful POP3
receive. The Java extension SDK independently offers a way to select an
emitter before any event. Neither route has demonstrated safe, exact
receipt in a continuing product session.

This study covers `feature/server-pt-sp3-mail` at `e54e466` and the installed
Packet Tracer 9.0.1 help. It used local reference files, compilation and
offline composition. It opened no extension connection and sent no mail.
[Previous P0 results](../engineering/change-briefs/server-pt-sp3-mail.md#p0-receipt-and-release)
and [native controls](../reference/server-pt/evidence/sp3-controls/README.md)
remain evidence of their original executions only.

## Decision and cost

| Candidate | Evidence | Cost and decision |
| --- | --- | --- |
| Built-in PC mail browser | Display behavior documented. Machine-readable contents UNKNOWN. | First test the structure of an empty view. Low discovery cost, Windows-specific integration. |
| Authenticated Script Engine mailbox | P01 had a matching callback and an empty PC list. All 16 P07 reads were empty over 31.006 s. | Independent receipt UNOBSERVABLE in those runs. Additional identical polls have little value. |
| Disposable Java observer | Signatures VERIFIED offline. Runtime identity and release UNKNOWN. | Higher cost. A second session needs its own security and lifecycle contract. Investigate only if it can resolve the missing guarantees. |
| Vendor-supported inbox or subscription census | UNKNOWN in the reviewed interfaces. | Prefer a documented, complete recipient store or positive native detach and drain guarantee if available. |
| Permanent observer | Exposure to unrelated messages, stale references and silent registrations. | BLOCKED under current ownership rules. |
| Packet trace or second POP client | Transport evidence or consumption by a different client. | UNSUPPORTED as proof of receipt by the intended PC. |

## Independent PC reader

In the installed `help/default/` tree, `model_layer7.htm` lines 530–537,
`flowcharts/POP3ClientReceivePacket.jpg` and `config_PCs.htm` lines 157–159
describe the mail browser. None promises that the PC EmailUser mailbox
mirrors its rows. A single fetch can display multiple messages.

The installed `IpcAPI` pages identify their version as 8.1.0.
`class_app_window.html` describes process and session identity,
`class_dialog_manager.html` identifies device dialogs and focus, and
`class_device_dialog.html` covers visibility and applications. No reviewed
member gives a complete inbox or body. The existing Windows UI Automation
code in `infrastructure/execution/server_pt_process_control.py` validates
an owned save prompt only. It gives no evidence of inbox accessibility.

### First discriminating experiment

1. **Offline.** Simulate two same-named devices, stale handles, a virtual
   list hiding duplicates, a cached preview, account rebinding, a focus
   change, cancellation and failed cleanup. A list with unknown total
   cardinality must never prove absence of duplicates. Refuse every
   password control before reading its value.
2. **Structure only.** In a future dedicated private lab, bind the process
   incarnation, application session, document, deployment and PC to one
   owned dialog. Repeat for a decoy. Inspect roles, supported accessibility
   patterns and row counts only, on an empty synthetic account. Stop if
   the widget is a canvas, owner identity is ambiguous, rows are incomplete
   or the view cannot be restored. No blind input, screenshots, clipboard,
   desktop-wide text scans or account setup reads.
3. **Only after a complete view is demonstrable.** Compare that PC's
   pre-fetch and post-fetch views around exactly one authenticated bridge
   request. Never click Receive as a second trigger. Require one exact new
   record per planned reference, full sender, recipient, subject, body and
   run marker, unchanged PC and account, a complete pre-fetch server copy
   and an unchanged decoy. Establish whether the visible browser updates
   for an IPC fetch. A preview or selection alone is insufficient.
4. **Before ending the operation.** Restore the original view and release
   every accessibility handle while PT stays active. Verify restoration on
   success, cancellation, error and deadline. Preserve the existing refusal
   to close with unexpected dialogs. Do not install global UI hooks.

This is a proposed local observation boundary. Its Windows availability,
privacy and suitability for a public tool remain UNKNOWN. It does not
authorize a transport change or an unattended GUI dependency.

## Java extension SDK

The installed `ipc.htm` describes external PTMP clients. The bundled Java
framework is version 9.0.0.0. The investigation matched 2,150 type pages to
class names among 2,153 JAR class files, inspected 18 public types with
`javap`, and compiled a [signature fixture](../reference/server-pt/sp3-investigation/ApiSurface.java).
The following pages are relative to `com/cisco/pt/` in the Javadoc ZIP.

| Interface | What the signature permits | What remains UNKNOWN |
| --- | --- | --- |
| `ipc/IPCObject.html`, `ipc/sim/Process.html`, `ipc/sim/EmailClient.html` | Obtain typed SMTP and POP clients, their owner devices and object UUIDs without requiring a callback argument. | Valid, stable pre-event UUIDs on this host, and identity across direct and nested handles. |
| `ipc/events/Pop3ClientEventRegistry.html` and `SmtpClientEventRegistry.html` | Filter add and remove by listener, typed client and event names. The same handle is usable at the type level for a silent listener. | Both return void and can throw an I/O exception. No authoritative subscription count was found. |
| `ipc/events/IPCEvent.html`, `Pop3ClientEvent.MailReceived.html` | Compare source UUID, class and event. Observe sender, subject, dateTime and body. | Recipient and operation ID are absent from the event. A timestamp cannot prove causal ordering. |
| `ptmp/PacketTracerSession.html`, `ipc/events/IPCEventManager.html` | Inspect connection, local thread and event queue. Close the owned extension session. | An empty local queue can coexist with unread input and executing callbacks. Session shutdown cannot certify PT-side references or a complete stream. |

A disposable observer would require independent proof that both sessions
refer to the same application instance, document and deployment. A port
or PC name alone is insufficient. Compare a pre-bound UUID against every
event, including the first. Never infer Script Engine support from Java
method names. The Java path would introduce PTMP alongside the authenticated
HTTP bridge. The [fixed transport contract](enterprise-services.md#one-deployment-and-fixed-transports)
excludes silently adding it to a product execution.

A useful lifecycle experiment would instrument callbacks before filtering,
separate registrations from invocations and retain a positive control on
the same emitter. Test silent removal, a queued callback, an executing
callback, partial installation, exceptions, a no-op remove, lost replies,
cancellation and exhausted budget. Keep the host alive. Verify local
disconnect, thread termination, no retained data and no further invocations.
Require independent native release and a queue barrier or equivalent
documented guarantee. Without those, release stays UNKNOWN even if the
control fires and the removed listener records nothing.

### Reproduce the type check

On 25 December 2026 the bundled files under `help/default/ipc/` had these
SHA-256 digests.

| File | Digest |
| --- | --- |
| `pt-cep-java-framework-9.0.0.0.jar` | `34f40bc053a436fca33ffa1502410466a978cbe8d6474b5ed884ddc224adb8b1` |
| `pt-cep-java-framework-9.0.0.0-docs.zip` | `b7e3df258759e38548652b271f1d7d2edfd63ff8d67e211c25142006175ef326` |

Set `JAR` to that local SDK JAR. OpenJDK 17.0.21.1 compiled the fixture
without diagnostics. No Java example was executed. The fixture has no
entry point and opens no connection. From the repository root, with
the JDK on PATH, reproduce the inventory and type check in Bash.

```sh
out=$(mktemp -d)
.venv/bin/python - "$JAR" <<'PY'
from pathlib import Path
from sys import argv
from zipfile import ZipFile

path = Path(argv[1])
with ZipFile(path) as jar, ZipFile(path.with_name(f"{path.stem}-docs.zip")) as docs:
    classes = {n[:-6].replace("$", ".") for n in jar.namelist() if n.endswith(".class")}
    pages = {n[n.index("com/cisco/pt/"):-5] for n in docs.namelist()
             if n.endswith(".html") and "com/cisco/pt/" in n}
    print(len(classes), len(classes & pages))
    assert (len(classes), len(classes & pages)) == (2153, 2150)
PY
javap -public -classpath "$JAR" com.cisco.pt.ipc.IPCObject \
  com.cisco.pt.ipc.sim.{Device,Process,SmtpClient,Pop3Client,EmailClient} \
  com.cisco.pt.ipc.events.{IPCEvent,IPCEventConstants,IPCEventManager} \
  com.cisco.pt.ipc.events.{Pop3,Smtp}ClientEvent{Registry,Listener} \
  com.cisco.pt.ipc.events.Pop3ClientEvent\${MailReceived,ErrorReceivingMail} \
  'com.cisco.pt.ipc.events.SmtpClientEvent$MailSent' \
  com.cisco.pt.ptmp.PacketTracerSession{,Factory} > "$out/public.txt"
javac -proc:none -Xlint:all -Werror -classpath "$JAR" -d "$out" \
  docs/reference/server-pt/sp3-investigation/ApiSurface.java
```

## Other routes and constraints

- **Missing recipients.** `model_layer7.htm` lines 494–501 describe a
  failure notice to a local sender when the recipient is absent. P06
  never sampled the origin mailbox after the action. In a new isolated
  experiment compare a fresh sender's server mailbox before and after a
  single send. Require a uniquely correlated failure notice. Retain counts
  and match flags only. No notice, or one without a unique binding, is
  INCONCLUSIVE. Keep P06 unchanged. SMTP code 2 remains insufficient.
- **Activities and webviews.** `activityWizard_assessmentItems.htm` lines
  692–722 cover configuration. The earlier Mailbox entry concerns DNS.
  `scriptModules_webViews.htm` excludes IPC events. Evaluating a script
  there delegates back to the same engine. Module options and network-file
  data stores persist data. Never use them as credential or message logs.
- **Programmable clients.** `iot_javascript_api.htm` lines 864–933 and
  `iot_python_api.htm` lines 1065–1137 describe an EmailClient with
  receive and onReceive. The stock PC connection and callback lifetime
  are UNKNOWN. Inherited project controls documented for an MCU do not
  establish stock PC support.
- **Bulk data.** Device XML serialization has no documented projection
  excluding stored passwords. Raw packet headers can contain credentials.
  Neither device backups nor packet bodies are admissible readers.
- **Long-lived broker.** A bounded table and generation IDs can limit
  local state. They cannot prove native release after device replacement,
  a file change or module restart. Do not rely on the first event to
  establish an emitter, or a no-op callback to establish detachment.

## Pair identity and scheduling

The [current fallback](enterprise-services.md#mail-under-the-event-fallback)
keeps receipt rows gated. The offline compiler experiment below enumerated
all 511 nonempty subsets of the nine directed pairs on three PCs, including
self-pairs. This enumerates plans only. It creates no all-pairs traffic.

| Fact at `e54e466` | Count |
| --- | ---: |
| Plans with a repeated sender | 448 |
| Plans with a repeated recipient | 448 |
| Plans with at least one PC in both roles | 499 |
| Messages with distinct in-plan references and four correlated rows | 2,304 |
| Retrieval rows depending only on the corresponding SMTP send check | 2,304 |
| Composite rows missing an explicit server delivery dependency | 2,304 |

The SP-3C compiler correction below the first A1 trial adds the missing
delivery edges. Repeating this enumeration with the correction gives
zero in both final rows. The other five counts are unchanged. These
counts describe the graph and do not authorize a client action.

A future coordinator must serialize operations per PC and settle each send
independently. Require both the send observation and exact delivery to the
intended server mailbox before retrieval. Group the expected references
by recipient and account. Compare the complete expected multiset to the
new client records after one fetch per group. Check multiplicities before
crediting any individual pair. Refuse a truncated scan, a mixed mailbox,
an unexpected extra message or an uncertain operation. Each pair keeps its
own reference, dependencies, provenance, outcome and reason.

The current claim is per client. The runtime reserves the PC before
`sendMail` and retains the claim even when the call returns and its state
becomes `completed`. With that session state intact the next send on the PC
is refused. The 448 repeated-sender plans compile but cannot dispatch all
their sends under this rule. Serialization alone cannot solve that. See
`test_a_foreign_claim_refuses_the_send` in `tests/test_service_mail_script_harness.py`.
Do not clear a claim or retry from mailbox presence. A future design must
prove settlement and replay protection before reusing the PC, including
when a sender later receives. Both the receipt mechanism and the send claim
need qualification. The [Q0 HTTP evidence](../reference/server-pt/evidence/q-batch-0850de3/BATCH-STATUS.md)
left ATOM-1 INCONCLUSIVE for separate evaluations. Confirm that boundary
before relying on it. Keep SMTP and POP3 on authenticated HTTP. File-only
lookup, web and native DHCP cannot switch channels mid-execution. The
existing direct server address avoids a mandatory native lookup.

### Reproduce the workload inventory

Run at the checkout root with the test dependencies installed. Keep this
inventory separate from an acceptance test. Compare the dependency
counts against the dated inventory above.

```sh
cd tests && ../.venv/bin/python -B - <<'PY'
"""Measure the existing SP-3 compiler without invoking a transport."""

from collections import Counter
from itertools import product

from test_service_mail_compiler import (
    ServiceVerificationKind as Kind,
    _pairs,
    _payload,
    _pc,
    _plan,
    _sends,
)

counts = Counter()
edges = list(product(range(1, 4), repeat=2))
for mask in range(1, 1 << len(edges)):
    pairs = [p for i, p in enumerate(edges) if mask & (1 << i)]
    plan = _plan(_payload(3, pairs=pairs))
    sends = _sends(plan)
    assert _pairs(plan) == {(_pc(a), _pc(b)) for a, b in pairs}
    assert len(set(plan.message_refs())) == len(sends) == len(pairs)
    for send in sends:
        rows = [v for v in plan.verification_expectations if v.action_id == send.id]
        group = {v.kind: v for v in rows}
        assert len(rows) == len(group) == 4
        assert all(v.expected["message_ref"] == send.message_ref for v in rows)
        ack = group[Kind.SMTP_SEND]
        delivery = group[Kind.SMTP_DELIVERED]
        retrieval = group[Kind.POP3_RETRIEVE]
        composite = group[Kind.EMAIL_END_TO_END]
        assert delivery.required
        counts["pop_depends_only_on_ack"] += retrieval.depends_on == [ack.id]
        counts["composite_missing_delivery"] += delivery.id not in composite.depends_on
    sources = {a for a, _ in pairs}
    targets = {b for _, b in pairs}
    counts.update(
        plans=1,
        pairs=len(pairs),
        fan_out=int(len(sources) < len(pairs)),
        fan_in=int(len(targets) < len(pairs)),
        overlap=int(bool(sources & targets)),
    )
print(dict(counts))
PY
```

Reopen P0 only when exact receipt and operation-specific in-session
cleanup have a documented and tested implementation path. P1 still needs
qualified evidence at the candidate source and an independent public run.
