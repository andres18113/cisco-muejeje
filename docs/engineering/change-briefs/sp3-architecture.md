# Architecture and delivery alongside SP-3

Base `d16ad679a23b3ef73b425461b8aa975aaab1bf18` on
`feature/server-pt-sp3-mail`. Risk L. The maintainer checkout has an
unrelated untracked `typescript`. Keep SP-3C.1 as the first mail task.
Make independent, reviewable corrections. This increment excludes new PT
effects, public contract changes, acceptance, merge and release publication.

## Specs

1. Preserve all MCP tool names, schemas, descriptions, order and the existing
   bridge session. Extract the ACL family and isolate the mailbox scanner.
   Compare the registered surface and generated script against the base.
   Run scanner fault and bridge containment tests. Preserve the 100-message
   bound, typed counters, polling and evidence limits.
2. Remove concrete generator imports from ACL and interface tuning use cases.
   Compose rendering through injected ports. Shrink the boundary allowlist.
   Require a safe failure before dispatch when a supplied topology query or
   validation fails. Exercise both entry paths, including malformed input,
   secret-bearing exceptions, dry runs and success. A missing template must
   prevent planning. Preserve valid template clamping and existing previews.
3. Run pytest on main pushes, both systems on ready PRs and four legs on
   request. Keep feature pushes and drafts out of pytest. Collect branch
   coverage and check a defined type boundary. Verify workflow policy,
   local execution and the actual hosted outcome separately.
4. Lock dependency resolution including test, docs and quality extras.
   Exercise a clean install, package build and version consistency. Preserve
   the public version until the owner chooses a release. Require a versioned
   tag, release notes, artifact checksums and installed smoke tests before
   claiming release. Distribute only an independently redistributable,
   qualified .pts with source provenance, import, shutdown and recovery
   evidence. Keep that work separate from mail qualification.
5. Require native Codex delegation and Claude via Agents Muejeje in the
   continuing mission. Review changed boundaries before LIVE and the final
   corrected candidate. Keep evidence and open work in the handoff.

## Tasks

- Extract the adapter and scanner, verify parity and failure semantics (1–2, `cd8e1db`).
- Check locked CI, packaging and the release boundary (3–4, `3c4f03b`, owner release pending).
- Publish the updated mission and reviewed checkpoint (5, this documentation commit).

## Log

At the user's request, three native agents audited the registry and runtime,
legacy validation, and CI and packaging. At the base, 46 tracked Python files
under src exceeded 1,000 lines. The runtime had 6,532 lines and register_tools
spanned 5,358. The boundary inventory recorded 52 application imports across
32 modules. Adapter imports of infrastructure are allowed. Split by ownership,
not an arbitrary length limit. Reassess the remaining exceptions incrementally.

An offline query exception produced a warning containing the exception text
and one send for both affected use cases. A missing STAR catalog entry allowed
two routers. The workflow subscribed to main but its pytest job excluded
pushes. The cisco remote advertised zero tags. Version 0.8.0 alone establishes
no release. The upstream extension and unpublished build inputs have separate
distribution constraints.

### First increment

The new application rendering callbacks are required keyword arguments on
three internal use cases. The MCP composition root supplies them. The ACL
preview now uses the shared JSON encoder. Whitespace between arguments and
Unicode escapes can change while decoded IOS and router data stay intact.
An absent optional topology query retains its static-only semantics. A
supplied query that fails prevents dispatch. Missing templates raise a
sanitized error because some existing callers discard the validation result.

The registry now delegates all four ACL tools over its own callbacks. The
scanner owns query construction and payload consistency. Timing and transport
remain in the runtime. Two application exceptions were removed. The mutation
inventory now detects injected bridge calls in all six classic use cases.
The other four still need individual validation audits. Do not infer safety
from their inclusion in the inventory.

Two original faults and the CI omissions produced 12 failing cases and four
controls. The first Claude review caught a new parse error in the object
backend. All four dry-run tests reproduced it. After correction, Node parsed
both tools with and without port binding. Twelve object scripts matched the
base byte for byte, including both directions and replacement modes.
The two MCP surfaces preserved their 64 and 65 ordered tool descriptors.
A separate differential check matched 128 generated mailbox scripts.

The lock resolves runtime and extras. CI uses uv 0.13.15 and verifies freshness.
The first mypy scope is the five files in pyproject.toml. Branch coverage is
reported on Linux with no percentage gate. The independent extension still
requires export, redistribution clearance, shutdown qualification and a
separate owner release. This work confers no new Packet Tracer support.
