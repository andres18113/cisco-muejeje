# Admission of trunk and routed forwarding reads

Risk L for LIVE dispatch and evidence. Base `9e5932a` on
`feature/server-pt-sp3-mail`. Scope covers the two readiness observers
and their existing bounded IOS channel. Exclude new time, call or retry
budgets, captures, transport changes, controller operations and LIVE runs.

## Specs

1. Reproduce any residual dispatch through registered IOS commands with
   a synthetic clock before changing behavior. Sweep the boundary before
   the prompt, command, output and attribution in each query. Preserve
   complete reads, explicit short caller windows and existing E14 results.
2. Reuse the access observer's minimum call grant and measured read cost
   within this episode. Only timely, complete, fresh and uniquely attributed
   reads may teach that cost. Verify slow cycles, a delayed prompt and
   ordinary fast reads at both sides of the threshold. Never extend a
   window or spend a call on a local refusal.
3. Keep incomplete or late reads untrusted and retain the actual stop
   reason. Check the two reads of a routed device independently. Verify
   that a missing answer or exception stops all further dispatch on the
   channel, including a later invocation. Keep episode and sample ceilings.

## Tasks

- S1–S3. Characterize both observers using the registered IOS executor.
- S1–S3. If reproduced, apply the common policy and verify affected paths.

## Log

Review flagged two unguarded sample openings after the measured access
window change. The FILE hold motivates a synthetic test of slow complete
reads followed by a short tail. It gives no evidence that either of these
observers failed in Packet Tracer.
