# SP-3 send reservations and the Java SDK

**P0 and P1 BLOCKED.** Releasing a sender's reservation can admit a
delayed duplicate. A Java listener can also receive an event from before
its registration. Both findings were reproduced offline. Neither experiment
connected to Packet Tracer. The [P0-A1 work order](../engineering/change-briefs/server-pt-sp3-p0-a1.md)
covers a separate empty-view experiment.

## Releasing a send reservation

`tests/test_sp3_send_reservations.py` used the production generator on a
compiled PC1→PC2 and PC1→PC3 plan. The Node double retained the original
script and simulated delivery. Only the double lost its reservation.
The evaluations were sequential. They preserved the sequence counter and
did not simulate a full engine reset or overlapping dispatches.

| Experiment | VERIFIED offline |
| --- | --- |
| Normal response or lost response, each with and without a post-effect exception | One dispatch. A fresh Python runtime observed one matching server copy. The second recipient was refused. Replaying the original script while the claim remained did not dispatch. |
| Inject reservation loss in each of those four histories | The identical original script dispatched again. The server double then held two matching messages. The sequence increased after the duplicate. |
| Force a successor in the double | The successor blocked the first script while its claim existed. Removing the successor's claim let the original script dispatch again. |

A reservation prevents replay. Settlement answers whether the previous
effect is known. They have different lifetimes. Neither a matching server
copy, a returned call, an increased sequence, a timeout nor a new Python
runtime proves that delayed work cannot execute. No production claim was
changed. Keep one send per sender in this research and retain the original
claim on any ambiguous outcome.

A future release protocol must keep the legacy per-PC key occupied while
older scripts can reach it. An independent history that those scripts
never consult cannot protect a vacant slot. Before admitting a successor,
prove the same session, deployment, PC and account, independently settle
the previous effect, and exclude unfinished work. Consume each fresh
operation identity atomically before dispatch and continue rejecting the
old identity after every successor. Loss of that history must block reuse.
[HTTP ATOM-1](../reference/server-pt/evidence/q-batch-0850de3/BATCH-STATUS.md)
remains INCONCLUSIVE across separate evaluations. There is no demonstrated
safe in-session release protocol. A suitable first multi-message test
therefore uses [two distinct senders](sp3-batch-research.md#p0-c-workload-and-identity).

## Java SDK trial

[RegistryTrial.java](../reference/server-pt/sp3-investigation/RegistryTrial.java)
executed Cisco's `Pop3ClientEventRegistry`, UUID implementation, event
decoder, filtered add and remove methods and `processEvent` on OpenJDK
17.0.21.1. Public interface doubles supplied a client UUID and intercepted
subscription writes. A normal write had no native peer. All payloads
were synthetic. No credentials, sockets or live subscriptions were used.

Six fresh JVMs gave identical counts on the installed SDK. The driver
checks callback identity and payload outside the callback via a retained
mismatch flag. A removal deadline yields INCONCLUSIVE and a nonzero exit.
The following
observations apply to this SDK and these schedules only.

| Condition | VERIFIED offline |
| --- | --- |
| Two observers on one UUID | Both fired once. After local removal the target stayed at one while the control reached two. |
| Silent or active target with another emitter | The target stayed at zero or two callbacks after removal. The other emitter's control reached two. |
| Delayed event | An event created before removal and dispatched by the fixture after replacement on the same UUID reached the replacement once in both cases. |
| Callback held at a latch | Removal returned before the callback was allowed to finish. Both worker tasks later finished and the executor terminated. |
| Injected write exception on add | Add threw. The next event produced zero local callbacks. |
| Injected write exception on remove | Remove threw. The original listener was still called once. No cleanup credit. |

The latch tested concurrent SDK calls. The delayed event was held by the
fixture outside the registry. Neither is an observation of PTMP scheduling.
A fresh listener and matching UUID cannot establish that a message belongs
to this operation. Local removal cannot certify callback completion or
release of upstream references. Native subscription counts, queue drainage
and release remain UNKNOWN. Java stays secondary. It cannot replace
authenticated HTTP for mail or be silently added to a product execution.

### Reproduction

Run the Python tests in the checkout environment with Node available.

```sh
.venv/bin/python -m pytest -q tests/test_sp3_send_reservations.py tests/test_sp3_batch_runtime.py
```

Set `JAR`, `CODEC` and `LOGGING` to the local files below. The Cisco JAR
alone failed to initialize the registry because Commons Codec was missing.
Ubuntu packages were checked against APT metadata and extracted locally
without a system installation. No binaries are redistributed.

| Variable | Source | SHA-256 |
| --- | --- | --- |
| JAR | Packet Tracer 9.0.1, `help/default/ipc/pt-cep-java-framework-9.0.0.0.jar` | `34f40bc053a436fca33ffa1502410466a978cbe8d6474b5ed884ddc224adb8b1` |
| CODEC | libcommons-codec-java 1.16.0-1 | `de28d89b07695054a0b88f75ff40a453f8fe803cdc7d6fc326bbbc4d2b79edda` |
| LOGGING | libcommons-logging-java 1.3.0-1ubuntu1 | `4750b683bbe15e13d97b2954e750542ef9f57dc7875b47addc6749faf9849c9d` |

```sh
out=$(mktemp -d)
javac -proc:none -Xlint:all -Werror -classpath "$JAR" -d "$out" \
  docs/reference/server-pt/sp3-investigation/RegistryTrial.java
timeout 15s java -cp "$out:$JAR:$CODEC:$LOGGING" RegistryTrial
```

## P0-A2 feasibility

**BLOCKED for LIVE.** Define P0-A2 as one controlled fetch of one exact
message into a previously empty, independently bound stock PC inbox.
Multi-message and repeated-sender campaigns are outside this decision.

| Prerequisite | Current result and discriminating check |
| --- | --- |
| Ownership and safe access | UNKNOWN. The installed IPC reference at `IpcAPI/class_dialog_manager.html` documents lookup by device name and focus. `class_device_dialog.html` describes visibility and tab controls. Neither identifies the inbox control or binds a Windows handle to an account. Require P0-A1 with a decoy and restoration first. |
| Complete recipient view | UNOBSERVABLE in P07. Sixteen PC reads stayed empty. The Windows fixture exposed two equal strings as one row. Require an independent total and a duplicate control. Empty-view structure cannot establish this. |
| Independent full fields | UNKNOWN. The production subject and body use the same marker. Require distinct synthetic tails, sender and recipient, a stale preview control and an unchanged decoy. Do not authorize content reads under A1. |
| Causality and release | UNKNOWN. Verify an exact server snapshot, one reserved authenticated fetch, a later full client delta without a second trigger and in-session restoration. Neither a vanished server message nor a Java callback suffices. |

A2 may be reconsidered after the structural control and a credible source
of independent cardinality exist. Require its own bounded work order,
privacy checks and exact-source review. The first A2 trial need not
release a sender for reuse. It must keep uncertain sends and fetches
quarantined and prove cleanup of its own observers. No production grant
follows from a private result.
