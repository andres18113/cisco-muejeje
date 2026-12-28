# SP-3C.3 runtime mailbox histories

Base `1421b7617b4417310d4eb5ab5f141436f15401fe` on
`feature/server-pt-sp3-mail`. Risk L for evidence. Tests only. Exercise the
existing generated SMTP JavaScript and compare complete synthetic histories.
Exclude LIVE, new IPC readers, production changes, authorization extensions,
native Receive, authentication and any capability or support claim.

## Specs

1. Drive planned opposite, many-to-one and disjoint pairs through the Node
   transport double. Take five complete joint snapshots from the resulting
   synthetic state. Match every distinct operation only for one exact
   per-account history. Check independent orders, preserved old copies
   and a shared mailbox with one consumer.
2. Refuse the whole history if an equal-sized mailbox hides a substituted
   body or duplicate, an unrelated copy changes, two recipients compete
   for one inbox or the per-PC claim blocks a repeated sender. Exercise
   both a second target and a new operation on the same pair.
3. Cancel immediately after the generated SMTP effect and before the
   caller can observe its reply. Reopen the witnessed ledger and read
   status and the identical request with all execution ports closed.
   Retain the unknown result and the reservation with one observed send.

## Tasks

- Exercise the runtime through five synthetic snapshots (1–2, `a9aee50e`).
- Challenge post-effect cancellation and durable replay (3, `a9aee50e`).

## Log

The SP-3C.3 mission calls for complete counted snapshots and recovery.
Earlier runtime tests establish per-message counter ambiguity and the
per-PC claim. Earlier joint comparisons build their histories from the
plan. This test increment connects the SMTP execution double to the
existing comparison. The simulator owns all synthetic mailboxes. A
test-only transfer supplies the PC states independently of the comparator.
No production account or inbox is read. No behavior change requires RED.

The initial setup double grouped different PCs into one runtime call. The
runtime correctly refused a multi-host batch. The test now configures each
PC separately and requires the existing partial password footprint. Both
submit orders and concurrent callers are exercised. The runtime serializes
access to the shared engine. This does not establish concurrent execution
inside Packet Tracer.

A substitution in an unrelated inbox left both generated per-message checks
at PARTIAL with the same counters. Comparing the complete double state
instead rejected the history. The per-PC claim refused each second send,
whether its destination changed or stayed the same. Neither partial history
earned any matched operation. The witnessed cancellation left one generated
server copy and an unresolved reservation. Reopening could read the same
unknown result without another script or secret resolution.

Linux offline with Python 3.12.3 and Node 24.24.0 passed 18 focused cases
and 233 affected cases including the focused set. Ruff and formatting
passed. Complete PC mailboxes and the transfer are test inputs. The
comparison cannot reconstruct joint observations from separate counters,
authorize more reads or prove any native multi-message flow.
