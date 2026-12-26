# SP-3B.6C public SMTP and stored status

**VERIFIED** for one Windows Packet Tracer 9.0.1.0858 deployment on
26 December 2026. [Sanitized receipt and file hashes](sp3b6c-a1-01.json)
and [operator contract](../../../../engineering/change-briefs/server-pt-sp3b6c.md).

The operator provisioned two PCs and one Server-PT on the same VLAN
through `pt_apply_enterprise_services`. The authenticated HTTP bridge
handled setup and mail. The official MCP client used a separate local
HTTPS endpoint. A one-use commissioning decision enabled the normal
handlers at `c62d8cef835a42dbc2f8ecf44cc76e33ca6157ff` while the
default mail catalog was empty. The run ID was
`2026-12-26T20-21-20Z-8bdbff3f`.

| Observation | Result | Evidence |
| --- | --- | --- |
| Wrong recipient | BLOCKED | The request named the sender as recipient. The host refused it before the approved call. |
| Dispatch | VERIFIED | One authorized `pt_request_mail` from PC 01 to PC 02 returned a correlated native result. |
| Server copy | VERIFIED | Both accounts started empty. At 9.21 and 14.91 seconds on the dispatch clock the sender had zero messages and the recipient had one exact match. |
| Server delivery | VERIFIED | The same operation linked the dispatch to both observations by sender, recipient, unique subject and body. |
| Stored status | VERIFIED | After revocation a fresh host exposed only `pt_mail_status`. It returned identical bytes and left the witness unchanged. The operator revoked the read credential. |
| Authentication | UNKNOWN | The server provided no separate authentication verdict. |
| POP3 client receipt | UNOBSERVABLE | No client inbox read or fetch was performed. |
| Cleanup | VERIFIED | Two realtime comparisons matched the empty workspace. Packet Tracer retired, the writer released its claim and the exit census was empty. |

The samples exclude duplicates only at those observations. The original
reservation remains in the settled ledger. A separate operator check
after retirement reopened that ledger against three distinct linked
heads for initialization, reservation and settlement. The private
GitHub account and OS administrator remain trusted. A coordinated
administrator rewrite of both stores is outside this guarantee.

## What the catalog permits

**SUPPORTED** on the isolated operator host for the measured build and
paired A1 workflow. Dispatch and server observation each require an
HTTP qualification, a current setup, an active session and an approved
grant. A stored lookup has its own qualification and requires no bridge.
The general MCP host gains no mail execution privileges. The
`dispatch_only` path remains **BLOCKED** pending a separate measurement.
No multi-site, arbitrary mailbox access or end-to-end email claim follows.

## Timing

The episode took 3.37 minutes against a 30-minute limit. Launch and
coordination took 0.43 minutes, fixture and polling 0.03, baseline 0.04,
deployment 0.28, public setup 0.36, readback 0.07, qualification 1.27,
restoration 0.19 and retirement 0.69. Within qualification the dispatch
and observation call took 33.43 seconds and the lookup took 3.50 seconds.
