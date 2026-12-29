# SP-3C.3 guard before the setup observer

Base `cdd007d80fe22d3936a0528316f9f299944f10e7` on
`feature/server-pt-sp3-mail`. Risk L for authorization and execution.
Keep new requests away from an already quarantined transport. Exclude
changes to grants, schemas, stored evidence, LIVE execution, catalog
admission, retry, lock release and recovery of a held session.

## Specs

1. Check the guarded ledger before calling the setup observer for a new
   request. With a foreign pending reservation, failed witness read or
   malformed answer, require refusal with zero setup or execution calls.
2. Continue reading matching history under current status rights without
   setup, dispatch or a fresh admission check. A matching reservation
   appearing during admission must follow the same visibility rules.
3. Keep the final atomic reservation. Simulate a writer winning after the
   precheck and require zero dispatches from the losing caller. Preserve
   private unguarded semantics and the existing guarded formats.

## Tasks

- Test prior holds, replay rights and concurrent admission, then add the
  read-only precheck in the submission use case (1–3, `7f3c3886`).

## Log

A synthetic lost dispatch left a witnessed session blocked. The application
refused a second owner's reservation but called its setup observer first.
That callback can reach a retained transport. A prior ledger read can keep
an already quarantined session untouched. It cannot serialize an external
callback against future reservations. The exclusive write transaction must
remain the gate before execution.

The precheck runs after authenticated history lookup and before setup.
Only a literal clear result admits new work on a guarded ledger. A held
result rereads the caller's operation under replay rights to handle a
concurrent winner. Authorization, status lookup, atomic reserve, terminal
writes and shutdown interlocks retain their existing behavior.

Nine failing regressions reproduced early observation, malformed admission
and race handling before the change. The corrected guard passed 17 focused
cases within 154 offline checks covering existing authorization, private
submission, protected stores, trace, receipt persistence and module
boundaries. Ruff passed on the affected Python files and mypy on the six
related production modules. No native execution result is inferred.
