# SP-3 public mail delivery · 29 December 2026

The [public results](../reference/server-pt/evidence/public-mail/README.md)
show **76 verified messages in five jobs on `5737cd6d`**, with zero
missing or duplicate copies. A single [MCP workflow](../reference/server-pt/public-mail.md)
owned setup, retrieval and cleanup. The static pair, DHCP on three PCs,
all 30 directed pairs on two VLANs, 18 representative messages at three
sites and 20 in a LAN ring all reached `VERIFIED`. One additional startup
stopped before any mail action and required separate retirement. The first
qualification and its two Qt stops remain separate. All labs were released.

The [public contract](change-briefs/sp3-public-flow.md) covers those jobs
and distribution checks for the installed planning command. The wheel
itself grants no lab authority. Approval and LIVE execution remain bound
to the reviewed checkouts.

On 29 December the owner authorized the SP-3 merge and SP-5 integration.
[PR 3](https://github.com/andres18113/cisco-muejeje/pull/3) merged at
`9226942b` with the reviewed tree. [Main CI](https://github.com/andres18113/cisco-muejeje/actions/runs/52531674698)
passed. The [SP-5 distribution work](change-briefs/server-pt-sp5-distribution.md)
checks the installed servers separately. Final acceptance, the SP-5 merge
and publication of a release remain owner decisions.

Use `tests/test_public_mail_results.py` to verify the published summaries
and `tests/test_mail_exchange.py` to check offline scaling through 1,000 PCs.
The original single-message results follow.

## Earlier supervised retrieval · 28 December 2026

**All six messages reached their intended PCs.** Packet Tracer on
Windows verified server delivery and the final client receipt for each
operation on `0c96134b`. The [evidence index](../reference/server-pt/evidence/sp3c/README.md)
links the four independent labs and explains how to read the records.

| Lab | Demonstration | Delivery and PC receipt |
| --- | --- | --- |
| [A1-40](../reference/server-pt/evidence/sp3c/a1-40.json) | PC01 to PC02 and back | **VERIFIED** twice |
| [A2-36](../reference/server-pt/evidence/sp3c/a2-36.json) | HQ lab PC04 to PC01 across VLANs | **VERIFIED** |
| [A3-50](../reference/server-pt/evidence/sp3c/a3-50.json) | HQ PC01 to BR1 PC01 | **VERIFIED** |
| [A1-48](../reference/server-pt/evidence/sp3c/a1-48.json) | PC02 received and replied using DHCP | **VERIFIED** twice |

A3 had stopped while BR1 was still learning. A passive wait did not
help. Putting that time into the existing bounded forwarding observation
allowed BR1 to demonstrate forwarding at 32.717 s and BR2 at 32.677 s.
The [timing record](change-briefs/sp3c-routed-qualification.md#a3-access-timing)
preserves both earlier stops. DHCP used a new lab. PC02 first lost its
static address. Its lease then matched the server in five checks.

## What is already known

In the earlier workflow, the operator used the SDK to request one message per
operation and to look up its stored state. The initial response proved
server delivery. A separate private observer retrieved the message and
checked the mailbox on the intended PC twice, including after closing the
dialog. A later status-only session reported the receipt for that same
operation. A1 additionally required reading the first response again
after the second operation.

`pt_apply_enterprise_services` still reports `PARTIAL` for setup. The
state-only readback separately establishes the configured accounts.
Authentication, tokens and encryption are outside the owner's delivery
question. The raw authentication field stays `UNKNOWN`. A status query
does not trigger retrieval. See the [mail operator guide](../reference/server-pt/mail-operator.md)
for the public and private boundaries.

From a clean checkout use its own environment for the evidence checks.

```bash
.venv/bin/python -B -m pytest -q tests/test_sp3c_delivery.py \
  tests/test_sp3c_native.py tests/test_sp3c_routed_sdk_receipt.py \
  tests/test_sp3c_a1_reply.py tests/test_sp3c_operator_status.py
```

This checks the archived summaries, cross-operation identities and
synthetic SDK behavior. Only the original LIVE records and independent
witnesses establish what occurred. The private operator retains these,
including the superseded attempts. No credential or raw message belongs
in the archive.

## If a new experiment is needed

- Read the latest private `data/services/sp3-tools/HANDOFF.md` on the
  operator machine. Check the actual campaign lock and host state. All
  identities in the observation index are spent. Preserve A2-32's
  original reservation. E9-43's separate reconciliation released its
  physical lab only.
- Use the [operational reference](server-pt-sp3-operational-handoff.md#before-the-next-live).
  Verify the source, full inventory and new authority for a distinct
  experiment. Keep a single supervisor on the isolated Windows desktop.
  Use native Codex agents and an independent adversarial review through
  Agents Muejeje with Claude Opus 5.6 High or Xhigh before LIVE, before
  separate recovery and on a corrected final candidate.
- Require actual forwarding and IP reachability, a unique recipient row,
  empty initial mailbox and the exact intended message. An elapsed wait
  never proves convergence. Never repeat an uncertain Send, Save or
  Receive. Confirm both restoration readings, bridge drain, normal exit,
  helper and desktop absence and supervised release.
- The [broader matrix](server-pt-sp3-operational-handoff.md#qualification-matrix-and-delivery-criteria)
  remains separate from this demonstration. Preserve [architecture work](change-briefs/sp3-architecture.md)
  alongside distribution integration. Historical grants stay spent.
