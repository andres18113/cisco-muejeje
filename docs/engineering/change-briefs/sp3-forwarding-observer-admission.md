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

- S1–S3. Exercise the registered executor on synthetic terminals (`cd43452d`).
- S1–S3. Share admission and preserve stop and attribution facts (`cd43452d`).

## Log

Review flagged two unguarded sample openings after the measured access
window change. The FILE hold motivates a synthetic test of slow complete
reads followed by a short tail. It gives no evidence that either of these
observers failed in Packet Tracer.

On the base, 34 tests failed and 13 controls passed. With 125 ms left
the fast terminal accepted four further calls for trunk and eight for
routed forwarding. Both started a new round with 1.375 s after a 1.5 s
read. A missing reply allowed further calls. Exceptions already stopped
the channel.

Each episode now measures trunk, interface and route queries separately.
The same four-call floor, 250 ms grant and measured command reserve as
STP apply. A caller cap shorter than both the configured window and one
second applies unchanged to the first round only. An in-progress episode
may wait out a short tail. A clock still short of the boundary reports
`insufficient_dispatch_time`. The estimate cannot guarantee that the
next response will arrive in time.

An extra check caught a partial routed pair counted as a complete round.
The interface rows remain available and the round is incomplete. The
focused run passed 138 tests including the E14 deadline and success
controls. Independent review and Packet Tracer behavior remain unverified.
