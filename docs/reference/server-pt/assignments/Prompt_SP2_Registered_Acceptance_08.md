# SP-2 registered product acceptance

Campaign `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-08`. This work order defines
the native acceptance across the ordinary four-input MCP handler and default
catalogs for the two measured multi-site Server-PT policies.

It follows seven campaigns. Their attempts are spent and their records are
unchanged.

- `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-01` (E19) stopped before any
  configuration write. Sealed manifest
  `1d784544a728f88f1fe865697ef8120eb23cd4784d4fa57aff7328cd0d104e02`.
- `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-02` (E20) served all 11 clients and
  stopped on one unreadable reply to a DNS check. Sealed manifest
  `0b7c0c929d72264d33706e111cc210e87611e1425ad1bf59c95e20ae71eed730`.
- `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-03` passed episode 1 with 11 clients
  (E21, sealed manifest
  `2a2064e60ff0a97d0f6e67e69f97bc424a1a668211b5155cc9b4094b14797d9d`) and
  stopped episode 2 with 54 clients (E22, sealed manifest
  `16363f54f90bbf599b0ed8bbcc8d24177d6544fe6067490359f3a4c897d082bb`). In E22
  Packet Tracer leased three addresses to two clients each, because the
  clients were still asking when the pools appeared.
- `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-04` stopped episode 1 (E23, sealed
  manifest
  `a0b32dc5bfac75d421ea20283ed5cee8f3e5351b6e79f7a2844c4603f3d142e9`). All 11
  clients settled, were started 1.3 s apart and held correct leases. One client
  in each branch then got no DNS or HTTP answer.
- `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-05` passed both episodes (E24, sealed
  manifest
  `5f060b91858879507d17206e02a8770f058d9b97cd7c4a255f61d51debc6855a`, and E25,
  sealed manifest
  `a77a5efe6f72dd561c858e250e7cc21ef6c11c3d40f6686b828eacd7dacd4603`). An
  independent audit accepted that evidence and found defects in the delivery
  code: readings that did not have to match their request, a recovery bound to
  the test server's name, an opening without proof of its checks, a complete
  lease scan for each client start and refusals without client rows.
- `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-06` passed both episodes on the corrected
  code (E26, sealed manifest
  `3ab929a51897ea98f4b5fc228113e3e9ff18898133a2e416e420b28d1447d9c0`, and E27,
  sealed manifest
  `84ee79a08505bb8d999505bd7c902a403ca725554a7d71576c86e0cfef75ab55`). The final
  review accepted that evidence and found cases that those runs did not meet: a
  complete census could settle a start that no paced reading had settled, a
  confirmed lease could change its address, two client readers could disagree,
  refusals and errors kept too little of what was read, and one failed relay
  stopped the segments that do not depend on it.
- `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-07` stopped after episode 1 (E28, sealed
  manifest
  `ca603f51a9334a1aad796e2540d6b675e3ee27d7089d9907dbf029ab2b1752ca`). All 93
  service checks of the 11 clients were verified. The windows of Packet Tracer then
  changed while its save prompt was open, the retirement guard did not answer, and
  no exit was observed. Episode 2 was not opened.

The product waits, with read-only checks and a finite bound, until no selected
client is asking for an address, before it sends any server DHCP effect. It then
keeps one client start outstanding at a time: the next client starts only when a
reading at least 10 s later shows that the last exchange ended. A complete census
precedes the first start and follows the last one. Between them each reading
observes the started client, the next one, the server policy and the end of each
lease table. Only such a reading settles a start. When it does not confirm the
planned state, a complete census decides whether the run may go on, and that start
stays open. A confirmed client must keep the same address, hardware address, port
and pool to the end of the run. When other windows change before the save prompt is
answered, the retirement guard reads them again, at most three times, and keeps each
reading. Both episodes are repeated, episode 1 before episode 2, and nothing else runs
on the computer meanwhile.

This campaign has its own ledger, allowance and attempts.

