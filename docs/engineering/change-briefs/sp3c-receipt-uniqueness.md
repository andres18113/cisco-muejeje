# SP-3C.3 · Preserve receipt identity across the ledger

Base `a9aee50`. Risk L. The PC verdict controls both witnessed custody and the public projection.
A second reservation can currently reuse one earlier challenge or the transcript
digest. The private A1 verifier also accepts arbitrary account digests for the
expected physical pair.

## Specs

1. Check each account digest against the authoritative private domain and the
   exact user at its endpoint. Require this even when both grant and approval
   drift together. Keep the routed profiles and their order restrictions.
2. In the same witnessed transaction validate canonical private observations.
   Reject any challenge or transcript reused by a different claim. A failed
   completion retains the pending claim. Reject ambiguous historical evidence
   on a fresh open followed by lookup or admission, without rewriting it.
3. Keep the schema, witness algorithm, old valid receipts, public response,
   sender reservations and original permissions intact. No UI or SMTP action.

## Tasks

- Check both private A1 accounts before authorizing a baseline (1, `1c963a26`).
- Reject cross-operation collisions on completion and recovery (2–3, `1c963a26`).

## Log

The mission requires per-operation receipts and independent recovery.
The old store allowed replay across claims. On the base, four swapped
endpoint and approval cases, eleven write collisions and eleven replayed
histories failed their new assertions. The corrected candidate rejected
them while preserving the control with disjoint challenges.

Generate every one-slot overlap and the evidence-only collision, including
histories previously sealed with the old rules. Check malformed A1 profiles,
successful disjoint observations, old bytes, custody, restart and routed suites.
Use offline fixtures. Preserve uncertain files and witnesses under custody.
Roll back the code change only in a quiescent checkout. A previous permissive
reader cannot establish the validity of disputed history. LIVE qualification,
review and acceptance remain separate.
