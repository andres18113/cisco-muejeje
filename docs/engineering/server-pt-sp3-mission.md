# SP-3 LIVE plan · 28 December 2026

**Verify one routed message on the intended PC.** Use A2-36
after closing E9-43. The last check found the original lab held. Work is
paused for LIVE effects, including retirement, until the owner resumes
operations. This plan supplies neither a review nor a grant.
On resumption, read the latest local `data/services/sp3-tools/HANDOFF.md`
entry and [check the operator source](server-pt-sp3-operational-handoff.md#resume-from-the-right-source).
If custody or source has changed, reconcile it before acting.

The goal is one Server-PT and N clients, individually authorized messages
and exact recipient observations through Muejeje. Use the official MCP
client, default catalogs and the real `pt_apply_enterprise_services`,
`pt_request_mail` and read-only `pt_mail_status` paths. Native retrieval
remains a separately authorized private operation.

## What is already known

- [A1-29 and its restart](../reference/server-pt/evidence/sp3c/README.md)
  prove one specific receipt and a later read-only lookup.
  [A2-32](../reference/server-pt/evidence/sp3c/a2-32.json) proves routed
  delivery to the server. Its old retrieval reservation stays held.
- [Run 27](change-briefs/sp3c-public.md#log) correctly returned `PARTIAL`.
  Two account and two client credential footprints were unobservable.
  Reopen only on new evidence or a change to setup eligibility.
- Reproduce the evidence checks from a Linux integration checkout containing
  `f854e5a0`. This uses synthetic PT and historical records. The pinned
  operator checkout predates the routed SDK test.

```bash
.venv/bin/python -B -m pytest -q tests/test_sp3c_native.py \
  tests/test_sp3c_routed_sdk_receipt.py tests/test_sp3c_a1_reply.py \
  tests/test_sp3c_operator_status.py
```

The routed test exercises A2 and A3 through the SDK, revocation and a
new status host. A matching copy verifies in the fixture. A substituted
sender makes the result inconclusive.
Neither case measures a live PC.

## 1. Reconcile E9-43 before starting another campaign

Keep the Windows operator, WSL supervisor and published branch at the
[pinned commit and tree](server-pt-sp3-operational-handoff.md#resume-from-the-right-source).
Never run from the integration checkout. Use the original isolated desktop,
a single supervisor and no manual interaction. Keep the original launch,
reservation, [census and 96 exchanges](../reference/server-pt/evidence/sp3c/e9-43.json)
and 352 evidence files intact.

### Read-only check from the pinned Windows root

```powershell
$ErrorActionPreference = 'Stop'
$kit = 'data/services/sp3-tools'
$lock = Join-Path $env:LOCALAPPDATA 'packet-tracer-mcp/bridge/campaign/campaign.lock'
[pscustomobject]@{
    LockPresent = Test-Path -LiteralPath $lock
    RetirementStarted = Test-Path -LiteralPath 'data/sp3c-e9-43-retire'
    ReviewPresent = Test-Path -LiteralPath "$kit/retire43/review.md"
    ChecksPresent = Test-Path -LiteralPath "$kit/retire43/checks.log"
}
& .\.venv\Scripts\python.exe -B "$kit/a2trial36/receipt.py" --inventory
if ($LASTEXITCODE) { throw 'Cannot establish the native inventory' }
```

At 20:44 UTC this returned a present lock, no retirement directory,
no recovery review or check log, and the A2 inventory below. A separate
comparison matched all three original markers, 352 records and seven
logs. File presence alone never proves ownership, authority or release.

### Recovery decision

- Read the lock, original identities, pulse, worker absence, evidence
  and port state. If the cohort is gone, review an absence-only release.
  If ownership is unclear, preserve custody. Never delete the lock.
- If still owned, obtain independent review of `SP3C-E9-43-RETIRE` for
  these exact 15 files. Both offline runs passed 775 checks. Require
  genuine `review.md` and `checks.log` bound by `retire43/order.py`.
  No caches or other extras. The observed inventory SHA-256 was
  `7f23c1b96abec62a2d2d69054ff38cc734c4031d52884f16c85e6bff53e6f343`.
- Only after the owner resumes LIVE work, the independent reviewer
  approves this recovery and ownership is confirmed, run once from the
  Windows root with the local interpreter, native Git on PATH and no
  `PYTHONPATH` or bridge token override. The command is
  `.\.venv\Scripts\python.exe -B data\services\sp3-tools\retire43\enter.py --retire`.
  A created retirement directory consumes the attempt.
- Require `retired-graph` with 12 calls, four removals and two absences,
  restored and drained HTTP with the bridge closed, normal native exit,
  zero remaining helpers, `closing.json`, parent exit zero and the lock
  absent. A release failure or uncertain exit requires reconciliation.
  Closure gives no DHCP or mail credit.

## 2. Verify the routed receipt

Prefer A2-36 because it checks the nine visible device rows before SMTP.
If inspection fails with proven restoration and current authority, the
supervisor can attempt normal cleanup before any send. A1-40 holds through
both operations. Capture the first failed phase, cause and visible row
count if available. Never infer receipt from an empty server alone.

| Order | Private candidate and operation | Windows inventory SHA-256 at the pinned source |
| --- | --- | --- |
| 1 | `a2trial36` · `SP3C-A2-36` · user04 to user01 | `1b4a799905616f58145a42f7cfece8bb4e098aa21b77a0c1d5117042bf0e3e5b` |
| 2 | `a1trial40` · `SP3C-A1-40` · PC01 to PC02 and back | `a37f4c1b7ec3c7ddc7d0ab545089e26440beed3c06b4ada9d9be923f4f4ca7ee` |
| 3 | `a3trial37` · `SP3C-A3-37` · user07 to user01 | `c74ff503415c3215f2e854cd3e9b10fe186fa7ff584024d0fba3cdee39f0feb6` |

These are unissued private candidates under `data/services/sp3-tools/`.
A public clone alone cannot run them. Verify the actual native inventory.
Tracked inputs have different line endings on Windows. Keep the per-host
digests distinct. A changed source requires a new binding and review.

After verified release and an idle host, use one candidate at a time.
Plan the recovery scope and reviewer availability before issue. If review
is unavailable, retain the evidence and resume at that boundary when it
returns. In the table, `K` means the directory relative to the operator root,
`S` the verified full SHA and `scope` the exact string above. Prefix each
command with `.\.venv\Scripts\python.exe -B` on Windows or
`.venv/bin/python -B` on WSL. Check each result before proceeding.

| Host | Command or check | Required result |
| --- | --- | --- |
| Both | Check clean matching sources, the target kit's SPEC, focused tests and gate. | Current Linux and Windows results. No prior issue or spent attempt. |
| Windows | `K/receipt.py --inventory`, `K/awake.py --probe`, then `K/desktop.py control` | Exact inventory, isolated desktop control and successful probes. |
| WSL | `K/issuer.py pipe S` | Exit zero, phase `bound`, zero refusals. |
| Windows | Bind the [actual review and logs](server-pt-sp3-operational-handoff.md#before-the-next-live) using `K/receipt.py --issue scope S` once. Then `K/desktop.py preflight`. | Actual scope, SHA, tree and inventory. Current credentials, empty campaign, free ports and correct desktop. |
| WSL | With authorized private witness access, `K/issuer.py provision S` only for an absent local ledger and empty witness. | Phase `created`. This writes a remote witness. Reconcile a partial state. Never provision twice. |
| WSL | `K/issuer.py check S` against the existing single root. | Phase `bound`, no pending work or refusals. |
| WSL | Only with actual LIVE authority, `K/issuer.py live S` once. Never call `desktop.py execute` directly for mail. | Host exit zero and zero refusals. Require `final` and five witness entries for A2/A3, `complete` and nine for A1. |

### Acceptance for routed A2 and A3

1. **Before SMTP**, require fresh forwarding, addressing and topology.
   Check `routes` and `network-gateways-*` separately. Require VLAN
   forwarding, bidirectional paths and IP reachability in `network-proof`.
   Its 60 s limit runs from the end of routing measurement to the challenged
   readback before sending. Require `inventory-result` completed and released.
   All 9 rows for A2 or 16 for A3 must be visible. Require more than
   300 s before inspection, 240 s before SMTP and 150 s before PC access.
2. **At dispatch**, use a fresh operation and individual grant. Check the
   request, `smtp-delivery` and identical initial lookup. Reserve client
   access, Save and Receive independently. Never repeat an uncertain effect.
3. **At the PC**, require four empty then two exact client snapshots.
   Compare sender, recipient, subject, body and count on the intended PC.
   Verify server presence before Receive and absence afterwards. Require
   `observer-result` completed and released, `pc-proof` and the same
   observation digest in a fresh `status-after` with client receipt
   `VERIFIED`. Authentication stays `UNKNOWN`.
4. **On exit**, require two clean workspace checks, HTTP drain and closure,
   normal exit, desktop and helper absence and supervised lock release.
   Keep each observation and any unresolved reservation independent.

### Separate A1 proof

Qualify both directions separately. Before the inverse,
require revocation and independent readback of the first report and
witness. Require 20 distinct challenges, both exact PC proofs,
`forward-status`, `reply-status`, unchanged `prior-status` and `paired`.
Check rejection before SMTP and a lost reply offline before issue.
If the second direction stops, preserve the first result and reconcile
the held attempt. Never resend the first message. Apply the same exit checks.

## 3. Remaining work

Follow the [qualification matrix and delivery criteria](server-pt-sp3-operational-handoff.md#qualification-matrix-and-delivery-criteria)
and [architecture work](change-briefs/sp3-architecture.md). NAME-39 covers
configuration only. E9-46 is optional DHCP timing research. E29-44 covers
DHCP and relay, W2-45 routed DNS and HTTP, and CP-42 seven scale
checkpoints and final reconciliation. Each needs its own current review
and evidence. Open cases include mail by name or DHCP, multiplicity,
failure recovery, negative cases,
20/200-client planning, larger native trials or public retrieval authority.

Use [native Codex agents](server-pt-sp3-operational-handoff.md#delegation-and-session-authority).
Require independent adversarial review through Agents Muejeje with
Claude Opus 5.6 High or Xhigh before LIVE, before a separate recovery
and on the corrected final candidate. Keep the scope and result
of each review. Report in Spanish. Reserve `READY_FOR_REVIEW` for the full
matrix, public demonstration, clean delivery checks and independent review.
The owner retains acceptance, merge, tags, releases and SP-5.