This document grants no attempt by itself. On 2026-12-24 the operator approved
one bounded review and then the repetition of both episodes under a new campaign,
within the standing authorization for the SP-2 LIVE attempts. It covers an episode of
this work order only when that review is closed, and the complete Linux and Windows
checks and the preflight pass on the exact published commit, within the limits below. The
opening must carry the record of those checks for that commit and tree. Episode 2
opens only after episode 1 passes.

## Evidence and scope

Activate this work order only after the maintained verifiers accept the
sealed E12 mixed record and the sealed E18 capacity record, and each
default grant names the matching seal. E18 is the completed run of
`SERVER-PT-SP2-CAPACITY-RECOVERY-05`, manifest SHA-256
`4b4eea88964c5290604d54a6c46b3792cd70e8429d3566fa473487eca34ad697`.
Both local archives must match the compiled evidence references. Use build
`9.0.1.0858` and the existing fixed `file` channel with the exact published
source and tree, passing local affected checks, and the checkout-local
process identity. Use fresh disposable laboratories, one at a time, with a
revalidated empty baseline and a durable owned launch before effects.
Hosted CI can run alongside these experimental attempts. Record its result
separately for delivery.

| Episode | Topology and selected clients | Maximum qualification operations | Maximum qualification seconds |
| --- | --- | ---: | ---: |
| 1 | DHCP-02, 5 HQ, 3 BR1 and 3 BR2 on one Server-PT | 3,200 | 3,600 |
| 2 | DHCP-03, 36 HQ, 13 BR1 and 5 BR2 on one Server-PT | 6,000 | 10,800 |

Each declared scope is one native `serverPool` and two routed named pools
on the same process. Use one attempt per episode. A failed or ambiguous
attempt settles as incomplete and consumes its recorded allowance. A
different state or a changed effect requires prospective review under its
own attempt. Unknown outcomes can be recorded and safely retired without
replaying the uncertain operation.

Use the registered `pt_apply_enterprise_services` handler with exactly
its existing four arguments. Both device and service capability catalogs
must use their production defaults. The default service catalog admission
may only select the exact, complete policy supported by the corresponding
native archive. Record the exact matched grant, sealed source and effective
catalog identity with the durable, reloaded product outcome.

## Resources and cleanup

Keep 600 seconds per side for local opening and retirement around each
qualification. Allocate 9,200 ordinary operations and 16,800 ordinary
seconds across both episodes, plus 1,000 operations and 600 seconds of
protected campaign cleanup. Respect each profile's existing protected
stage budget. The campaign ceiling is 10,200 operations and 17,400 seconds.
Keep accounting for all attempts, including refusals and incomplete
restoration.

The owned session may be created, configured, restored and gracefully
retired. The exact disposable document's save prompt may be discarded
through the maintained retirement guard. Force termination and effects
against an unverified process, build, mailbox or workspace are outside
this grant. Preserve original records and a fresh process, mailbox and
coordination census after each exit.

## Acceptance

For each simultaneous cohort, verify every selected PC's DHCP mode, IP,
mask, gateway and DNS, exact IP/MAC/physical-port/pool attribution, unique
leases and at least two valid stable observations. Require one authority
per segment, intended pool ranges and exclusions, matching relay policy,
and forward and return routing. From each client verify the first HTTP
request by IP, DNS with the DHCP-provided resolver and HTTP by name, with
the observed targets and marker. Verify cleanup and reload the durable
result cited by the handler.

Exercise conflicting authorities, wrong pools, duplicated identities,
misconfigured relay and unknown acquisition outcomes in the appropriate
controlled tests. A client that is still asking for an address when the wait
ends stops the episode before the first service effect. Preserve their refusals and bounded effects. A helper
baseline that cannot be read stops the episode before the first write and
keeps the bounded console text that explains it. Publish the
summary, hashes, scope and code. Keep native originals local. Additional
demand, addressing, builds and channels require their own qualification.
