# SP-3C.3 private A1 reply observation

Risk L. Base a9aee50eb0a74e9c9cb22376757bd6c51d0c281d. A single private,
separately authorized A1 reply between the two already configured PCs.
No change to MCP, the setup or grant contracts, SQL schema, existing stored
reports, sender claims, SMTP, routed profiles, desktop or default catalog.

## Specs

1. Preserve the original 01 to 02 entry, permissions and old status bytes.
   An operation on 02 to 01 requires its own exact approval plus an
   explicit, distinct first grant for 01 to 02 with an exact witnessed
   receipt. Exercise changed scopes, grants, accounts, physical identities,
   sessions, IDs, permissions, incomplete history and another ledger.
2. Require the existing baseline, delivery, one-shot and closure checks on
   each operation. An old challenge at any phase or old final evidence digest
   must not qualify a new receipt. A rejection after claim leaves the hold.
   Test reuse against the actual ledger, including restart and missed replies.
3. Keep old reads independent from the new trial. Verify both projections,
   independent result lookup, and fail-closed missing authority
   or expired prior validation. Preserve exactly one dispatch per sender.

## Tasks

1. RED scaffold and guarded history faults on the base. Specs 1–3.
2. Add the opt-in inverse pair check and history freshness gate. Specs 1–2.
3. Verify both statuses, recovery and focused suites offline before review.
   Specs 1–3. No native execution or product support claim in this increment.

## Log

The original A1 boundary permits only one direction. The two public server
deliveries were separately rehearsed under one setup on the unmodified
base. A prior delivery and an independent operation ID alone cannot establish
a new client reading. The original ten-challenge check applies to one result.

### Pairing refinement

Keep the single historical entry and its exact stored representation.
Opt in before either operation through the trusted private reader port.
Use an approval-bound random claim before the first read. Derive a new
opaque seed from the ledger identity, claim and slot. Both the recorder
and reader independently derive the IPC challenge from that seed, the
actual full grant binding, phase, slot and source. The private reader
constructs the approved action and verifies the actual echoed response.
Each handoff consumes only its own collected samples. Refuse a pasted
state, swapped endpoint, swapped phase, reused challenge, delayed reply
or inconclusive observation. Hold the reservation on uncertainty.

Mark the paired requirement on the reservation itself in the new
format. Recompute all ten challenges on every recovery. Gate the inverse
on exactly one matching prior operation with a paired complete verified
receipt and clear custody. This is an eligibility check for an external
issuer. It creates neither a permission nor a new public right. Legacy
receipts remain readable and cannot authorize the paired experiment.

Use the real configured client reader with one explicit A1 inverse profile.
Add a private optional challenge to the existing server reader. Keep previous
generation and default scripts intact. Use actual JavaScript under Node
with the in-memory IPC double as well as generated storage and authority
faults. This does not qualify physical PC observation or authorize a UI action.

### Reservation binding

The paired requirement must already be witnessed before Save. An optional
marker only on final evidence allowed a private writer to drop the requirement.
Use an explicit a1-pair-v1/ prefix on the new opaque claim, require that exact
claim in the evidence, and derive every challenge from its digest. Leave the
legacy claim and evidence encoding unchanged. Test downgrade at completion
and recovery and malformed inputs that compare equal to an active permission.

Check the profile again in the atomic reservation transaction. A foreign
settled operation can appear after the early issuer check without creating a
pending hold. No paired Save may begin on such a ledger. Also reject a legacy
claim after the first paired proof before it can take the reply reservation.

### Verification on the isolated branch

Offline only. Both JavaScript readers ran under the same Node IPC double.
The paired suites passed 95 cases including cancellation and lost replies.
Another 315 focused regression cases preserved the authorized and legacy
paths. Separate synthetic SDK coverage verified both read-only statuses,
the unchanged first inbox and exactly two distinct sender invocations.
No production rights, PC transfer, authentication, desktop or release was
exercised. Keep an interrupted or ambiguous run under its original owner.
Restore code only in a quiescent checkout. Preserve every original sealed
row and witness. Older readers must never resume the new paired format.

On the integration branch all 95 pair checks failed before this change.
With both patches installed, 2,302 Linux checks passed. The three Windows
UI Automation checks still require the separate Windows checkout.
