# SP-3C.4 routed LIVE qualification

Risk L. The first two trials used feature/server-pt-sp3-mail at
`a9aee50eb0a74e9c9cb22376757bd6c51d0c281d`. This record begins at
`fdfb3ba` and preserves both failures. Scope covers one ordered pair on
the static A2 or A3 fixture. Exclude acceptance, general account access
and any reuse of an uncertain retrieval.

## Specs

1. Index immutable redacted summaries separately from private source
   inventories, local logs, credentials and the durable operation histories.
   Keep the original result and any reviewed lifecycle recovery distinct.
2. Require consistent configuration, physical topology including managed
   power, local access and forwarding, bidirectional path and reachability
   evidence before dispatch. Inspect the exact recipient row without
   entering its PC before spending a new mail permission.
3. Use the registered setup path, the official mail client and read-only
   status. Leave authentication unknown when the platform cannot observe
   it. Count a receipt only after independent server and endpoint evidence.
4. Keep each original lock until cleanup, native exit, desktop release
   and supervision are proved. Preserve pending message history even after
   the physical campaign lock is gone.

## Tasks

- Check both histories against their pinned inputs and assert independent
  request and recovery results in the repository. Specs 1, 3, 4.
- Rehearse isolated inspection, monitor failure, graph drift, transport
  cancellation, late reservation and supervised shutdown. Specs 2–4.
- Require independent review of each fresh identity and exact inventory
  before launch. Preserve every refusal and never reissue a spent action.

## Log

[A2-30](../../reference/server-pt/evidence/sp3c/a2-30.json) stopped on the first
ping. The count check expected nine physical devices and omitted the portless
power device. Recovery proved that inventory, three idle samples and release.
The original ping result remains inconclusive. There was no mail dispatch.

[A2-32](../../reference/server-pt/evidence/sp3c/a2-32.json) distinguished the
managed device. Both client paths reached the server on the first attributed
ping. The public setup remained PARTIAL and state-only readbacks matched.
The official client obtained VERIFIED server delivery and an identical status.
The workspace helper then returned UNKNOWN. Neither Save nor Receive was
authorized. The reason for the helper failure is unproven. Four witnessed
states matched the unchanged local seal before and after isolated recovery.
The retrieval claim is permanently held. Both recoveries preserved the managed
device and produced two empty Realtime readings, native exit zero, no web
helpers and release of the dedicated desktop and lab lock.

### Comparison with the positive A1 receipt

On 28 December a separate read-only check from `9e5932a` compared the
original Windows files with the tracked records. It recomputed each JSON
evidence digest using sorted keys and compact separators, checked the
source trees and configuration records, and compared the request with the
stored status. Neither Packet Tracer nor an authorization service was used.

For [A1-29](../../reference/server-pt/evidence/sp3c/a1-29.json), all
39 published file hashes matched. Seven server observations agreed with
the baseline, delivery and removal. Six distinct PC challenges gave
four empty readings followed by two exact readings. The final response
preserved the original trace with only the client receipt and derived
digest changed. The [later status](../../reference/server-pt/evidence/sp3c/a1-29-status.json)
agreed on both the observation and the resulting evidence digest. The
checker rejected 13 in-memory faults, including duplicate challenges, a
different PC copy, a remaining server copy and a crossed operation even
when the derived digests were recomputed. All 84 private files retained
the same fingerprints.

For A2-32 the 87 original files matched the published inventory. The
network observations, dispatch, two positive server counts and stable
initial lookup were present. There was no PC proof or subsequent receipt.
The original attempt failed and the retrieval remains reserved. Neither
replay establishes a fresh operation or proves authentication.

### A3 access timing

On `0c96134b`, A3-37 read back all nine accounts and the required static
routes. At BR1 the first VLAN 10 access group had 22 samples in 30.029 s.
Eleven showed four ports listening, nine showed all four learning and
two lacked rows. No forwarding sample qualified. The switch returned to
its prompt, no ping or send took place and the witness retained its
initial entry. The supervisor removed 16 devices, checked restoration
twice and released the desktop and lab after normal process exit.
The observation remains `INCONCLUSIVE` for connectivity.

A3-49 allowed 45.028 s after setup before measuring. Ten observations
then showed listening and eight showed learning. All four ports were
still learning on the last sample. At 30.049 s the gate stopped. As in
A3-37 the supervisor released the lab without a ping or mail request.
The private inventories covered 158 files for A3-37 and 159 for A3-49.

The first group had no extension budget. The operator allocated the
sum of the base windows. The gate reserved every later group's window,
leaving exactly 30 s for BR1. For A3-50 remove the passive wait and
give the gate that 45 s for observation. The existing runtime can use
it only with qualified transition evidence and the simulation clock.
Require timely forwarding on every interface. Keep the original call
limits, 900 s overall deadline, cleanup reserve, mail permissions and
60 s network freshness check. A synthetic IOS exercise reproduced three
failures before the change. Afterward, the measured transition passed.
Blocking, missing convergence and an unqualified delay still refused.

In [A3-50](../../reference/server-pt/evidence/sp3c/a3-50.json), the first
four BR1 ports reached FWD at 32.717 s and the four BR2 ports at 32.677 s.
Both used three simulation clock readings. Four access and three routed
groups passed. The selector matched all 16 device rows before SMTP.
A fresh status-only session confirmed receipt on BR1 PC01. The native
process exited normally and the supervisor released the lab. In the
earlier [A2-36](../../reference/server-pt/evidence/sp3c/a2-36.json)
the same selector matched nine rows and the HQ recipient was confirmed.
