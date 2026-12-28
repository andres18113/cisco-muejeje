# Preserve HTTP result disposition during idle cleanup

Risk L on feature/server-pt-sp3-mail at ce6eb52. The private E9 supervisor
checks the outcome of each retained HTTP operation between phases. During
review of 304ce1b, Claude Opus 5.6 High via Agents Muejeje identified a
timing fault in the maintained bridge. Job 0f2446b0-ba46-4bf4-a5a4-e86314c95960
blocked issuance. No operator permission or launch followed.

## Specs

1. A result consumed exactly once must remain classified as consumed while
   its metadata is still visible to a supervisor. The idle sweep may not
   turn a successful response into a timeout. Preserve the original age.
2. Expired unanswered operations and unclaimed replies must lose every
   command, callback and result payload. A real timeout stays a timeout.
   An expired slot disappears on the next ordinary purge. Never renew
   the ticket, serve bytes twice, raise capacity or extend a timeout.
3. Retain the HTTP protocol, token checks and the existing strict
   supervisor predicate. Any unsettled result still precludes retirement.

## Tasks

- Age all four dispositions on a real loopback bridge. Exercise the
  server's idle sweep and the next request, including a second sweep (1–3).
- Correct the common bridge boundary. Verify both diagnostic supervisors
  on a published candidate before any new disposition (1–3).

## Log

The proposed scenario consumes a response early, then enters a slow
checkpoint spanning the 120 second payload limit. The server may sweep
without a request while that checkpoint runs. Increasing the lifetime of
private replies would leave other HTTP clients exposed to the same defect.

The generated loopback cases reproduced the transition on ce6eb52. One
failed for consumed, three passed for pending, ready and timed out.
The fix preserves only the disposition of a consumed response while
discarding payloads as before. All 145 HTTP, FILE lifecycle and SP-3B.5
cases passed on Linux. The supervisor still requires consumed results.
The operational consequence was predicted. No LIVE failure is inferred
from the offline reproduction.

### Account for evicted and discarded results

The A2 and A3 operator review identified the converse failure. A slot
can disappear before a later inspection. A clean queue and an empty
result table are consistent with an abandoned command. On 5ed3eac this
risk also applies to CP-SCALE, which can exceed the 256 retained entries.

- Count successful registrations and first consumptions separately for
  the lifetime of the bridge instance. Keep both counts through eviction,
  revocation, rejection after registration, shutdown and restart. Count
  accepted nonempty uncorrelated enqueues separately. Each update belongs
  to the same critical section as the action.
- Exercise normal replies, duplicates, real timeouts, replacement of a
  dropped ticket, bounded capacity, failed enqueues and uncorrelated
  traffic on loopback. Demonstrate how an apparently clean result table
  can conceal an unresolved earlier disposition. Observe counts locally
  without adding endpoint output, storing payloads or changing protocol.
- A dedicated owner must still validate every operation, the queue and
  generation. Counts cannot establish remote delivery, establish who
  authored traffic or recover the content of a lost reply.

Six controls failed on the baseline, which lost the history after ordinary
eviction. The corrected bridge accounts for each transition under its
existing condition lock. All 151 selected bridge and lifecycle cases
passed on Linux. No counter is exposed by the HTTP or MCP surface.
