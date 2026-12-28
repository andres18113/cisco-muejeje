# Offline bridge isolation

Risk L, base `5a3879be5dc1d5ac0c4866610def8c30a40ab41d`, clean independent
integration checkout. Scope is the test harness and test doubles. No changes
to product HTTP, FILE, token policy, runtime authority, held recovery or LIVE
evidence. A transient non-free port coincided with the Windows 3.13 suite.
The timing alone cannot identify an owner.

## Specs

1. Offline capability tests exercise the real selection gate, including
   failed bootstrap, without attempting to listen or call the configured
   operator bridge. Detect both outbound connections and binds independently
   of the reported readiness result. Exercise the entire suite under the
   same check and close any other demonstrated routes.
2. Keep real ephemeral loopback, HTTP privacy, token and refusal tests. Keep
   FILE and token state disposable before collection. No pytest hash of the
   operator's token. Prove this with a synthetic inherited profile, and keep
   the repository, explicit protected paths and the redirected token under
   change detection.
3. Check both hosts with synthetic state and independent listener observations.
   Preserve the exact original E9-43 record. Never infer an IPC command, a
   release, or the identity of an earlier process from an offline result.

## Tasks

- Reproduce the accidental port and profile accesses (1, 2, open).
- Isolate the underlying paths and check positive controls (1, 2, open).
- Verify complete suite and native observations (3, open).

## Log

The initial static trace showed that the capability fixture still asked the
real registry for a signed ping before calling its fake selection. Empty
selection also requested the real bootstrap. The suite's original integrity
check captured the inherited profile token before installing temporary
state, even with an environment token set. Use only synthetic profiles for
fault injection. The current campaign remains held during these checks.
