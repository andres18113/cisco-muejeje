# Retain the original mail claim until desktop teardown

Risk L. Base d412709, feature/server-pt-sp3-mail. An operator running on
a private desktop can observe process exit and drain its host. Only its
parent can observe disappearance of that desktop after the child exits.
The existing combined stop and release method cannot convey a successful
shutdown check while deliberately retaining the claim.

## Specs

1. Disable further work and verify the original attempt marker, writer and
   independent report ledger around a confirmed shutdown. Unknown readings
   and exceptions must keep the lock. Confirm cleanup only on explicit
   evidence. No new ledger writes, grants, effects or setup authority.
2. Offer a private Python handoff to the owning supervisor. Never release
   from that handoff. Preserve the public tool and deployed host behavior
   for an explicit combined shutdown. The parent still verifies the original
   evidence, attempt, process, mailbox and desktop before release.
3. Generate false, unknown, interrupted, malformed and stale custody cases.
   Verify positive shutdown with and without parent handoff. Check that the
   stopped host always rejects further authority.

## Tasks

- Prove the failure on unknown ledger state and the missing handoff.
- Share the shutdown checks with the existing combined release.
- Exercise the SDK host, compatibility and closure controls.

## Log

This boundary does not wait for or infer native desktop closure. A closing
supervisor with any missing proof must retain the claim.

Unchecked false-like readings reproduced two premature releases on the
base. Nine other controls exposed the absence of a separate handoff.
After correction the stopped host retained its claim in every failed
case and on successful parent handoff. All 61 focused host, SDK and
recovery checks passed on Linux.
