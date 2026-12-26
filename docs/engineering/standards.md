# Engineering standards

This document is the detailed standard incorporated by `AGENTS.md`. Repository
statements using **must** are local policy. The external standards in the final
section inform that policy; this project does not claim full conformance,
certification, or a clause-by-clause implementation.

## Instruction authority and verification

Instruction scope is intentionally separated:

- Global Codex or Claude files contain only the user's cross-project
  preferences.
- The active checkout's `AGENTS.md` is the shared Cisco-Muejeje authority.
- This file owns the detailed engineering method and rules.
- The active checkout's `CLAUDE.md` imports both files above and contains only
  Claude Code-specific differences.

Never copy project rules into global files or import an absolute path to another
checkout. Policy reaches other branches and worktrees through Git integration.
File existence proves documented configuration, not effective loading.

Codex builds its chain once per run: it uses `AGENTS.override.md` before
`AGENTS.md` at each applicable level, reads global instructions from
`CODEX_HOME` (default `~/.codex`), and then walks from repository root toward the
working directory. In a fresh session, run
`codex --cd <checkout> --ask-for-approval never "Show which instruction files are active."`
or inspect enabled session logs. Record the checkout and reported sources.

Claude Code loads user and project `CLAUDE.md` files and expands relative `@`
imports from the importing file. In a fresh interactive session, run `/context`
and inspect Memory files. If either product cannot be started independently,
record the check as pending rather than inferring success. These procedures are
based on the official
[Codex AGENTS.md guide](https://developers.openai.com/codex/guides/agents-md)
and [Claude Code memory guide](https://docs.anthropic.com/en/docs/claude-code/memory).

## Quality method and risk

Quality is defined before the code, as rules that a machine checks. The process grows
with the real risk of a change, and a step that protects neither time, cost nor quality
is removed. The steps are:

1. **Authorize.** Decide whether the request authorizes a change. An explanation or
   investigation stays read-only. Ask only for real product decisions.
2. **Bound it.** Write the outcome, what must stay accepted, and the fault model: the
   faults that count, each with its source, a native record or a stated reason. Name
   what is out of scope. For small work this is one sentence.
3. **Make the rules executable.** Before the code, write tests of what must always
   hold. Where inputs or their order vary, generate them. The rules must fail on the
   old version and must reach every kind of result.
4. **Choose the smallest design.** Prefer the change that removes states. An
   optimization needs a measured gain that is worth what it adds.
5. **Implement in small deliveries.** Compare changed behavior with the previous code.
6. **Review before LIVE.** Review high-risk work before execution. Reuse the
   review for unchanged behavior. A reproduced defect blocks the affected
   action until corrected. Continue diagnosis, fixes and independent work.
7. **Correct through the rules.** Reproduce each defect, extend the tests
   and revalidate the fix. Reassess recurring failures and change the approach
   when the evidence warrants it. Keep going regardless of the failure count.
8. **Verify in Packet Tracer.** Authorization for the task covers the LIVE
   runs, diagnostics and recovery needed to complete it, subject to the user's
   limits. Choose the sequence and number of runs from the evidence. Do not
   request permission for each scenario, correction or run. Check ownership,
   isolate the lab and record each outcome and cleanup. A new run never
   authorizes replay of a mutation with an unknown outcome.

Close the work when the applicable rules hold, blocking findings are resolved,
local checks pass on the exact commit and required LIVE outcomes have been
observed. Report failed, pending and unobservable outcomes explicitly.

Work is small when it is understood, its risk is contained, and it could be resumed
from the request and the diff. Counts of files or tests never decide this. Small work
leaves no document.

For work in progress, record the base SHA, whether the tree is dirty, the
focused checks and their results. Local iteration can use an uncommitted tree.
Run the affected checks when closing an increment and reserve the complete
delivery gate, suite and exact-commit CI for the delivery candidate. Hosted CI is never a precondition for a LIVE attempt, whatever its
state: the passing local checks named below authorize the source. Record the clean
commit and tree, the passing affected checks and observations from the target
host. Each native attempt needs its own identity, evidence and cleanup record.
Per-attempt records and single-use reservations do not require a new user decision.

Classify the change from its credible impact, never from diff size:

- **S — low risk:** local change that does not alter behavior or contracts.
- **M — medium risk:** bounded behavior, parser, integration, or internal
  interface change.
- **L — high risk:** architecture, public contract, security, authorization,
  evidence, persistence, or LIVE execution change.

When investigation exposes a higher risk, raise the classification and add the
new controls before continuing. Never lower risk to omit a control. If several
categories apply, use the highest.

The one document for large work is a versioned file under
`docs/engineering/change-briefs/`. An L change always has one, because its
authority or evidence must outlive the session. It holds, in order:

- a short header with the base commit, scope and exclusions;
- `Specs`: numbered requirements, each with its acceptance check, including the
  invariants that must remain true;
- `Tasks`: one line per task with its specs and commit; and
- `Log`, last: the original request, corrections, decisions and evidence.

A changed requirement rewrites only its spec and reopens only its tasks.
Documents written before this format stay as they are. Continue through routine
work without repeated approval requests unless the approved contract must
materially change.

Test each contract at the level that owns it: a unit test for a module's
inputs, outputs and errors, an integration test for a boundary, and an
acceptance check for an outcome.

After the implementation point, validate applicable levels from focused to
broader scope, self-review the entire diff, complete acceptance traceability,
and run CI on the exact delivery commit. Large work also needs the bounded
review described above. A
non-applicable level needs a reason. Tests and expected results derive from the
requirements, not from incidental implementation behavior. Pure documentation
changes do not need invented unit tests.

## Coding standard

English is canonical for maintained identifiers, comments, docstrings, new
diagnostics, tests, documentation, and commits. Exceptions are external
literals, localized content, attribution or quotation, immutable historical
evidence, and public/protocol contracts that must not be translated
incidentally. Language detection heuristics are review aids, never definitive
proof.

Python follows PEP 8 and PEP 257. Public boundaries have useful type annotations
and explicit input, output, and error contracts. Prefer readable, direct code;
do not add speculative abstractions or refactor solely because a file is large.
Ruff enforces the configured mechanical subset, while review covers semantics
that a formatter or linter cannot establish.

For maintained JavaScript and scripts:

- use English for maintained names, comments, diagnostics, and tests;
- define boundary inputs, outputs, asynchronous completion, and error behavior
  in code or adjacent API documentation;
- keep data separate from executable source and serialize untrusted values;
- use explicit error handling at external and asynchronous boundaries; and
- follow the local file's stable formatting unless an automated formatter is
  adopted for that language.

Adoption is progressive. New code and every changed Python file must satisfy the
current Ruff gate. Do not translate or reformat unrelated legacy files. Existing
debt is recorded in the active M/L brief; it is not hidden with global ignores,
growing exclusions, or broad suppressions.

## Architecture and test design

- Domain code contains deterministic business concepts and rules, with no I/O
  or concrete backend dependency.
- Application code orchestrates use cases through ports. Infrastructure
  implements backend, transport, filesystem, persistence, and framework
  integration.
- Structural validation and deserialization are separate from business rules.
  Successful parsing does not establish business admissibility.
- Put a helper in the module or layer that owns its behavior. `shared` is for
  genuinely cross-cutting concepts, not the automatic destination for reusable
  code.
- `tests/test_module_boundaries.py` enforces the inward direction. Its lists of
  known exceptions may only shrink.
- Avoid speculative abstractions, semantic duplication, and size-only
  refactors. A large cohesive module is preferable to arbitrary fragmentation;
  a small module may still violate boundaries.
- Treat file growth as a review signal. Extract a cohesive responsibility when
  tracing decisions or testing their invariants becomes difficult. Keep I/O at
  explicit ports and shared observations bounded by the workload.
- Organize tests around cohesive behavior. Avoid monolithic test files and do
  not copy production algorithms into tests as the oracle.

## Errors, effects, retries, and evidence

Authorize and validate fail-closed before effects. Required identity and
provenance must match exact expected values; missing or unobservable values are
unknown, not permission. Preserve typed error categories and causal chains while
sanitizing secrets and unsafe external detail at public boundaries.

Retries must be bounded and permitted only when the operation is read-only,
idempotent by contract, or there is reliable evidence that no effect occurred.
A timeout with unknown outcome never authorizes repeating a mutation.

Track capability, execution, and evidence independently:

- `DOCUMENTED` does not imply `SUPPORTED`.
- Configuration or dispatch does not imply an observed result.
- `PARTIAL`, `APPLIED`, or unobservable output does not imply `VERIFIED`.
- Offline CI does not prove LIVE Packet Tracer behavior.
- Earlier or foreign evidence does not substitute for exact current provenance.

Historical evidence is immutable. New evidence must identify the source tree,
commit, environment, authorization, observed result, and cleanup state required
by its governing contract.

## Hosted CI cost

Hosted minutes are a limited budget. A push to a feature branch starts no hosted
job. A pull request that is ready for review runs one Windows and one Linux leg;
keep it a draft while iterating. The four-leg matrix runs on request, once, for a
delivery candidate. Before every push, run the affected tests and the quality
gate locally. The local suite runs in parallel with
`python -m pytest -q -n auto --dist worksteal`.

## Autonomous correction and review

Agents may correct causal defects inside the approved contract. On failure,
classify the defect as a requirements, design, implementation, or test defect;
fix the originating layer and revalidate the focused test, affected area, and
broader suite in proportion to risk.

Never weaken tests, acceptance criteria, security, authorization, or evidence
semantics to obtain green. A material contract change requires approval.
Behavioral bugs require a reproducible regression; write RED first especially at
critical boundaries or when the cause is ambiguous. Do not manufacture RED for
a change with no behavior.

Self-review is mandatory and does not replace the bounded review of large work. State
plainly what no reviewer has seen. The user gives the final approval and decides the
merge.

## Executable controls and human review

`pyproject.toml` pins Ruff and holds its lint/format configuration.
`scripts/quality_gate.py` is the one local and CI entry point. A full gate
requires `--base`. There is no universal remote name: select the reference for
the authoritative `main` in the current checkout and prove it resolves to a
commit before invoking the gate. This maintainer checkout uses `cisco/main`; a
standard clone and GitHub Actions use `origin/main`. Never silently guess a
remote or derive the base from the feature branch upstream, which could compare
the branch with itself. The gate re-resolves the selected reference and prints
the base and merge-base SHAs. Worktree mode checks complete committed, staged,
unstaged, and untracked Python paths but is provisional because it reads
filesystem bytes. Delivery mode additionally requires `--delivery-commit`, a
clean tree/index, no tracked path flagged `skip-worktree` or `assume-unchanged`,
and exact equality with `HEAD`, so the checked-out files are the requested
commit's content after Git's checkout conversion. Missing paths and
unresolved identities fail closed. `--files` is a focused check, never delivery
validation.

The gate intentionally does not scan every legacy Python file. This makes the
adoption boundary measurable without global ignores or mass formatting. The
behavioral tests prove both a clean positive control and a known failing
violation. Expanding the enforced scope is a separate change with its own debt
assessment.

Touching a file semantically means owning its current Ruff state. An authorized
mechanical migration is the one exception, because rewriting one token per import
across hundreds of files would otherwise report untouched historical debt as new.
A file is exempt only when applying a transformation registered in
`scripts/mechanical_migration.py` to its base revision reconstructs the candidate
exactly. In delivery mode both revisions are the stored Git blobs at the merge
base and the delivery commit, so no checkout conversion participates; worktree
mode compares filesystem bytes with normalized line endings and stays
provisional. A delivery exemption needs a committed authorization record, passed
with `--mechanical-authorization`, whose exact base commit equals the comparison
merge base; any other merge base leaves the record inactive and grants nothing.
Delivery accepts no other authority, from the command line or a Python caller.
`--mechanical-migration IDENTIFIER` authorizes provisional worktree runs only.
Registration, a base-bound authorization, and per-file proof are all required;
diff size, file name, branch, callee names, and in-file markers grant nothing,
and a dynamic string is rewritten only at a registered audited site. An unproven
delta is authored work and an unverifiable comparison fails the gate. A run that
grants an exemption prints every authorization and exempted path. The
[mechanical migration quality boundary](change-briefs/mechanical-migration-quality-boundary.md)
brief holds the contract and the procedure for registering a new transformation.

Raw executable scripts preserved as immutable LIVE evidence are data, not
maintained Python. The only such quality-gate classification is the exact
registered archive paths and SHA-256 bytes in `scripts/quality_gate.py`. The
gate also verifies the pinned manifest digest, every archived file hash, and
the complete file set before omitting those raw scripts from Ruff. A missing,
added or changed archive file fails the gate; every other Python file, including
new or unverifiable evidence, remains Ruff-gated. This classification does not
authorize a source edit, a mechanical-migration exemption, or LIVE behavior.

| Automated | Requires human or independent review |
| --- | --- |
| Ruff lint and format on changed Python | Risk classification and justified test levels |
| Offline pytest on Windows/Linux and Python 3.11/3.13 | Architectural fitness and absence of speculative abstractions |
| MkDocs build and whitespace check | Contract meaning, evidence claims, and safe exception handling |
| Quality-gate positive and negative controls | ISO mapping or any claim of external conformity |
| Exact-SHA CI status | LIVE behavior and final independent approval |

## Reference basis

The repository's quality method and its S/M/L tailoring are project decisions,
not requirements quoted from ISO. They are informed by the following official
sources, using the published editions current when this standard was written:

- [ISO/IEC/IEEE 12207:2026](https://www.iso.org/standard/90219.html) for
  software life-cycle process vocabulary and incremental application.
- [ISO/IEC/IEEE 29148:2018](https://www.iso.org/standard/72089.html) for
  requirements engineering and requirements information items.
- [ISO/IEC/IEEE 42010:2022](https://www.iso.org/standard/74393.html) for
  architecture-description concepts and stakeholder concerns.
- [ISO/IEC/IEEE 29119-2:2021](https://www.iso.org/standard/79428.html) for
  software test processes across life-cycle models.
- [ISO/IEC 25010:2023](https://www.iso.org/standard/78176.html) for the product
  quality model used when identifying quality impacts.
- [ISO/IEC 27001:2022](https://www.iso.org/standard/27001) for risk-based
  information-security management context.
- [PEP 8](https://peps.python.org/pep-0008/) and
  [PEP 257](https://peps.python.org/pep-0257/) for Python style and docstrings.
- Ruff's official [configuration](https://docs.astral.sh/ruff/configuration/),
  [formatter](https://docs.astral.sh/ruff/formatter/), and
  [versioning](https://docs.astral.sh/ruff/versioning/) documentation for the
  executable lint/format controls and exact-version policy.
