# Public mail results · 29 December 2026

## Confirmation on one revision

**Packet Tracer delivered 76 of 76 messages to the intended PCs** in five
completed jobs on [`5737cd6d`](https://github.com/andres18113/cisco-muejeje/commit/5737cd6d72b81afdd088aa04fd548a629ed0b986).
All five used the same tree and native inventory after the regression
fixes. No missing, duplicate or unexpected copy appeared in 398 joint
server and client mailbox readings. All 40 clients reached their server.

| Public status | Received | Coverage | Joint reads | Bridge calls | Bridge seconds |
| --- | ---: | --- | ---: | ---: | ---: |
| [A1 · pair](confirmation/pair.json) | 2/2 | PC01 to PC02 and back | 16 | 180 | 116.63 |
| [DHCP · 3 PCs](confirmation/dhcp3.json) | 6/6 | All pairs, 21 lease checks | 32 | 376 | 223.94 |
| [A2 · 6 PCs](confirmation/vlan6.json) | 30/30 | All pairs, 18 across VLANs 10 and 50 | 116 | 553 | 323.16 |
| [A3 · 9 PCs](confirmation/sites9.json) | 18/18 | Both directions between all three sites, plus 12 local messages | 92 | 857 | 522.59 |
| [LAN · 20 PCs](confirmation/lan20.json) | 20/20 | Directed ring, one send and one receipt per PC | 142 | 891 | 812.06 |

The [public workflow](../../public-mail.md) owned setup, transport,
Qt and cleanup on Packet Tracer 9.0.1.0858. PC01 sent `Connectivity Test.`
to PC02. The C# driver pressed Receive and the product compared the exact
sender, recipient, subject, body and count in the destination mailbox
after closing the dialog. A distinct message returned to PC01. The
six-PC run delivered five messages per mailbox in one retrieval each.

The DHCP run configured the SP-2 server and `serverPool`, enabled all
three clients, waited for matching bindings, then provisioned mail.
Addresses stayed at 10.71.0.3 through 10.71.0.5 on a /29 with gateway
10.71.0.1 and DNS 10.71.0.2. The product checked active leases and MAC
agreement through the final observation. This verifies the options supplied
to the clients. It does not establish renewal, routing via that gateway
or DNS resolution.

The nine-PC job spanned 687.37 s from first to last record. Twice its
cost scaled to 20 PCs projected 3,055 s elapsed and 3,809 bridge calls.
The 20-PC ring took 980.99 s overall, including 12 confirmed list scroll
steps. The last recipient was PC01. Bridge times exclude startup and
retirement. Only the local switch and 20 of 380 possible directions were
exercised in that job. The 9-PC ring covered 18 of 72 directions.

Each successful job recorded two restoration checks, HTTP drain, normal
exit, helper and desktop removal and claim release. For all six attempts
a new read-only SDK session reproduced the initial canonical status
export. An independent comparison matched all 1,464 Windows event hashes
against the WSL SQLite witness and reconstructed the exports byte for
byte. These include the nine events of the stopped attempt below.
The [manifest](confirmation/SHA256SUMS) covers all six SDK exports and
one separate operator record. The native histories remain private.

### Stopped startup and separate retirement

The [first 20-PC startup](confirmation/lan20-stopped.json) in this series
stopped during process identification. The operator observed a 3,706.6 s
gap before identification failed. The cause was undetermined. No bridge,
network setup or mail operation had begun. The job remains `STOPPED`
with no cleanup claim in its public result.

A separately reviewed, single-use recovery retired only the original
owned lab. The [operator observations](confirmation/retirement/9fa0f3a20bcb89f787fc7e0664c0ab99.json)
link to the unchanged stopped export by digest. They record two matching
empty Realtime readings, four read-only calls drained, normal exit,
no helpers, desktop removal and release with reservations preserved.
This sanitized excerpt is separate from the SDK status. A fresh status
read after release matched the original. No operation was replayed.

The completed 20-PC job used a fresh approval, identity and empty lab.
A dedicated PowerShell process kept a temporary system power request
while running the ordinary SDK client once, then cleared it. Muejeje
remained the only lab supervisor. Each launch and the recovery received
independent reviews by native Codex and by Claude Opus 5.6 High through
Agents Muejeje. Static review and observed outcomes are separate.

## First qualification on successive revisions

The earlier series is preserved below. Its counts are excluded from
the confirmation totals.

**Packet Tracer delivered 76 of 76 messages to the intended PCs in five
completed public jobs.** Each report is the SDK client's canonical
JSON export of the MCP status result. A fresh read-only SDK session
produced an identical export after each job, including the two stopped
attempts. An independent check recomputed all 1,921 event hashes from
the Windows records, matched every generation against the separate
SQLite witness on WSL and reconstructed the seven exports byte for byte.
All seven job identities are spent.

| Status report | PCs | Messages | Per PC | Network | Joint mailbox reads | Bridge seconds |
| --- | ---: | ---: | ---: | --- | ---: | ---: |
| [Pair](pair.json) | 2 | 2/2 | 1 | Static LAN, both directions | 16 | 105.94 |
| [DHCP](dhcp3.json) | 3 | 6/6 | 2 | Full exchange, 21 lease observations | 32 | 211.51 |
| [Two VLANs](vlan6.json) | 6 | 30/30 | 5 | Full exchange, 18 across VLANs | 116 | 302.54 |
| [Three sites](sites9.json) | 9 | 18/18 | 2 | Bidirectional ring, 6 inter-site | 92 | 499.79 |
| [20 PCs](lan20.json) | 20 | 20/20 | 1 | One-way ring on a single LAN | 142 | 809.40 |

Each completed job verified every directed message at the server and on
the destination PC. No unexpected copy or missing message appeared in
the observed mailboxes. The 398 joint reads cover the initial and final
state, every send and the Save, baseline, fetched and closed states of
each recipient batch. All 40 PCs across these jobs reached their server.

### What was measured in the first series

- **Pair.** PC01 sent `Connectivity Test.` to PC02. The product opened
  PC02, used C# to press Save and Receive in Qt and checked the exact
  message after closing the dialog. PC02 then sent a distinct reply to
  PC01. The [operator guide](../../public-mail.md) explains how to
  reproduce the expected contents from the public identifiers.
- **DHCP.** The product configured the existing SP-2 server and pool,
  activated DHCP on three clients and verified the leases before setting
  up email. Addresses remained 10.123.0.3 through 10.123.0.5 on a /29.
  Gateway 10.123.0.1, DNS 10.123.0.2, active lease times and matching
  client/server bindings were observed throughout. The report contains
  the initial and final lease rows. Gateway routing and DNS resolution
  are outside this client option check.
- **VLANs.** PC01–03 used VLAN 10. PC04–06 and the server used VLAN 50.
  Every PC sent to the other five, with nine messages in each direction
  between VLANs and twelve within VLANs. Each PC fetched all five at once.
- **Sites.** HQ, BR1 and BR2 each had three PCs. Every site exchanged
  one message in each direction with each other site, plus four local
  messages. All four access groups and three routed groups passed.
- **20 PCs.** The three-site job took 499.79 s and 872 bridge calls.
  Scaling by PC count and doubling for planning gave about 2,222 s
  and 3,876 calls within the 4,200 s and 12,000-call limits. The measured
  ring took 809.40 s and 891 calls. It included PC20 to PC01 after six
  confirmed upward steps in the device list. Only local forwarding on
  the shared access switch was exercised. The unused distribution paths
  have no forwarding claim.

All runs used Packet Tracer 9.0.1.0858 on Windows, a product-owned private
desktop and authenticated HTTP. The official MCP SDK used stdio. The
product supervised the entire job. Each report includes the exact commit,
tree, native inventory, job, approval digest and independent witness digest.
The pair ran on `35c6ae6c`, DHCP on `4ebab2d0` and the three larger jobs
on `22802c14`. Bridge time excludes launch and retirement. Each job
confirmed two restoration readings, HTTP drain, normal process exit,
helper and desktop removal and release of the campaign claim.

The mail setup use case retains its `PARTIAL` classification for secret
readback. The delivery result requires configured accounts, exact sender,
destination, subject and body in the mailbox and matching counts. It
makes no claim about authentication, encryption or the text of the
message preview. The native event records and rollback witnesses stay
with the operator.

### Earlier Qt stops

The [first DHCP attempt](dhcp3-stopped.json) stopped after four PC receipts.
PC03 did not open after the single click. A later job measured a clipped
row, maximized the owned list and revalidated it before clicking. The
[first VLAN attempt](vlan6-stopped.json) stopped before clicking PC05
because the row was still clipped. The new VLAN job confirmed a directed
scroll before the click. Each correction used a new reviewed identity
and an empty lab. No previous send was retried. The partial counts are
from the operator event records and excluded from the totals above.

## Check these records offline

From the checkout root with its locked test environment, run

```bash
.venv/bin/python -B -m pytest -q tests/test_public_mail_results.py tests/test_mail_exchange.py
(cd docs/reference/server-pt/evidence/public-mail && sha256sum -c SHA256SUMS)
(cd docs/reference/server-pt/evidence/public-mail/confirmation && sha256sum -c SHA256SUMS)
```

The [initial](SHA256SUMS) and [confirmation](confirmation/SHA256SUMS)
checksums preserve each public export. The tests check
the expected traffic independently of the planner and recompute every
body digest. They do not generate new LIVE evidence.

The SDK planner also returned the exhaustive counts for 4, 9, 20, 54,
100, 200 and 1,000 PCs. Offline tests compared each envelope with a
separate expected mailbox in pages of at most 100, including all 380
for 20 PCs, 39,800 for 200 and 999,000 for 1,000. The last two cases
took 0.24 s and 5.98 s in one Linux run, with 82,132 KiB peak RSS for
the combined pytest process. These figures measure offline planning and
comparison. They cannot predict Packet Tracer throughput.
