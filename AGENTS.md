# Cisco-Muejeje working agreement

Read [the engineering standard](docs/engineering/standards.md) from this
checkout before planning or editing. This file and that standard are the
shared authority. Tool files import them by relative path. Keep project
rules out of global preferences.

## Start with the result

1. Check the checkout, branch, HEAD, local changes and current authorization.
   Find the last **observed** result. For SP-3, start at the
   [current decision](docs/engineering/server-pt-sp3-mission.md) and the
   latest local custody entry. A past run is evidence for its own scope.
2. Name the next user-visible outcome, what would prove it and what could
   invalidate it. Classify risk and record the design before implementation.
   Reuse the current issue, brief or run record as the standard allows.
3. Work on the first missing observation. If a safe, reviewed public run is
   ready and authorized, run it. Otherwise resolve the specific blocker.
   Parallel work must answer a separate decision. Keep one writer per
   worktree and one supervisor per lab. Keep other activity off the lab
   host during an episode. Use a separate environment for parallel work.
4. After a failure, keep the relevant sanitized reading, fix the cause,
   check the affected path and obtain any required new review. Never replay
   a possible effect. Carry existing authorization forward within scope.
   If a failure recurs, revisit the design. A count alone never stops work.
5. Report the outcome and its proof first. Identify the remaining gap,
   owner or dependency and next action. Keep offline checks, historical
   observations and fresh LIVE results separate. Never award `VERIFIED`
   without the required direct observation.

## Work safely

- Keep `main` for accepted work. Preserve unrelated files, unpublished work,
  other checkouts and their environments. Integrate changes through Git.
  Use Windows Git for Windows checkouts. Leave owner decisions to the owner.
- Use this checkout's editable install and `.venv`. Never set a custom
  `PYTHONPATH`. Import only `packet_tracer_mcp`. Keep `src/__init__.py`
  and the [namespace controls](docs/engineering/change-briefs/namespace-migration.md).
  Never introduce an alias in `sys.modules`.
- Before a LIVE mutation, run `ImportIsolationPreflight` in the **mutating
  process**. Require this checkout's interpreter and package origin, with
  neither `src.packet_tracer_mcp` nor `pytest` loaded. Keep all campaign
  checks for authority, identity, provenance, custody and cleanup.
- For local checks use [Testing](docs/testing.md). Verify the authoritative
  main ref first (`cisco/main` here). Run the affected checks during work.
  Reserve the full suite and exact-commit CI for delivery unless an actual
  execution contract requires them earlier.

## Packet Tracer safety constraints

1. Serialize every JavaScript data field with `json.dumps`. Never use raw
   f-strings to build executable JavaScript.
2. Build paths with path operations. For external components use
   `safe_name_component()` and `resolve_within()` from `shared/utils.py`.
3. Authenticate every HTTP bridge endpoint except `/ping`. Keep secrets
   and the separate ACL-protected file mailbox under `%LOCALAPPDATA%`.
   Offline tests use a synthetic token, disposable profile and ephemeral ports.
4. Put business rules in the domain, outside Pydantic parsing. Return
   `ValidationResult` and let the use case decide whether to proceed.
5. Preserve the namespace and LIVE process checks above on every entry path.
6. Verify unused API signatures against Cisco's reference before coding.
7. Honor fixed transports and exact grants. Pasted `executeCode()` uses one
   line without `//`. Preserve the guarded `try`/`catch` in fire-and-forget
   code so a modal cannot stop polling.

## Context and handoff

Search for the relevant section first. Aim for 150 displayed lines per read
and 300 across a step. Select JSON fields, inspect diff statistics first and
log long checks privately. Report exit status, totals and failures. Follow
truncated evidence to the end when it can change a conclusion. At milestones,
interruptions or about 60% context, update a single checkpoint with the goal,
branch, SHA, changes, proof, outstanding effects and next decision.
