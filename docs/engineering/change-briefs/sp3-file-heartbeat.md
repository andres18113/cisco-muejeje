# FileBridge heartbeat evidence

Risk L, d981440. During review of SP-3D a future timestamp and unrelated
directory could be treated as proof of a running Script Engine. Preserve
the existing lifetime and the distinction between liveness and execution.

## Specs

- Admit a single regular heartbeat in the local mailbox, with a modification
  time at or before the observation and strictly inside the freshness limit.
  Refuse missing, inaccessible, redirected or multiply linked objects.
- Sample time after reading file metadata so a concurrent heartbeat cannot
  appear to have arrived in the future just because stat ran second.
- The check is read-only. No transport fallback, new grants, dispatch,
  privilege changes or projection of liveness onto previously sent requests.

## Tasks

1. Inject temporal and filesystem substitutions including failures.
2. Use one metadata observation and a bounded age.
3. Check transport, SDK and existing positive heartbeat cases offline.

## Log

The authenticated HTTP protocol and extension are outside this change.
Each supervisor still has to establish the parent directory, process,
current attempt, fresh post-launch activity and custody before effects.

Five failures on the base covered two future offsets, a directory,
a symlink and a hard link. The corrected transport and the private
worker controls passed 795 tests on Linux with five platform skips.
