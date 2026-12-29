# Engineering standards

The active checkout's `AGENTS.md` and this file govern project work. Tool
files import both by relative path. A checkout owns its instructions,
environment and evidence. A fresh agent checks the relevant sources once.
Investigate loading problems when instructions are missing or inconsistent.

## Decide what would prove the result

Write the outcome, its observable acceptance check and the invariant that
must survive. Use the smallest change that can produce that evidence. For a
LIVE feature, identify the public action, the independent observation and
the cleanup check. A refusal test alone cannot show the success path works.

| Current state | Next action | Evidence that changes the decision |
| --- | --- | --- |
| Lab held or previous effect uncertain | Inspect custody read-only. Review recovery for the original identity. | Proven release or a specific unresolved effect |
| Reproducible defect | Reproduce at its owning boundary, correct it and run the affected checks. | A failing control now passes and the accepted case still works |
| Ready for an authorized observation | Run the reviewed action under its actual contract. | A fresh reading, a recorded contradiction or an exact stop reason |
| External dependency unavailable | Prepare the missing input or another independent user outcome. | A usable prerequisite, verified result or named blocker with a resume condition |
| Candidate ready for delivery | Verify the combined change and request final review. | Results for the exact candidate, including all required LIVE observations |

Name the decision before adding a suite, review, document or abstraction.
Reuse unchanged evidence **within its original scope**. Reopen a check when
its inputs, risk, required freshness or contract change. Do not repeat a
matrix to fill a wait. Do not turn a voluntary precaution into a prerequisite.

## Quality method and risk

Use the highest credible impact. Raise the classification as facts emerge.
Never lower it to avoid a control. Record the design before implementation.

| Risk | Impact | Sufficient design record |
| --- | --- | --- |
| S | Local, no behavior or contract change | One sentence in the task or diff discussion |
| M | Bounded behavior, parser, integration or internal interface | Outcome, risk and check in the current task or existing brief |
| L | Architecture, public contract, security, authorization, evidence, persistence or LIVE effects | One versioned brief for the contract, with the acceptance checks, exclusions, failure boundaries, recovery and review |

For L, update the owning brief in `docs/engineering/change-briefs/` or
the controlled private plan for machine-specific operations. Link a
private outcome through a sanitized public record when permitted. Keep
requirements, affected work and evidence together. A new attempt needs
its own grant and record. It needs a new design only if the contract changes.
Keep old records intact. A Git commit already identifies its own change.

## Verification and review

- For a behavior defect, show the failure on the affected version first.
  Check the corrected case and known good inputs. Generate faults where
  ordering, combinations or timing matter. Keep the sanitized reading
  behind each refusal. State what a search covered and what it missed.
- Test at the owning level. Use unit tests for rules, integration tests
  for boundaries and acceptance observations for product claims. For
  documentation use links, privacy, examples and the rendered build.
- During iteration, run affected checks. Before LIVE, require the authorized
  scope, clean pinned source and inventory, target-host identity, affected
  tests, applicable operator checks, bounded work, stop conditions and
  a reviewed recovery plan. Keep all requirements of the approved kit,
  including checks performed outside its code. Hosted CI and unrelated
  regressions never gate a trial.
- Review your diff. L work needs independent challenge. Give the reviewer
  a specific effect, source, fault and proposed proof. Resolve blockers
  before that effect. Record reviewer, scope, findings and disposition.
  A plan, a static review and a run prove different things. Follow any
  stricter reviewer and exact-source requirements in the mission.
- Preserve user authorization within scope. Ask for a changed product
  contract or missing authority. Respect a later pause or cancellation.
  An unresolved effect is never permission to retry it. The owner decides
  final acceptance and merge.

## Effects and evidence

Require exact identity, authorization and provenance before effects. Missing,
foreign or ambiguous inputs fail closed. Use bounded retries only for
read-only operations, contractual idempotency or proven non-execution.
After a lost response, retain reservations and reconcile read-only. Never
resend, refetch, save or close again on the strength of a timeout.

Record scope, commit, tree, operator inventory, environment, attempt,
authorization reference, observed values and restoration. Keep secrets
and raw operator material private. Preserve typed errors and causes internally.
Expose sanitized diagnostics. Historical evidence is immutable. Never
weaken tests, security or acceptance rules to obtain a passing result.

Assess each claim separately under its owning contract. `VERIFIED` needs
the specified positive observation at that boundary. Configuration, dispatch,
delivery, client receipt, authentication and cleanup do not imply one
another. Preserve `PARTIAL`, `UNKNOWN`, `UNOBSERVABLE`, `INCONCLUSIVE`
and failures when warranted. An offline test, documentation or an earlier
attempt cannot establish current LIVE behavior.

## Coding and architecture

Use English for maintained code, tests, diagnostics, documents and commits.
Preserve protocols, localized content, external literals and historical data.
Follow PEP 8 and PEP 257. Type public boundaries and define their results
and errors. Keep JavaScript data separate from code and handle asynchronous
failures explicitly. Follow the project's Packet Tracer rules in `AGENTS.md`.

Keep the domain deterministic and backend-neutral. The versioned tables
in `measurements` contain recorded backend facts and their projections.
They can use domain model types. The domain cannot import these tables.
Readers shared by acquisition and replay decode supplied observations
deterministically. Keep I/O, clocks, generated commands and environment
choices outside the tables and readers. Application use cases drive
injected ports. Infrastructure owns I/O and backend adapters. It may
import application ports. Ports cannot import workflows or infrastructure.
The MCP boundary registers tools. Put directly testable behavior with its owner,
outside registration closures. Preserve public compatibility. Extract a
responsibility when it reduces coupling or duplicated decisions. Avoid
size-only changes. Keep the module dependency check free of exceptions.

## Delivery

Use [Testing](../testing.md) for commands. Before a push run the affected
checks, whitespace check and local quality gate. Verify the authoritative
main ref first. Use `cisco/main` in the maintainer checkout or `origin/main`
in a standard clone and CI. Never infer the base from the feature upstream.

The pinned Ruff gate covers all new and changed Python files. Keep existing
debt visible. No broad ignores, suppressions or expanding exclusions.
Only [registered mechanical transformations](change-briefs/mechanical-migration-quality-boundary.md)
with the required authorization and byte proof, and the exact registered
immutable evidence archive, qualify for their respective gate exceptions.

Worktree and file checks are provisional. For delivery use the clean,
exact commit with `scripts/quality_gate.py --base <verified-ref> --delivery-commit HEAD`.
Run the full suite, docs, applicable type and build checks and exact-SHA CI
on the delivery candidate. Request the hosted four-leg matrix once when
needed. Report omissions, infrastructure failures and unreviewed areas
explicitly. Delivery requires the agreed acceptance evidence and reviews.
