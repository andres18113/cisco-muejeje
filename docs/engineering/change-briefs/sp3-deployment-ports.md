# SP-3 deployment dependencies

Base `cdd007d80fe22d3936a0528316f9f299944f10e7` on
`feature/server-pt-sp3-mail`. Risk L. This increment covers the first
deployment boundaries in the [architecture brief](sp3-architecture.md).
It excludes Packet Tracer execution, archive changes, retries, new catalog
entries, MCP surface changes and changes to a previous operation's evidence.

## Specs

1. Keep the nine concrete catalog and persistence imports out of the two
   application modules. Keep Git reads separate from CP-SCALE composition
   and probe discovery. Shrink both exception inventories. Check imports,
   module loading and the existing architecture rules.
2. Inject the scoped commissioning catalog, port inventory and a manifest
   store factory. Only open that store after verified E4 and its durable
   record. Require an exact reload before E5. Exercise foreign workspaces,
   failed E4, factory, save and reload failures, conflicting records and
   admission loss. Retain typed refusal categories and keep errors private.
3. Compose CP-SCALE with injected hardware, topology, control plane and
   voice inputs. Reuse the same control plane profiles for projections
   unless the caller supplies an explicit override, including an empty map.
   Check all stage identities against the original product, both PoE archives,
   absent evidence and missing capabilities. Confirm lazy, per-root stores.
4. Keep CLI behavior, release and cleanup rules intact. Run affected tests,
   Ruff and whitespace checks. Report offline results separately from LIVE.

5. Preserve an explicitly supplied hardware catalog even if it is false
   in a Boolean context. For a missing model, or a contradictory identity
   or category, retain an UNKNOWN row with the planned identity and refuse
   before returning an executable plan. Test both composers with generated
   faults. Keep the ordinary policy for known models with unknown dimensions.

## Tasks

- Move CP-SCALE composition to the adapter and pin projection inputs (1, 3, `d38ac6c4`).
- Inject the commissioning ports and preserve refusal timing (1, 2, `d38ac6c4`).
- Bind the catalog and reject absent or conflicting model identities (5, `d38ac6c4`).
- Check boundary, parity, history, failure and cleanup controls (1–5, `d38ac6c4`).

## Log

The user requested continuing SP-3 from the base above. The initial checkout
was clean in a separate local clone. The old setup constructed a manifest
store from another store's root. CP-SCALE projected stages by resolving a
fresh catalog with the default build. Both create hidden dependencies.
The CLI will own backend wiring. Tests use a distinct manifest repository
and missing or overridden evidence to make the boundaries observable.
The canonical CP-SCALE module and several direct callers have pre-existing
Ruff issues. Apply the configured rules to each touched file and compare
the original stage identities after formatting.


The extended type check exposed an existing missing-category construction
in both composers when the catalog returned no model. The setup control
also showed that an explicit empty catalog was bypassed during composition.
The check now covers both common hardware readers and the CP-SCALE adapter.

### Implementation and offline verification

The CLI adapter `adapters/cli/cp_scale_composition.py` now owns the original
CP-SCALE defaults and lazy catalog stores. The application function takes
explicit ports. Existing CLI callers use the adapter. The commissioning CLI
binds its governed deployments directory to the manifest factory. The
application retains the sealed baseline, E4, manifest reload and second
admission order. A missing writer or path prevents E5. Ten application
imports of infrastructure and two infrastructure imports of application
use cases left the boundary inventories. No new exceptions were added.

Tests first reproduced the missing factory, unintended E9 defaults, a false
catalog binding falling back to the default, missing device categories and
cross-model or cross-category readings. Fault injection during the extraction
also reproduced missing writer methods and a missing manifest path reaching
E5. The corrected tests cover 30 cases in `tests/test_sp3_deployment_ports.py`.

On the provisional Linux tree, 1,926 tests passed across 108 files covering
the direct consumers, PoE, CP-SCALE, commissioning, manifests and architecture.
Two Windows window tests were skipped. The eight CP-SCALE stage identities
matched the base for both replayed PoE history and synthetic evidence. The
comparison covered physical topology, configuration, control plane and voice
hashes. An empty store retained its original refusal. The 22 touched Python
files passed Ruff lint and formatting. Configured mypy passed, as did six
deployment files checked separately. Extending that check to both composers
left 13 pre-existing errors, down from 23 using the base sources. These concern
forwarding and route value types and the E6 service capability annotation.

This isolated clone had no `cisco/main` reference. The maintainer checkout
owns the integration gate, independent review and exact-commit verification.
No native operation was attempted.

The integration check also challenged nonempty format specifications.
All three enum classes failed a width-sensitive rendering control after
the change to StrEnum. Binding Enum.__format__ alongside Enum.__str__
preserves the old qualified labels, including the CLI mode.

### Windows integration follow-up

The exact 5a045c5 checkout failed six new deployment cases on Windows.
A separate native check using the real store reproduced an error opening
the temporary file with a 92-character base directory. The final record
would have used 241 characters. The temporary name repeated the full
record digest and reached 274. Correct the persistence layer so that
staging never requires more filename space than the destination, retaining
a random exclusive name, containment, sync, atomic replace, and both
content hashes. Keep tests using the standard checkout and temp roots.

An additional inspection measured 259–260 characters for final records
under the local Windows pytest worker roots. Use compact unique fixture
directories for these two tests. The production temporary file uses only
the exclusive UUID beside the final record. Its name is now shorter than
the existing final name. This does not extend Windows final path limits.
