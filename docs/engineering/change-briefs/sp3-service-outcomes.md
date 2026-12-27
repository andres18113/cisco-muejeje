# Service outcome classification

Risk L. At a9aee50, move required-check and pre-persistence run decisions
from the enterprise service entry into a domain module. Preserve the
four-input MCP contract, all admission decisions, journal operations,
capabilities, diagnostics, mail behavior and historical evidence. No LIVE
claim or new permission is part of this offline increment.

## Specs

1. Classify a client's required checks independently of optional evidence
   and ordering. Exercise every action status, empty requirements, mixes
   and permutations. Preserve the distinction between absence of checks
   and absence of required services in a run.
2. Give E5 uncertainty first priority, including its explicit refusal.
   Generate conflicting application, failure and client outcomes. Keep
   failed application, unknown effects, failed required clients and
   partial E6 ahead of verified clients in the same order as the base.
3. Preserve public reporting and execution boundaries. Check typed outcomes,
   the compact response, the last durable record and the order of writes
   and effects, including a failed terminal write. Admission refusals,
   gate halts and persistence failure remain application responsibilities.

## Tasks

- [x] Characterize the base through the public entry and domain inputs (1–3).
- [x] Expose both pure decisions with explicit uncertainty precedence (1–2).
- [x] Compare the candidate with the base and run affected suites (1–3).

## Log

The architecture brief requests characterization before moving outcome
aggregation. The public function delegates execution and completion. Its
admission and dispatch contracts stay intact. The existing completion
branch interprets the E5 refusal before computing the run verdict. This
decision belongs with the E5 uncertainty flag. A later failure to persist
the record still changes the public delivery verdict independently.

On the base, 32 cases passed, including all four execution verdicts with
and without durable completion. Two additional tests failed because the
old internal classification function could not accept the E5 refusal.
The public entry already handled it in its completion branch. The change
gives that existing precedence to the pure function and retains internal
imports used by callers. All 34 cases passed after extraction.

A differential check evaluated the terminal expressions from the old and
new completion functions over 772,500 combinations of E6 results, failure
codes, required and optional client statuses, E5 uncertainty and applicable
refusals. Another 15,625 combinations covered required checks. All matched.
The public entry and 45 other definitions retained their AST. Completion
changed only at the assignment of the provisional verdict.

Ruff, formatting, the configured 23-file mypy check and a direct mypy
check of the new domain file passed. A separate check of the entry module
reported the same 21 legacy errors at the base and on the proposed code.
No public tool, fixture, credential or transport contract changed.

Across 51 affected files on Linux, 1,357 tests passed and one Windows
file-sharing test was skipped. MkDocs built with two existing CP-SCALE
link warnings. The delivery checkout owns integration and independent review.
