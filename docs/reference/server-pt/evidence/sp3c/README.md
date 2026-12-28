# SP-3C A1 mail and client receipt

**A1-29 verified one exact message on the intended PC.** The isolated
operator's `pt_mail_status` reported the receipt after a private supervisor
fetched the message and recorded two matching PC observations. The lookup
itself performed no retrieval. Authentication remained `UNKNOWN`.

These Windows trials used Packet Tracer `9.0.1.0858`, one Server-PT,
two wired PCs on one VLAN and a direct private server address. Each
lab had its own setup, operation and reservations. The recorded sources
and inventories apply only to the named trials. The digest of the
extension actually loaded in Packet Tracer remained unknown.

## What each run established

| Record | Source | SMTP and delivery | Recipient and stored status |
| --- | --- | --- | --- |
| [Discovery 26](discovery-26.json) | `f61bab4` | Private diagnostic | The preview did not match the expected body. The original result remains `INCONCLUSIVE`. |
| [Discovery 27](discovery-27.json) | `f61bab4` | Private diagnostic | The new trial verified the recipient's mailbox directly during and after the UI session. |
| [A1-28](a1-28.json) | `37acec7` | Public request and verified delivery | The first lookup matched the request. A separate private observation then verified the PC copy. There was no recorded post-retrieval lookup. |
| [A1-29](a1-29.json) | `04f72a8` | Public request and verified delivery | A fresh status-only host returned the recorded client verdict twice, with identical bytes and an unchanged witness. |

In A1-28 and A1-29 the official MCP client called
`pt_apply_enterprise_services` in memory, then reached the
[isolated mail operator](../../../../tools.md#isolated-mail-operator)
over loopback HTTPS. The Packet Tracer bridge used authenticated HTTP.
The paired state-only setup returned `PARTIAL`. Both accounts and both
client profiles matched the non-secret readbacks. Four credential
checks remained unverified, one per account and one per client.
The setup itself sent no message.

Each request sent one synthetic message from PC-01 to PC-02.
`pt_request_mail` and the initial `pt_mail_status` reported delivery
to the server and `UNOBSERVABLE` client receipt. The private supervisor
used a separate authorization for Save and Receive on the isolated
desktop. Four PC observations were empty before Receive. Two fresh
readings then found exactly one copy matching the sender, recipient,
subject and body, including after the dialog closed. The last two server
observations found no remaining copy. These counts cover the sampled
states. They do not establish how the client rendered the body.

Both labs restored their baselines. Packet Tracer exited with code zero,
the private desktops were released and the send reservations remained
in their respective histories. A1-29 also recorded five distinct witness
heads and agreement with the final local seal.

## Recovery after the A1 lab closed

On 28 December a [separate reader](a1-29-status.json) at `79f597b`
checked the original A1-29 receipt. Packet Tracer was closed. The
Windows host exposed only `pt_mail_status` over loopback HTTPS.
Two official SDK reads matched each other byte for byte and matched
the original delivery and client evidence. The independent witness
retained its five heads. The operator revoked status access and verified
that the listener was gone. Authentication remained `UNKNOWN`. This
lookup sent and fetched no mail.

The [operator guide](../../mail-operator.md) explains how to test
the reader offline and what the original operator needs for recovery.

## Routed A2 investigations

Both isolated A2 attempts on `a9aee50` used six accounts, nine planned
devices and eight links. Both ended in failure.

- [A2-30](a2-30.json) stopped before dispatch. The first ping could not
  be attributed because the physical count omitted a portless power device.
- [A2-32](a2-32.json) verified both client paths, dispatch, server delivery
  and the first stored lookup. A private workspace check then returned
  `UNKNOWN`. The client observation remains unresolved. No retrieval
  permission was spent on Save or Receive.

[Reviewed recovery](../../../../engineering/change-briefs/sp3c-routed-qualification.md)
restored the workspace and released each isolated desktop. The A2-32
retrieval reservation remains held. These runs establish no routed receipt.

## E9 private DHCP calibration

[SP3C-E9-38](e9-38.json) stopped during configuration of the two-PC
HTTP calibration on `3bee25e`. The last observed STP state was learning.
Only 1.474 ms remained in the 30 s window. Journal entry 157 recorded
acceptance, `released = false` and no observed result. The worker exited
with code 1 under a hold. HTTP shutdown was unconfirmed.

The separate absence check issued no Packet Tracer command. Three
readings under the lock and one after release found the original processes
and desktop absent, no pending FILE work, an old heartbeat and a free HTTP
port. Only the temporary exclusion was released. Normal exit, bridge
shutdown, graph restoration and service behavior remain unknown. The
attempt and launch markers remain. No operation was repeated, no mail
was sent and this private calibration grants no public verification.

[SP3C-E9-43](e9-43.json) used a fresh two-client site and the measured
access window on `9e5932a`. One census and 96 command exchanges consumed
97 calls. Every submitted command had a correlated, released reply.
The same three VLAN 10 ports progressed from listening in 11 samples
to learning in nine. At 28.343 seconds the last four calls produced
no complete, fresh command output. The 30-second group window expired
without a forwarding reading or an authorized extension. The two DHCP
checks were never admitted. These wall times do not locate the simulated
transition.

HTTP closure was observed. The original worker exited with code 1 and
retained the campaign lock. The published observation covers that stop
only. It grants no service, restoration or normal-exit credit.

## Earlier controls and limits

The [discovery log](../../../../engineering/change-briefs/server-pt-sp3c.md)
indexes the earlier device and window experiments.
[Discovery 23](discovery-23.json) lost the server copy while the client
remained empty. [Discovery 25](discovery-25.json) failed at the address
dialog and required a separately reviewed recovery. Later trials did
not change those results.

See the [configuration samples](../sp3a/README.md), the
[isolated host qualification](../sp3b6c/README.md) and the
[public A1 investigation](../../../../engineering/change-briefs/sp3c-public.md).
These observations cover one operation per lab. They confer no reusable
grant, public POP3 action or evidence for a different topology.

With the checkout's locked environment, run the following from the repository
root to check the published summaries and the two observation criteria.
The tests work offline and require no private ledger.

```sh
.venv/bin/python -m pytest -q tests/test_sp3c_native.py tests/test_sp3_private_receipt.py
```
