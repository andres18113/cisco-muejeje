# SP-3C.3 recovery and concurrent operators

Base `cdd007d80fe22d3936a0528316f9f299944f10e7` on
`feature/server-pt-sp3-mail`. Risk L for the evidence boundary. Characterize
the existing witnessed mail path with synthetic principals, setup checks
and handoffs. Exclude real credentials, PT, network traffic, a second
LIVE supervisor, registry changes, retry and any lock or ledger relaxation.

## Specs

1. One uncertain operation retains its session, claim, spent operation and
   witness through restart. Exercise cancellation on both sides of a
   synthetic handoff, missing replies, delayed completion, interrupted reads
   and a missing caller result after commit. Check status under current
   authorization with setup and execution unavailable.
2. Within one execution domain, test new owners and senders, repeated
   requests, distinct account pairs, interrupted writers, simultaneous
   processes and a stalled witness. Show which checks can occur while a
   reservation is held. Verify exclusion without relying on sleeps for order.
3. Use two separately provisioned synthetic domains established before the
   fault. Show whether a second authorized operation can make progress
   without reopening, advancing or replaying the first. Test the negative
   control of a single shared campaign mailbox.

## Tasks

- Exercise the existing recovery and exclusion contracts, record limits
  and specify the next safe integration boundary (1–3, `04f72a8b`).

## Log

The mission requires useful progress for independent users while an
uncertain send stays spent. The existing [execution domain
boundary](server-pt-sp3b6.md#operating-boundary) ties the ledger to every
cooperating process in one protected session. The campaign lock protects
the shared mailbox. A different account, working directory or ledger ID
cannot establish an independent execution domain.

The tests use the existing application port, guarded report schema,
private synthetic grants, SQLite witness and file campaign coordinator.
Setup and execution are injected. Each independent domain starts before
the interruption with its own principal, account pair, operation,
deployment, setup, storage, witness and mailbox claim. A foreign request
and its status both fail in the other domain. That domain can complete a
fresh request even while the first witness is stalled. A second claim on
the original mailbox fails.

One process per competing request reloads its grant before a barrier.
Two principals each submit the same request twice. Exactly one worker
exits during the synthetic handoff. Every later read observes either the
owner's pending result or a refusal. No later call reaches execution.
Cancellation before and after the handoff both consume the attempt. A
committed result with a lost caller reply remains readable. Losing the
witness acknowledgment before local commit prevents reopening. The tests
also distinguish a missing dispatch reply with a confirmed server copy
from an interrupted or cancelled read after a confirmed dispatch.

A new pair in the same domain can proceed after confirmed settlement.
An unresolved row blocks every new reservation there. The original
application could still enter its setup callback before this refusal.
The separate guard change covers this admission defect.

For product integration, keep each existing approval on its original
execution domain. Allow unrelated work through an independently owned
supervisor only after verifying separate session, document, transport,
campaign mailbox, witness and credentials. Do not move pending grants to
new ledgers. Same-session progress under a continuing hold remains
unverified and would need independent proof that outstanding commands
cannot reach later work. The tests do not establish multi-user MCP
admission, native isolation or concurrent LIVE support.

All 11 cases passed in four isolated runs against the original submission
and protected store files at the base commit. The same 11 passed twice
with the proposed guard and receipt changes, once within 252 distinct
offline checks across submission, storage, authorization, execution,
receipt, recovery and layer boundaries. Ruff and format checks passed.
