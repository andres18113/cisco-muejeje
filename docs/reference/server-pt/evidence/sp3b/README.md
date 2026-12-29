# SP-3B SMTP dispatch and server mailboxes

**One identified request and its delivery to the intended server mailbox
were VERIFIED** in [POS-02](sp3b-pos-02.json). This result applies to
Packet Tracer 9.0.1.0858 on Windows with an authenticated HTTP bridge.
Public end-to-end email remains **BLOCKED**. No new client receipt,
listener release or authentication capability is claimed.

The [work order](../../../../engineering/change-briefs/server-pt-sp3b.md)
is frozen as launched. B1 and B2 ran at
`afdead1ea7119684890b6906e8e8fc34285167c5`, tree
`e0d393638a71321ec6b761658c3d5be1a2fe09ce`. B3 comprises the six
records below, including the two incomplete attempts and the
supplemental isolated controls. All used the same product tree.

## What ran

The public `pt_apply_enterprise_services` tool configured paired SMTP
and POP3 in `state_only`. It sent no mail. After fresh configuration,
address and empty mailbox checks, the private qualification operator
checked switch forwarding for each planned access port and the A2
router trunk in both VLANs. Forwarding was sampled once per VLAN before
the cases. It does not prove end-to-end reachability.

On the same deployment and HTTP channel the operator used the production
send runtime. No catalog changes or public behavioral grants were made.
Each message used a new 128-bit nonce. The operator reserved the PC and
message on disk before the single allowed request. The generated script
claimed the PC before calling `sendMail`. Neither reservation is cleared
on a missing reply. This bounds submissions by this operator. It gives
no general exactly-once guarantee for the simulator or the network.

## B1 and B2 positive observation

| Field | POS-02 |
| --- | --- |
| Public run | `2026-12-26T15-43-39Z-7151f8ca` |
| Sender | `HQ-DEFAULT-PC-01`, `user01@sp3a-a1-9c5e3dbcd459.lab.example` |
| Recipient | `user02@sp3a-a1-9c5e3dbcd459.lab.example` |
| Server | `HQ-DEFAULT-SERVER-01`, `10.92.0.2` |
| Message ID | `msg/b215d4b055d168bb3a8e59a5227224d5` |
| Subject and body | Each equals `MCP-E6-MAIL-` followed by the nonce after `msg/`. |
| Dispatch | One request, one correlated result, native boolean `true`. |
| Before | Both owned accounts present and empty. |
| After | At 2.31 and 3.87 seconds from submission, zero items for user01 and one exact item for user02. |

The reader checked PC ownership, configured account, server identity,
domain, account identities and message fields in the simulator. The
reader exported counts and exact matches only. The sender, recipient,
subject and body had to match together. Each challenge binds the action,
ordered accounts and sample index. Incomplete or unrelated replies cannot
verify delivery. The two samples establish no duplicates or other mail
in the two accounts at those times. Later arrivals, intermediate states
and other accounts remain UNKNOWN.

## B3 controls

A boolean `true` appeared even with an unused IP and a disabled listener.
The verified result in the request column is the native call only.

| Case | Request | Server delivery | Observation |
| --- | --- | --- | --- |
| [POS-01](sp3b-pos-01.json) | BLOCKED | UNKNOWN | PermissionError during the poll phase. Zero commands, zero reservations. The later independent bind succeeded. The original cause remains UNKNOWN. |
| [LOSS-01](sp3b-loss-01.json) | UNKNOWN | UNKNOWN | One request. The adapter deliberately withheld the correlated reply. Two fresh samples through 3.89 s each showed one exact recipient copy. No resend. |
| [NEG-01](sp3b-neg-01.json) wrong SMTP credential | VERIFIED | INCONCLUSIVE | Six samples through 9.74 s showed six empty mailboxes. |
| NEG-01 absent sender account | VERIFIED | INCONCLUSIVE | Absent envelope user, existing configured PC user. Six empty samples through 9.88 s. |
| NEG-01 absent recipient | VERIFIED | FAILED | The required exact-delivery check failed. The recipient lookup stayed null. All six samples through 9.80 s found one unmatched item in the sender's mailbox. Its cause is UNKNOWN. |
| [UNUSED-02](sp3b-unused-02.json) | VERIFIED | INCONCLUSIVE | The request targeted unassigned local address `10.87.0.5`. Both mailboxes were empty in six readings through 9.96 s. |
| [OFF-02](sp3b-off-02.json) | VERIFIED | INCONCLUSIVE | SMTP was off while POP3 stayed on. Six empty readings through 10.63 s. Afterward both flags were independently VERIFIED off. No POP3 fetch ran. |

