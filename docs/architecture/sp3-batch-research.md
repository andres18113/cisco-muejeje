# SP-3 multiple messages and Windows reader preparation

**P0 BLOCKED · P1 BLOCKED.** The first candidate is PC1 and PC3 each
sending one distinct message to PC2. It exercises one recipient with
multiple messages without reusing a sender, changing a claim or making
a sender fetch. The current public path still has no qualified POP3 reader.
This study extends the [receipt investigation](sp3-observability.md)
from `f8d6488`. It used no Packet Tracer session.

## P0-C workload and identity

The 511 nonempty directed graphs on three PCs include self-pairs and
exclude duplicate edges. These counts describe plans, not network traffic.

| Sender use | Each recipient once | At least one recipient repeated |
| --- | ---: | ---: |
| At most once per PC | 33 | 30 |
| A PC sends more than once | 30 | 418 |

Of the 30 plans with multiple messages for a recipient and no repeated
sender, only three have disjoint roles. They differ by which PC receives.
Across 2,304 pairs there are 1,344 distinct sender slots summed per plan.
The remaining 960 sends exceed the retained per-PC claim. Reordering or
serialization cannot settle it. The simulated engine dispatched once for
one sender and two recipients in a batch, serially and in two threads,
including lost replies and forced replay. This says nothing about atomicity
between independent HTTP evaluations.

**Recipient correction.** At the study base, mapping an address back to
one PC assigned all recipient rows to the last PC with that account.
Eight parameter combinations covering explicit pairs and default rings
reproduced the error. The compiler now carries
the requested PC by message reference through dependency ordering.
Shared configuration remains possible. The research model excludes
shared accounts from retrieval because a mailbox cannot distinguish
consumer PCs. One PC with two accounts is excluded too. The correction
can change an affected plan's semantic hash. The existing DHCP prerequisite
rule now follows the intended PC's lease. Server presence remains an
account observation, never proof of retrieval by either PC. No support
or claim policy changes.

## P0-C evidence required for a single fetch

Cisco's installed 9.0.1 `help/default/model_layer7.htm` lines 530–550
describe a client displaying one or more messages. Its server paragraph
mixes SMTP and POP3 names. The linked `flowcharts/POP3ServerReceivePacket.jpg`
(SHA-256 `95be59d5aece5d2fd67a97906278fbea48c07dfe476c1846bf26946777aed7d4`)
describes deletion after transmission. The bundled 9.0.0.0 Java reference
`ipc/sim/Pop3Client.html` lines 194–200 documents no message selector and
an unconditional true return. Actual retention and deletion timing remain
UNKNOWN. Treat fetch as potentially destructive.

1. Pin the deployment, process incarnation, document, run, PC, account,
   server and owned window. Start with independently complete empty
   mailboxes and a decoy. Require a distinct fresh nonce per reference.
2. Keep send outcomes separate. Every planned sender needs positive,
   independent settlement. Current claims cannot provide it. A timeout,
   code 2 or mailbox presence never authorizes a retry or a claim reset.
3. Before retrieval require one complete, consistent server observation
   for the group. The Node harness reproduced identical individual
   observations for a mailbox containing A and B and for two successive
   mailboxes containing A with X and B with X. The latter never held both.
   A hidden duplicate after the 100-row scan limit can also leave one
   visible match. Refuse truncation, unknown totals and extra rows.
4. Require a fresh empty PC baseline and reserve one fetch per group before
   any effect. Use authenticated HTTP only. Never click Receive in addition
   to IPC. Quarantine a lost reply, cancellation or unknown mutation.
   A future durable reservation and cross-evaluation exclusion still
   require their own design and qualification.
5. Compare the complete new client multiset, in any order, against the
   same server envelopes. Each reference requires its exact sender,
   recipient, subject and body once. Give no group member credit on a
   missing, stale, extra, duplicated or substituted item. Preserve per-pair
   identity and failure reasons. Verify the decoy, restored view and
   released resources with Packet Tracer still running. A read-only final
   server census can characterize retention but cannot prove receipt.

The test-only model assumes trusted synthetic identities, independent
totals, ordered timestamps, settlement and teardown inputs. It exercises
the decision for one history. It neither acquires those observations nor
enforces exclusion across histories. Before reservation, cancellation,
budget exhaustion, an incomplete view or focus loss consume no fetch.
After reservation those same faults keep the budget spent with no credit.
A real independent source for the
complete server snapshot and exact PC receipt is still required.

## P0-A Windows UI Automation

The isolated PowerShell fixture owns five hidden WPF window sources.
It uses [an MTA worker](https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-threading)
and [known handles](https://learn.microsoft.com/en-us/dotnet/api/system.windows.automation.automationelement.fromhandle),
checks process identity and immediate child types, and refuses a missing
or positive password flag on the list or direct rows. The decoy tests
handle inequality. Neither process replacement nor nested controls were
exercised on Windows. It takes no target argument, reads no names or
values, installs no handlers and sends no input.

On Windows PowerShell 5.1.26100.10248 the empty list and two distinct
list items with identical labels were VERIFIED. The decoy, password box
and wrong count were refused. Two identical strings in a second list
projected as **one row**. The worker joined and the five sources were
disposed. A second comparison using one as the expected count matched
despite the two source items. The client total must come from an independent
source. UI Automation alone cannot certify completeness.
[Virtualized controls](https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-workingwithvirtualizeditems)
can also omit items. Do not scroll or realize hidden rows in a structure probe.

**Next private experiment.** First bind one empty recipient and decoy
to independently known PC and account identities in the same session.
Inspect only control types, password flags, supported patterns and counts.
Stop on stale or ambiguous ownership, focus changes, incomplete views,
provider failure, cancellation or exhausted time. Restore and verify both
views. The synthetic fixture has no Packet Tracer targeting path.
Only after that experiment can a separate control test whether IPC
refreshes the view and whether full fields are observable. Production
subject and body use identical text. A discriminating control must vary
their tails independently so a mirrored subject or truncated preview
cannot pass. Never collect credentials, raw UI trees or message text in logs.
If coverage or release remains UNKNOWN, keep the
[Java SDK](sp3-observability.md#java-extension-sdk) secondary. A new PTMP
session would require separate authorization boundaries and positive
native release evidence. There is no automatic fallback.

## Reproduction

Run the compiler, generated faults and Node integration from the root.

```sh
.venv/bin/python -m pytest -q tests/test_service_mail_compiler.py \
  tests/test_sp3_batch_research.py tests/test_sp3_batch_runtime.py
```

Run the synthetic structure test from WSL in a fresh process with an
outer deadline. The worker deadline is ten seconds. A timeout or any
nonzero exit leaves cleanup UNKNOWN.

```sh
timeout 35s powershell.exe -NoProfile -NonInteractive -STA \
  -Command '& ([scriptblock]::Create([Console]::In.ReadToEnd()))' \
  < tests/fixtures/sp3/SyntheticInbox.ps1
```
