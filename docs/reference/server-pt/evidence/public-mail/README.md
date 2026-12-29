# Public mail results · 29 December 2026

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

## What was measured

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

## Earlier stops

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
```

The [checksums](SHA256SUMS) preserve each public export. The tests check
the expected traffic independently of the planner and recompute every
body digest. They do not generate new LIVE evidence.

The SDK planner also returned the exhaustive counts for 4, 9, 20, 54,
100, 200 and 1,000 PCs. Offline tests compared each envelope with a
separate expected mailbox in pages of at most 100, including all 380
for 20 PCs, 39,800 for 200 and 999,000 for 1,000. The last two cases
took 0.24 s and 5.98 s in one Linux run, with 82,132 KiB peak RSS for
the combined pytest process. These figures measure offline planning and
comparison. They cannot predict Packet Tracer throughput.
