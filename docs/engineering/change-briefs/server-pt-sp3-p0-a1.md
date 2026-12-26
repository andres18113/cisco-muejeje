# SP-3 P0-A1 · Empty PC mail browser

**Scope ID `SP3-P0-A1-01` · Execution BLOCKED.** This proposed work order
defines the limits of one structure-only attempt. No attempt has been
consumed. The [maintainer's instructions](server-pt-sp3-mail.md#p0-a1-authorization-and-offline-trials)
are the source of authority. This document cannot grant itself permission,
issue a launch receipt or permit P0-A2. The execution lead must verify
the exact scope against that authority and bind a separate one-use release
record to all conditions below. An absent or inconsistent record forbids
launch. Any effect outside the authorized scope requires a new decision.

## Question and release conditions

Can a Windows observer distinguish an empty stock PC-PT mail browser from
a second PC's empty browser, prove which PC and account it inspected and
release its own resources without disturbing the running session?

Prepare one fresh attempt identity on `feature/server-pt-sp3-mail` descended
from `4745d28621874b07bd64cef17f48640be67b43a4`. Before opening, bind
that identity to this file's digest, the clean published commit and tree,
the exact launcher, observer, fixture, cleanup and check digests and the
review of those files. The same source must pass local Linux and Windows
checks, delivery validation and fault tests. Refuse stale or reused records.
Preserve a spent attempt after any stop. Never reuse P01–P07, a web
allocation, or a previous approval file.

The current synthetic Windows fixture has no external target. A reviewed
adapter and fixed selector manifest are still missing. Before launch,
identify offline and pin the built-in Desktop tab, Mail application,
inbox list, return and dialog-close controls, their non-content automation
IDs, exact parent paths, control types, supported patterns and maximum
child counts. Require a unique list, known non-password properties and
an independent empty-state indicator. The first observation cannot set
the expected structure. Unknown selectors or effects block launch.
Require offline tests for
wrong process, stale handles, an ambiguous browser, swapped accounts,
foreign focus, password controls, unknown properties, cancellation,
exhausted budgets, a stalled worker and failed restoration before launch.

## Allocation

- One idle dedicated Windows host, Packet Tracer 9.0.1.0858, one lifecycle
  lock, one newly launched blank disposable document, Realtime, no existing
  session, pending mailbox work or unrelated windows in the process cohort.
  Verify the empty semantic baseline. Never attach to an existing lab.
- Before effects the actual mutating process must pass
  `ImportIsolationPreflight` with the local virtual environment and
  package, no retired namespace and no pytest. Verify owned PID, process
  incarnation, executable, helpers, document and deployment at every
  boundary. Reserve the attempt durably before the single launch.
- One switch, one Server-PT and two fixed PC-PT clients on one isolated
  LAN. PC2 is the target. PC1 is the decoy. Use direct addresses, one
  synthetic domain and two different fresh accounts. No external mail,
  DHCP, web checks, DNS checks or shared accounts.
- Use only the authenticated HTTP bridge with a fresh poll for setup,
  binding reads and teardown. Keep credentials transient. No password
  getters, intents containing passwords, file mailbox traffic, PTMP,
  packet capture, listeners, screenshots, clipboard, raw trees or raw
  text. Windows UI Automation observes structure locally only.
- Expected duration 10–15 minutes. Hard limit 900 seconds including
  240 seconds reserved for restoration, retirement and sealing. Allocate
  up to 180 seconds for launch and ownership, 300 for fixture and empty
  baseline, 180 for observation. Never borrow the cleanup reserve.
  Each worker gets at most 10 seconds and its dedicated helper at most
  35 seconds within the remaining phase budget. No automatic repeats.

## Allowed observations and effects

1. Configure only the disposable topology, server, accounts and clients.
   Establish empty server mailboxes and record the PC baseline as observed.
   Verify both distinct owner devices, addresses, domains, users and server
   bindings without reading passwords. A null or partial result cannot
   establish emptiness. Send, Receive, SMTP dispatch and POP3 fetch each
   have a budget of **zero**.
2. Bind PC2 and PC1 to different accounts via independent IPC readback.
   Use only a proven named dialog path. Record one distinct owned handle
   per PC from the initial single-device visibility changes. Challenge
   those fixed assignments by hiding and restoring one named device at
   a time, first PC2 then PC1, then in reverse order. Each edge must change
   exactly the predicted handle while the other stays visible. Require
   the same process incarnation, document and handles throughout. Check
   the focused PC against IPC on return. Test the decoy against the
   target assignment and require refusal. Swapping either account or
   either handle must fail even when both views show identical counts.
   If the IPC observations cannot distinguish the assignments the result
   is at most INCONCLUSIVE. See `tests/test_sp3_a1_ownership.py`.
3. For each bound dialog once, select the pinned Desktop tab and invoke
   only the pinned built-in Mail control. Check the exact list path.
   Compare the two PC and account bindings, server mailboxes and independent
   fetch counters before and after. An implicit fetch violates scope.
   Missing counters cannot certify its absence. Return from the application,
   restore the original tab and hide or close only the dialog opened by
   the probe. No arbitrary control invocation or title-based selection.
4. A separate MTA worker may inspect only bounded direct children along
   pinned paths within the owned view. Allow role, control type, password exclusion, pattern
   availability, fixed automation ID comparisons and counts. Refuse unknown
   password flags before descent. Never retain raw identifiers.
   No names, values, previews, message fields, navigation by coordinates,
   scrolling, realizing items, global hooks or desktop searches.
5. Stop on identity drift, unowned UI, a provider error, missing evidence,
   lost response, cancellation or timeout. Quarantine uncertain effects.
   No retries, blanket close, crash-dialog dismissal or forced PT exit.

## Decision and evidence

Record VERIFIED only for the narrow structural observation if both bindings
remain stable, the negative ownership control works, the expected inbox
structure is present, the visible counts are zero, independent counters
confirm no automatic fetch and restoration is verified. A canvas or
inaccessible structure is UNOBSERVABLE. Ambiguity
is INCONCLUSIVE. Report failed checks as FAILED and missing release evidence
as UNKNOWN. A zero visible count cannot establish mailbox completeness.

On every path stop the observer, join the worker and verify helper exit.
On a stall the watchdog may terminate only its own isolated observer
helper after rechecking identity. Record release as UNKNOWN in that case.
Restore the original views and focus and recheck identities while the
session is alive. Restore the lab, verify the baseline twice and Realtime,
then use normal owned retirement. If ownership is uncertain, stop further
effects and preserve the outstanding state. Process shutdown cannot replace
the in-session checks.

Seal the original authorization, source and tool digests, attempt and
operation identities, dependencies, phase durations, budgets used, sanitized
role counts, match flags, reason codes, release, restoration and final
census separately. Preserve every refusal. The
[P0-A2 decision](../../architecture/sp3-release-research.md#p0-a2-feasibility)
requires more than this experiment can demonstrate.