NEG-01 stopped on unexpected mail. No item was deleted and no spent
message was repeated. POS-02, UNUSED-02 and OFF-02 each used a fresh
two-PC lab with separate deployment, credentials, nonce and reservations.
Silence establishes neither protocol rejection nor its cause.

### Authentication and negative controls

The first four rows replay the original private HTTP experiments on
Packet Tracer 9.0.1.0858. The launchers select which synthetic inputs
to use. The recordings contain account-presence checks and protocol
observations. They do not reveal the passwords stored by Packet Tracer
or prove that a credential was validated. Authentication stays **UNKNOWN**.

| Controlled input | Observed result | Limit |
| --- | --- | --- |
| [P01](../sp3-controls/p01.json) matching SMTP and POP3 inputs | SMTP code 2 and one matching server copy. After one fetch a callback matched sender, subject and body. | The callback lacked the destination. The independent PC read was empty. Exact client receipt is UNOBSERVABLE. |
| [P04](../sp3-controls/p04.json) wrong SMTP credential | SMTP FAILED with code 11. Both server accounts were present. The recipient mailbox was empty at the recorded poll. | The code cannot distinguish a bad credential from other causes. No fetch ran. |
| [P05](../sp3-controls/p05.json) matching SMTP and wrong POP3 credential | SMTP code 2 and one matching server copy. POP3 FAILED with code 9. The same server copy remained. | Both accounts were present. The POP3 error supplied only a response code. |
| [P06](../sp3-controls/p06.json) missing recipient | Account lookup returned null before and after the request. SMTP still returned code 2. | Delivery INCONCLUSIVE. There was no target mailbox to inspect. |

The installed Cisco 9.0.1 reference under `help/default/IpcAPI` calls
SMTP 11 and POP3 9 user-not-found responses
(`class_smtp_client.html` line 180 and `class_pop3_client.html` line 165).
The positive account reads in P04 and P05 preclude treating either code
as proof of account absence. The return of `getMailIpc()` is always
true according to `class_pop3_client.html` line 187. These historical
callbacks never established safe in-session detachment.

`tests/test_sp3b_controls.py` binds each reviewed launcher digest to the
sealed manifest and checks that changing the summary cannot change the
assessment. Injected SMTP 6 and POP3 4 are timeout controls. Additional
synthetic codes cover peer reset, name resolution, protocol errors and
ambiguous responses. These offline cases grant no native capabilities.

## Timing and cleanup

Minutes per phase, rounded separately. Start and exit include ownership
checks and retirement. Preparation covers the fixture, bridge and baseline.
Qualification includes waiting for forwarding, dispatch and mailbox reads.

| Run | Start and exit | Preparation | Deploy | Public | Readback | Qualification | Cleanup | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| POS-01 | 1.11 | 0.02 | 0 | 0 | 0 | 0 | 0 | 1.13 |
| LOSS-01 | 0.92 | 0.09 | 0.23 | 0.31 | 0.06 | 0.66 | 0.17 | 2.44 |
| NEG-01 | 1.14 | 0.08 | 0.47 | 1.26 | 0.11 | 0.72 | 0.29 | 4.08 |
| POS-02 | 0.88 | 0.08 | 0.23 | 0.32 | 0.06 | 0.67 | 0.18 | 2.43 |
| UNUSED-02 | 1.31 | 0.09 | 0.24 | 0.33 | 0.07 | 0.78 | 0.18 | 2.99 |
| OFF-02 | 1.20 | 0.10 | 0.23 | 0.32 | 0.07 | 0.87 | 0.19 | 2.98 |

The operator explicitly authorized bounded LIVE testing. Every invocation
had 30 minutes including five reserved for cleanup. All six retired
with no outstanding process or lock in the closing census. POS-01 left
the workspace untouched. The other five matched the blank realtime
baseline twice after removing owned devices. Closing status covers the
procedure and retirement only. It cannot establish listener release in
a continuing session.

## Reproduction and review

`tests/test_sp3b_native.py` checks archive digests, the Windows byte
encoding of retained readings, public record bindings, request IDs and
both reservation hashes. It reconstructs each planned secret reference
from the fixture for digest verification. Credentials and mailbox text
are excluded. The public records are selected fields with a digest of
the private original. The manifests also cover private files omitted
from these extracts. An offline replay cannot repeat the native actions.

The first Claude review found that a send could precede forwarding.
Three offline cases reproduced that omission. The new guard rejected
each before any reservation. Claude reviewed the fix and the isolated
supplement statically. The operator ran the tests and checked the
inventory digests. The initial full Linux run refused an unrelated
simulated SP-2 launch. A backward clock step reproduced the refusal on
the captured fixture. Its original clock reading remains UNKNOWN.
The unchanged candidate passed the full rerun.
