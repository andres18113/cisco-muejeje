# SP-3B.4 SMTP and server mail with POP3 disabled

**Dispatch and server delivery were VERIFIED with the POP3 listener off**
in one owned two-PC lab. Public execution remains **BLOCKED**.
The [record](sp3b4-a1-01.json) covers Windows Packet Tracer 9.0.1.0858,
authenticated HTTP, deployment `qualification/sp3b4-a1-01` and public
configuration run `2026-12-26T16-13-28Z-e80e9f7c`.

## What can be separated

| Capability | Finding | Boundary |
| --- | --- | --- |
| Paired configuration | VERIFIED | The public tool initially enabled SMTP and POP3. Provisioning with SMTP alone is UNKNOWN. |
| SMTP request | VERIFIED | One guarded native request returned boolean true after POP3 was disabled. Authentication remains UNKNOWN. |
| Server copy | VERIFIED | Two complete reads matched the same envelope and content. This reader used no PC or POP3 getter, listener, credential or fetch. |
| Server delivery | VERIFIED | Both the identified dispatch and the exact server copy were observed. |
| Client receipt | UNOBSERVABLE | No client retrieval was attempted. |
| Public operations | BLOCKED | The proposed request and status operations have no production grants. |

The [work order](../../../../engineering/change-briefs/server-pt-sp3b4.md)
remains frozen. T1 and T2 use commit
`b2a2bb3a42564af6698a0f20fad66ae467a4bacf`, tree
`682e157fc52ddd228c2e25639b98a0bb21799db9`. T3 used that same
candidate under the operator's explicit LIVE authorization. The
[public contract proposal](../../../../architecture/sp3b4-service-contract.md)
keeps the proposed result lookup independent of any live session.

## SP3B4-A1-01

1. The public `pt_apply_enterprise_services` operation ran in paired
   `state_only`. Four direct checks and two independent configuration
   readings agreed. Both mailboxes were empty. The switch observation
   admitted all three access ports on VLAN 50 after nine samples.
2. The private operator disabled only POP3. Four separate challenges
   confirmed SMTP on and POP3 off at the change, before the baselines,
   before submission and after monitoring. The SMTP flag was also
   checked in every server read. No continuous observation of POP3
   between those points is claimed.
3. The operator checked the sender PC profile, including its configured
   POP3 address, separately from the server-only baseline. After both
   baselines it used the production send runtime once. The sender was
   `user01` on `HQ-DEFAULT-PC-01`. The target was `user02` on
   `HQ-DEFAULT-SERVER-01` at `10.92.0.2`. Both addresses used
   `sp3a-a1-dc72cc7ec6d9.lab.example`.
4. The server reader checked both accounts together and matched sender,
   recipient, subject and full content against the synthetic message
   `msg/7e114cdbf33901e56de719335baf221a`. Only counts and comparison
   results left the mailbox reader. The synthetic text can be reproduced
   from the nonce. The archive contains no credentials or raw mailbox text.

| Sample | Sender items | Recipient items | Exact recipient matches |
| --- | ---: | ---: | ---: |
| Before dispatch | 0 | 0 | 0 |
| 2.24 s from submission | 0 | 1 | 1 |
| 3.73 s from submission | 0 | 1 | 1 |

There was no duplicate in the two owned accounts at either observation.
A later duplicate remains possible. The final flags and closure are
required alongside the delivery record when evaluating independence.

## Security and lifetime

The monitor admits up to 16 reads, with at most five seconds requested
per read and a 40-second window from submission in this lab. The native
getter returns a complete vector before the 100-item limit can be
applied. Limit use to known empty, isolated accounts. Expiry ends
evidence admission. It cannot interrupt native work already in progress.
No background monitor or event listener was created.

An offline authenticated loopback test retrieved a synthetic send
command from the queue **after** its waiter expired. A late reply
received HTTP 410 and could not satisfy a fresh request. The durable
sender and message reservations remained occupied across an interpreter
restart. Expiration does not prove deletion of a queued credential.
A public release needs an enforceable command lifetime and authorization
boundary. Keep every spent sender quarantined, including after delivery.

Two workspace checks matched the blank realtime baseline. Process
retirement was VERIFIED with an empty exit census and no remaining
campaign lock. No inference about in-session release of an existing
listener follows from closing this lab.

| Phase | Minutes |
| --- | ---: |
| Startup, ownership and retirement | 0.94 |
| Fixture, bridge and baseline | 0.08 |
| Deployment | 0.22 |
| Public configuration | 0.29 |
| Independent readback | 0.06 |
| Forwarding, controls, dispatch and observation | 0.76 |
| Workspace cleanup | 0.17 |
| Total before rounding phases | 2.51 |

Claude reviewed the code and private launcher statically through Agents
Muejeje. The operator checked both inventories, test results and native
records. The archive includes selected original readings and hashes of
the private files. `tests/test_sp3b4_native.py` reconstructs the operation,
checks the two reservation digests, replays the recorded samples and
rejects inconsistent flags or closure. These tests exercise the recorded
evidence only. See the [prior controls](../sp3b/README.md) for lost
replies, absent recipients and disabled SMTP.
