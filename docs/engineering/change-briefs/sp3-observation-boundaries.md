# SP-3D observation decisions

Risk L from `cdd007d` on `feature/server-pt-sp3-mail`. The SP-3 architecture
brief calls for independent tests of native DHCP evidence and CP-SCALE retry
decisions. Preserve observation status, evidence, dispatch counts and order.
No new transport, deployment, ownership, cleanup, catalog or LIVE behavior.

## Specs

1. Share the native DHCP conclusion across single and grouped observations.
   A group failure outranks a client's first local failure. Either prevents
   success. Two consecutive exact joins establish stability. A completed
   unassigned window contradicts the claim. Other unfinished attribution is
   inconclusive. Check generated read histories in both group orders and the
   single-client path, including lost reads and a later address collision.
2. Check the existing CP-SCALE STP refusal rule independently of each IOS
   execution. A complete read ends acquisition. A qualified pager failure
   can allow one more registered read. Every refusal must prevent another
   execution. Keep the two records independent and use only the selected
   output. Exercise combined faults, reason precedence and the attempt cap.

## Tasks

- Characterize current observations and dispatches (1–2, `831f8a50`).
- Extract the DHCP decision and verify runtime parity and STP refusal (1–2, `831f8a50`).

## Log

The registry's classic transport correction occupies disjoint paths in the
isolated test checkout. Only the observation scope is included here. The
CP-SCALE reader already separates `_stp_retry_refusal` from acquisition.
Exercise that boundary with the real result type and a synthetic executor.
Keep clock, deadline, trace custody and all reads with their existing owners.

At the base, 138 focused checks established current behavior. The extracted
rule shares the two-read threshold and the incomplete-window conclusion.
The group still tracks any prior usable address. The single-client reader
retains its own incomplete-read and unmatched-assignment flags. Each keeps
its prior stopping and trace policy.

Offline comparison on Linux covered 864 three-sample group histories and
125 single-client histories. Group scans combined exact joins, missing lease
rows, unreadable clients, duplicate addresses, APIPA and lost replies, in
both client orders with both triggers. Single-client inputs combined exact
joins, unassigned addresses, missing attribution, lost and contradicted
readings. Output records and ordered calls matched the base with a fixed
clock. The focused suite passed 143 tests after extraction. The affected
suite passed 687, with one skip for the machine-local D-DHCP record.

All 31 nonempty combinations of five STP refusal conditions prevented the
second read. The reader never consulted retry policy on a complete first
read or after the second read. The test used synthetic results. The existing
policy depends on the registered executor refusing stale output. A fabricated
executed but stale pager failure alone would permit a second read. The
executor returns `executed=False` for that freshness failure. An unobserved
echo differs from a proven dispatch mismatch. No IOS policy changed.
