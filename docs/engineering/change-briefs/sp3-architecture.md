# Architecture and delivery alongside SP-3

## SP-5 architecture result

The dependency checks now pass without a list of exceptions. The default
MCP tools keep their names, order, descriptions and input schemas. Direct
Python integrations should read the [migration notes](#python-callers).
The [distribution check](server-pt-sp5-distribution.md) exercises both
installed servers. These are offline results. The [mail observations](../../reference/server-pt/evidence/public-mail/README.md)
retain their original Packet Tracer revision and coverage.

### Comparison with the two baselines

The same scanner in `tests/test_module_boundaries.py` examined each source
tree, including imports inside functions and type guards. Count each
importing and imported module pair once. A cycle here means a strongly
connected group of modules. The SP-5 measurement covers 3,281 pairs at
`80b37d79`.

| Dependency | Original brief `d16ad679` | Merged SP-3 `9226942b` | SP-5 |
| --- | ---: | ---: | ---: |
| Application to infrastructure | 52 | 38 | 0 |
| Infrastructure to application outside ports | 41 | 37 | 0 |
| Infrastructure to application ports | 12 | 16 | 42 |
| Infrastructure to application in total | 53 | 53 | 42 |
| Cyclic groups | 3 | 3 | 0 |

The adapters bind concrete implementations. Ports expose the decisions,
records and operations needed on both sides. They import no use cases.
The three cycles involved CP-SCALE checkpoints, deployment targets and
discovery safety. The guard checks for cycles even across deferred imports.
Its scope is Python source. It cannot establish runtime behavior.

The spans below run from the definition line to the last AST node, inclusive.
The 4,916-line measurement for `register_tools` came between the first two
columns, after the ACL extraction. A dash indicates an absent definition.

| Definition | Original | SP-3 | SP-5 | Responsibility separated |
| --- | ---: | ---: | ---: | --- |
| `PositiveVoiceSliceQualifier` | 2,586 | 2,586 | 611 | Slice planning, STP, acquisition, observations and cleanup |
| `ControlPlaneCompiler` | 2,163 | 2,163 | 393 | Protocol planners and failure scenarios |
| `register_tools` | 5,358 | 4,552 | 118 | Families share the original channel and registry |
| `PacketTracerEnterpriseConfigurationRuntime` | 3,894 | 4,091 | 582 | Dispatch, typed readers and convergence |
| `register_module_tools` | — | 342 | 11 | Catalog, validation, payloads and handlers |
| `_Probe` | — | 290 | 198 | Reply decoding and bounded ping samples |
| `HttpCustody` | — | 241 | 170 | Listener identity and retirement by generation |
| `MailReceiptStore` | — | 206 | 141 | Receipt coding, history and reservation policy |
| `apply_enterprise_services` | 877 | 903 | 211 | Admission, capability resolution and outcome projection |

### What the offline comparisons established

- The 64 enterprise and 65 developer tool inventories matched in order.
  Both produced the same 482 command comparisons per surface. Separate
  comparisons covered 488 module cases, 218 artifact replies with 86 files,
  both channels and 28 deployment cases per surface.
- The control-plane review compared 769 observations, including one-shot
  iterators. The runtime extraction matched 13 public signatures and 1,832
  synthetic episodes before the explicit interruption corrections. The
  CP-SCALE writers retained the bytes of 15 artifacts.
- All 23 service scenarios matched after admission extraction, with clocks
  and test nonces controlled. The interruption correction then changed
  one expected case. A dropped channel still stopped services after one
  configuration batch. Its diagnostic is now bounded, unsubmitted actions
  are identified and the session failure is explicit.
- The synthetic DHCP product sent twice across two invocations after a
  malformed native reply. After correction the durable result records the
  uncertain effect and refuses reuse. Each of four missing, malformed or
  interrupted reply cases produced one submission across both invocations.
- Voice fault tests covered 109 interruption points, late and contradictory
  samples and missing Realtime evidence. All six causal comparisons require
  an observed acquisition window. These changes do not qualify new devices.

### Remaining priorities

Keep the behavior checks with each boundary. A transport implementation
that raises an opaque exception without a partial report still cannot say
which operation reached a device. The application stops and reports a
session failure. Third-party runtimes should provide the typed interruption
when the prefix and in-flight batch are known.

Service and qualification entry points stop on an unconfirmed HTTP or
ledger queue receipt. A typed admission refusal leaves the refused batch
unsubmitted. Other callbacks that return only a boolean can still
interpret `False` as a negative reply. Their implementations need to
report uncertain handoffs explicitly.

The number of definitions spanning at least 200 lines changed from 73
functions and 75 classes in merged SP-3 to 60 functions and 77 classes.
Five extracted classes cross that size in new paths. They own the slice
plan, experiment selection, foundation readings and the two forwarding
observers. Further work should start with the legacy `ServiceCompiler`
(2,676 lines) and `ConfigurationApplicator` (1,836 lines) when changes to
service planning or phase handling require it. Preserve dependency order
and interruption tests when splitting either one.

## Original scope

Base `d16ad679a23b3ef73b425461b8aa975aaab1bf18` on
`feature/server-pt-sp3-mail`. Risk L. The maintainer checkout has an
unrelated untracked `typescript`. SP-3C.1 was the first mail task. See the
[current LIVE plan](../server-pt-sp3-mission.md) for outstanding observations.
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
6. Select one channel for each classic operation, including both VLAN
   submissions, ACL object calls, removals and module installations. Simulate
   the other channel becoming available and the selected one failing. Require
   zero substitutions or retries. A missing, ambiguous or unreadable module
   target and an unconfirmed required model must prevent the whole installation.
   Preserve uncertainty and sanitize malformed installation replies. Keep
   disconnected previews, tool descriptors and valid generated commands.

## Tasks

- Extract the adapter and scanner, verify parity and failure semantics (1–2, `cd8e1db`).
- Check locked CI, packaging and the release boundary (3–4, `3c4f03b`, owner release pending).
- Publish the updated mission and reviewed checkpoint (5, `e12bf50`).
- Isolate main push checks and cover twelve ACL object variants (1, 3, `3d9fc3c`).
- Close the remaining topology exception paths (2, `32debb0`).
- Pin the remaining classic operations and validate module targets (1, 6, `b15712fa`).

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

### Follow-up to the independent inventory

At `3d9fc3c`, extend spec 2 to the same exception in the remaining classic
query-backed operations. A failing query must prevent NAT, VLAN, hardening,
STP, port security and both NetFlow mutations. A late connection cannot
replace NetFlow validation. Keep disconnected previews and require NetFlow
to use the same transport for inventory and submission. Test each family
against synthetic callbacks. Existing per-family rules for missing optional
port data, removal tools without topology queries and other transports are
outside this change. Never infer native execution from these checks.

### Independent review of the supplied layer report

The operator supplied a Markdown report for `e12bf50` (SHA-256 of the report
`c802feef259b4dae750986d751f38866395cf95e956d1cb5736835b25793a110`).
I parsed the Python sources from Git archives independently. For both that
revision and `3d9fc3c`, the 280 listed imports matched by source, line,
target and execution context. The 46 file entries and all 144 symbol ranges
also matched. Scope was 497 Python files under src, including its guard.
Use physical lines, and inclusive AST ranges starting at the definition,
excluding decorators. Nested definitions overlap. Their sizes cannot be added
to measure total debt. These are selected import directions, not all imports.

| Direction | Statements | Distinct module pairs | Source files | Interpretation |
| --- | ---: | ---: | ---: | --- |
| Application to infrastructure | 50 | 50 | 30 | 19 catalog, 13 execution, 10 persistence and 8 generator dependencies. All cross the application boundary. |
| Infrastructure to application | 55 | 53 | 30 | 12 port statements, 21 CP-SCALE and 22 use-case statements. Two are type-only. Separate contracts from invocations. |
| Adapters to infrastructure | 175 | 175 | 27 | 121 CLI, 46 MCP and 8 service session imports. Composition is expected here. Inspect embedded policy and direct I/O. |

The repeated pairs are in `infrastructure/observation/cp_scale_live.py`
with `application.cp_scale_live.contracts` and
`application.use_cases.observe_serial_orientation`. Across the selected
directions 278 statements are at module scope and two under TYPE_CHECKING.
This AST check cannot detect arbitrary runtime wiring.

At `32debb0` the new application helper brings the count to 498. Three import
line numbers moved. The module pair counts are unchanged. The 46 large files
now total 97,464 lines, up from 97,462. There are still 72 functions and
72 classes spanning at least 200 lines. The registry gained two lines with
the NetFlow correction. Its 4,918-line registration function includes 86
direct nested functions, 59 of them tool handlers. By contrast the 650-line
native DHCP group verifier has no nested functions. They need different
refactors. The previous ACL extraction had already reduced the registration
function from 5,358 to 4,916 lines before the supplied inventory.

### Next boundaries in priority order

1. **Effect safety.** Five additional synthetic sends occurred after failed
   topology queries. Eight NetFlow cases exposed missing channel binding or
   unsafe dispatch. They now pass. The application helper owns exception
   handling across six modules. NetFlow rejects late availability and binds
   reads and writes to one channel. Test cross-channel changes on the other
   classic tools separately. Their injected callbacks can still select
   transport independently.
2. **Mail eligibility.** Use the [resolved setup diagnosis](sp3c-public.md#log)
   when reviewing the [application contract](sp3-mail-eligibility.md).
   Preserve replay protection, account binding, both status checks and
   the independent witness. Retain construction of stores
   and bridge sessions at the composition boundary.
3. **Deployment and CP-SCALE.** Start with the five concrete imports in
   `compose_cp_scale_canonical.py` and the four in
   `setup_server_pt_commissioning.py`. The latter creates a manifest store
   from another store's root. Inject it. In `cp_scale_live_backend.py`,
   separate Git reads from application composition and discovery. Preserve
   deferred store creation. In `infrastructure/persistence/cp_scale_live.py`
   move archive I/O behind a store port. In the observation module separate
   retry decisions from individual reads. Exercise history, refusal, failure
   and cleanup parity before removing each allowlist entry.
4. **Cohesive extractions.** Continue the MCP family registrations with
   descriptor and generated-command comparisons. For DHCP, first separate
   pure evidence decisions from the timed acquisition loop. Keep ownership
   and rollback in one coordinator. Characterize the 877-line public service
   application function before changing its outcome aggregation. Keep
   `tests/test_module_boundaries.py` strict and shrink the exception lists.

### Classic transport and module installation

Risk L from `cdd007d`. The registry selects a channel separately at each
callback. On a change of availability this can send a mutation to another
channel after validating the original one. Module installation also skips
its checks on an empty inventory, which includes an unreadable response.
Bind callbacks to the existing bridge per invocation, check all requested
module targets before the first power cycle, extract module registration
and exercise these faults with synthetic transports. Preserve existing
removal policy and optional port checks. This work excludes new native
effects and Enterprise transport changes.

Offline at the base, 70 of 101 cases failed. Fourteen module submissions
escaped validation and four bad readings raised unsanitized exceptions.
Five malformed reply controls exposed raw responses or incorrect outcome
classification. The correction binds one channel across 13 tools, preserves
static previews and checks model restrictions across the entire batch.
Module registration now shares the ACL and registry bridge callbacks.
JSON serialization can change source escapes for non-ASCII input.

The two ordered MCP surfaces matched all 64 and 65 descriptors. For each of
the 13 actions the connected preview and successful submission matched the
base, including all generated commands and both VLAN submissions. On Linux
653 affected checks passed with loopback. Fifteen further controls covered
preview reads, model evidence and escaping. The final focused run passed 471
checks. No Packet Tracer behavior is inferred.

### Expand the checked type boundary

Keep the five established files. Check the 18 added mail, classic channel
and DHCP observation modules in the same command and hosted job. This is
an offline verification change. Use the source directory as the root for
the checker and explicit package bases, matching the one production
namespace without changing the process import path. Require the same
locked build and version. A first run over 23 modules found one nullable
receipt digest passed to the string validator. Check presence before
validation and leave the evidence semantics intact.

### Trace the integrated SP-3 tasks

Risk L for the evidence references at `db3a609b`. Some task lists still
refer to draft commits outside the published history or show pending
code already checked in. Update only task references that have matching
changes on this branch. Require an ancestor containing the corresponding
source, test or design before citing it. Keep the original experimental
bases, worktree measurements, reviews and historical artifacts. A
source reference never settles a pending operation or claims LIVE
qualification. Check the task links, whitespace and documentation build.

The task lists now cite 38 verified ancestors across 21 briefs. These
are the integrated changes. A local hash in an older log still identifies
the worktree where that check ran. None of the earlier grants transfers.
The classic transport and module work landed in `b15712fa` and
`8dffb280`. Deployment ports and the CP-SCALE archive landed in
`d38ac6c4` and `a359f97e`. DHCP and CP-SCALE observation decisions
moved in `831f8a50` and `d4c90af5`. The application owns paired
eligibility at `ea8a2426` and shares the lease decoder at `a950c09d`.
See the [type check boundary](sp3-type-boundary.md) and the
[regression selection](sp3d-regressions.md) for checked scope.

### SP-5 implementation of remaining priorities

Risk L. The owner requested closure of the architecture debt alongside
distribution integration. The original report predates the deployment,
eligibility, archive, DHCP and transport changes above. Check the actual
crossings in the integrated source. Remove concrete dependencies at their
composition sites. Keep the import guard exact, with no new exceptions.
The goal is preserved behavior at the public entry points.

- Continue the classic MCP family extractions. Supply NAT, VLAN, switch
  security and hardening rendering at the adapter. Preserve both ordered
  tool surfaces, schemas, descriptions, previews, generated commands,
  channel binding and refusal before dispatch on bad readings.
- Characterize Server-PT client and service outcome aggregation before
  moving the decisions out of the public coordinator. Check success,
  partial, contradictory and withheld observations. One coordinator keeps
  effect ordering, persistence, release and rollback. Keep catalog decisions
  explicit and avoid hidden dependencies.
- Complete commissioning ports for cleanup and acceptance sealing. Keep
  the bound roots, store lifetimes, immutable records, import isolation,
  manifest validation, failure behavior and resource ownership unchanged.
- Verify the CP-SCALE and DHCP boundaries already moved, then remove
  remaining concrete couplings along those paths where the existing
  contracts permit. Check deferred acquisition, ordering, read limits,
  historical results and cleanup. Keep transport and evidence independent.

Each increment uses a private checkout with focused characterization
and negative tests. Integrate through Git. Check the combined change
against the release brief, compare with the original tree and seek
independent native and Claude review. No new native operation, grant,
change to historical evidence or extension distribution. Reject drift
and revert the affected change before publication if parity cannot be
established. Future native work needs a fresh inventory and authority.

### Expanded SP-5 scope from the owner's inventory

The integrated SP-3 tree has 38 application imports of infrastructure and
37 reverse module pairs outside application ports. The owner requested
both directions and the eight named symbols. Preserve the exact import
guard and measure inclusive AST spans from each definition. Resolve a
dependency by moving a decision to its owner or injecting a real contract.
Do not hide crossings in dynamic imports, shared globals or facade modules.
Retain the existing compatibility surface, fail-closed behavior and original
evidence. Do not use a line limit as a substitute for a behavior check.

- Split ControlPlaneCompiler by protocol and failure planning. Compare
  compiled actions, order, diagnostics and capability limits.
- Extract voice slice preparation, decisions and observations while keeping
  one owner of effect order, termination and cleanup. Keep the configuration
  runtime's forwarding and trunk waits, clocks, admission and event evidence
  intact as their policies move to focused collaborators.
- In the registry also separate module handlers and registrations. Split
  the mail routing probe, HTTP custody and receipt persistence by ownership.
  Preserve canonical strings, process identity, single dispatch, resource
  lifetime, atomic reservation, replay refusal and read-only status.
- Complete prequalification, including the commissioning evidence contract.
  Follow the remaining boundary list through catalog, generation, runtime,
  observation, replay, checkpoint and persistence consumers. Preserve lazy
  acquisition, import isolation, immutable records and negative controls.
  Verify the actual entry paths and prior failure examples after integration.

Use isolated, reviewable commits with focused offline characterization.
Do not merge a behavior drift or assume static identity from green tests.
Report remaining debt and any limitation explicitly. Delivery includes
a fresh review of the combined code and distribution.

### Separating measurements from decisions

The first extraction put versioned tables in the domain. The existing
backend-neutrality check rejected both the service and port tables. Preserve
that check. The independent Claude review agreed on a separate, enumerated
set of static measurements that imports only models and deterministic
standard-library helpers. The domain cannot depend on these measurements.
Application and adapter code may project the records. Runtime readers,
file access, clocks, generation and network calls stay outside. Require
the import guard to cover every package, including the measurement tables.

Keep the public catalog imports bound to the same objects. Preserve the
independent mail setup comparison, overrides for port and control-plane
callers and the existing build-label behavior of control-plane profiles.
A label alone provides no new capability evidence. Compare catalog digests,
profile projections, rejection paths and the earlier neutrality failure.

The neutrality test failed for two files before moving the tables and
passed unchanged afterward. The 383 focused checks included both public
service and inventory paths. Before and after, the same 16 port records,
18 service projections and control-plane profiles produced identical
digests. Direct link-profile comparison found 26 differences, all
`EvidenceRecord.timestamp` defaults assigned during model construction.
Excluding only those timestamps, the link digests matched. Keep model
timestamps as part of the existing evidence contract.


### Evidence defects exposed by the extractions

Treat the following corrections separately from the behavior-preserving
splits. Require a failing offline example before each correction and keep
the original data, authorization boundaries and public tool descriptors.

- Resolve the empty control-plane capability fallback before consuming
  input iterators. A generator must not grant a profile to a compile that
  began without one. Compare complete plans and issues to the old compiler.
- At service lookup check the identity of the record as well as its type.
  Refuse mismatched service, operation and DHCP records before any batch.
  Preserve legitimate aliases, absence semantics and exact catalog origin.
- In the voice qualification fixture, keep acquisition evidence tied to
  the actual window and each edge intervention tied to its own access
  action. A raised observation must preserve earlier failures and any
  original simulation mode needed for cleanup. Keep completed observations
  when a later read raises, including the gate and both realtime readings.
  Publish phone outcomes only as a complete group. Keep one cleanup owner.
  Exercise the exact wait deadline and compare successful and interrupted
  traces. Never rerun a possible effect.

These are offline regression obligations. The archived qualification data
and its conclusions stay tied to the original revisions.

### Python callers

The MCP tools keep their input schemas and names. Python integrations
that use the standard Packet Tracer catalog should select the adapter at
the edge of their program. For example, keep the existing call arguments
and change the import.

```python
from packet_tracer_mcp.adapters.enterprise import compose_enterprise_reference
```

The same module supplies `plan_enterprise_hardware`,
`execute_enterprise_reference`, `apply_enterprise_services`,
`prepare_server_pt_commissioning`, `run_server_pt_setup`,
`prepare_http_acceptance`, `seal_server_pt_acceptance`,
`qualify_cp_scale_progressive` and the `capability_catalog_for` factory.

Direct callers of the nine unbound functions in
`packet_tracer_mcp.application.use_cases` must now supply a catalog
factory as their first positional argument. Direct progressive qualification
also requires the `execution_use_case` keyword argument. The adapter binds
both defaults. This keeps the choice of concrete implementations outside
the use cases, without a process-wide registry or a second import namespace.
Import `read_git_repository_state` from
`packet_tracer_mcp.infrastructure.execution.cp_scale_live_backend` when
providing Git evidence.

For report output, import `write_cp_scale_live_artifacts` and
`write_cp_scale_offline_artifacts` from the same enterprise adapter.
Their direct use cases now take a `CPScaleArtifactWriter` as the first
positional argument. The default adapter checks each path before rendering
the corresponding file.

The classic Python calls also take explicit rendering functions. To keep
the default script and device configurations, supply both renderers.

```python
from packet_tracer_mcp.application.dto.requests import PlanTopologyDTO
from packet_tracer_mcp.application.use_cases.full_build import full_build
from packet_tracer_mcp.infrastructure.generator.cli_config_generator import (
    generate_all_configs,
)
from packet_tracer_mcp.infrastructure.generator.ptbuilder_generator import (
    generate_full_script,
)

build = full_build(
    PlanTopologyDTO(routers=2, dhcp=True),
    render_script=generate_full_script,
    render_configs=generate_all_configs,
)
assert build.is_valid and build.script and build.configs
```

For other direct calls, import the following functions from the indicated
modules under `packet_tracer_mcp.infrastructure.generator`.

| Call | Module | Keyword arguments |
| --- | --- | --- |
| `generate_script_uc` | `ptbuilder_generator` | `render_full=generate_full_script`, `render_topology=generate_ptbuilder_script` |
| `generate_configs_uc` | `cli_config_generator` | `render=generate_all_configs` |
| `apply_nat_uc`, `remove_nat_uc` | `classic_ios` | `render=render_nat`, `render=render_nat_removal` respectively |
| `apply_stp_uc`, `apply_port_security_uc` | `classic_ios` | `render=render_stp`, `render=render_port_security` respectively |
| `apply_hardening_uc` | `classic_ios` | `render=render_hardening` |
| `apply_vlan_uc` | `classic_ios` | `render_switch=render_switch_vlan`, `render_router=render_router_subinterfaces` |
| `apply_vlan_uc` | `vlan_cli_generator` | `switch_supports_encap=switch_supports_encap` |

For a classic export, use `export_plan(plan, project_name, output_dir)`
from `packet_tracer_mcp.adapters.mcp.project_tools`. The unbound
`export_artifacts_uc` takes an explicit `write` callback. For
`prequalify_server_pt`, pass `catalog_factory=packet_tracer_enterprise_capability_adapter`
from `packet_tracer_mcp.infrastructure.catalog.enterprise_capabilities`.

The internal `DispatchOutcome` protocol exposes read-only observations.
An integration that supplies its own dataclass should define `dispatch`,
`result`, `body` and `detail` directly, without inheriting the protocol.
The type checker recognizes the fields structurally. Explicit inheritance
would install properties without setters on that dataclass.

### Independent review of the integrated layers

At `8e4ee790` the independent Opus review confirmed the dependency
directions and registration structure. It identified remaining responsibilities
which an import count misses. Close them as part of the existing L change.

- Keep application ports focused on typed requests, results and reader
  contracts. Give the reusable observations from the IOS and DHCP readers
  and the fixed capacity campaign facts explicit owners in `measurements`.
  Retain one deterministic decoder for acquisition and replay. Check each
  module's imports and prohibit access to I/O, clocks and environment
  selection. Preserve immutable authority, identities and fail-closed
  admission. Keep policy decisions with the corresponding workflow.
- Move the two CP-SCALE report writers to infrastructure. Separate any
  formatting that consumes workflow types from disk writes. Preserve the
  exact filenames, path bounds and output bytes. Remove the source cycles
  between checkpoint and run ports and between discovery and live safety.
  Test the whole dependency graph including deferred and type-only edges.
- The public service use case still executes too much of the admission
  process inline. Separate bounded decisions from the ordered coordinator
  without changing command order, lazy reads, refusals, result records,
  effects or cleanup. Check valid and contradictory evidence, with and
  without DHCP and mail, and replay representative failure paths.

Keep the original observations and public MCP identities. A failure of
parity blocks the affected change until it is corrected and reviewed.

The complete Python import graph also showed a third deferred loop
between deployment and runtime target definitions. Include it in the
source check. For CP-SCALE, put the target, typed evidence and intrinsic
invariants in domain models. Correlate that evidence and determine the
preflight outcome in a pure qualification rule. Ports own reader contracts
and observations. Keep OS field mapping outside the domain and the
existing diagnostic strings, process policy and decision order unchanged.

### Faults during voice teardown and STP observation

The native reviewer reproduced three further gaps with offline doubles.
A missing mode reading was treated as Realtime, an unconfirmed restoration
was reported as successful, and a single interrupt during device removal
prevented the remaining owned removals. Require a boolean reading with
authority before a mode write and an observed matching result before
claiming restoration. Reject missing or mistyped before and after values
at the simulation adapter. A command-only mode provider returning no
observation needs one fresh read to publish a restoration result.
An interrupted measurement skips that extra read. An explicit negative
or contradictory observation is final. Treat unsuccessful removals and
already absent devices separately from acknowledged removals. The final
inventory decides whether the workspace matches its original state. Never repeat a setter or a removal. Complete
the already owned cleanup sequence and final inventory on an interrupted
removal, then propagate the interrupt. Keep phone evidence separate from
the mode and workspace results.

The same reviewer measured a three-second gate accepting its first FWD at
four seconds, and a paired gate combining FWD observations from different
samples. Bound the final sleep and any admitted observation by the actual
deadline. Preserve the time to first FWD for each port while requiring an
authoritative joint sample for a claim of simultaneous forwarding. Exercise
exact deadline, late response, reversion, unreadable samples and timeout
with the same clocks and no retry of an uncertain operation. Test the
caller's decision as well as each gate. These are offline corrections.
No new LIVE permission or reinterpretation of an earlier pass follows.

### Endpoint dispatch coverage

Independent Opus review found that moving endpoint script literals into a
pure builder hid the sending sites from the containment inventory. Require
the inventory to detect both builders as values, including qualified and
aliased uses. Map the owning facade and the dispatcher separately. A
synthetic sender outside the classified families must fail the sweep.

A direct E5 caller can supply more inactive clients than the compiler
admits. Use the same domain ceiling at both boundaries. Unsupported
bindings and oversized guards must produce no submission, and neither
script builder may emit a setter or rely on undeclared guard state.
Evaluate the complete script in the offline engine at and above the limit.
Also check how a transport exception after an accepted batch is represented
before deciding whether that contract needs a separate change.

### Evidence required to publish a causal result

An offline edge test with only separate forwarding samples produced a
negative DHCP conclusion with zero registration checks. A second test
lost the Realtime reading at either end of the window yet reported a
positive causal effect. Require an open acquisition window, both observed
Realtime readings and the corresponding forwarding gates for all six
causal comparisons. Keep named stop reasons for unmet preconditions and
keep independent observations available. Use explicit Realtime evidence
in the existing positive matrix fixtures and verify both missing readings.
An ambiguous STP row cannot authorize a window. Reject a foundation read
that finishes beyond the deadline even if the read itself is positive.
Exercise the real IOS parser on duplicate and contradictory rows.

### Partial transport interruption

A transport exception after an accepted IOS or endpoint batch erased
the dispatch record and left a clean journal. Preserve the known prefix,
the uncertain in-flight batch and the untouched suffix separately. Use a
typed interruption at the runtime boundary to avoid returning normally
to a caller that cannot consume partial outcomes. Stop later phases,
retain uncertain effects in the journal and never replay. Check the
application, direct callers and cleanup separately. Keep confirmed
rejection, pre-dispatch failure and native response semantics distinct.

The IOS parser retains the state column verbatim. A truncated or extended
forwarding token must not authorize the phone experiment. Test malformed
prefixes and retain the short and long states in the recorded fixtures.

The Opus recheck passed the builder inventory and requested coverage for
the retained private builder alias. Include its use in the negative
control. Exercise all sixteen inactive clients in the engine. Withhold
the last one, then verify exactly one setter once all sixteen exist.

Follow the interruption into service admission. An accepted but malformed
native DHCP response carries an uncertain effect even though its individual
row records channel acceptance. Exercise the product with the real
configuration dispatcher and a synthetic transport. The active run must
withhold service effects, retain uncertainty on disk and prevent automatic
reuse when the same deployment is requested again. Preserve confirmed
contradictions and all preflight refusals.

### Queue receipts and refusals

Both independent reviews reproduced a local ledger refusal treated as a
lost command. Preserve the typed refusal and reason, including for direct
fixture callers. The refused batch and suffix stay unsubmitted. Earlier
receipts remain in force. Check both IOS and endpoints with zero and one
admitted send. Include the guarded native mode and fixed channel refusal.

The HTTP queue can also return a missing receipt as false and the
qualification ledger records a false send as uncertain. At those service
boundaries, stop after the first unconfirmed handoff and keep the
accepted prefix. Preserve explicit negative replies from other transports.
Treat a native reply that exceeds the JSON decoder's nesting bound as a
malformed response. Reproduce these cases with local replacement channels,
without a network request, a listener or a simulator.

Carry the pre-dispatch distinction through service admission too. A typed
refusal on an unsent action must stop the service stage without claiming
that the refused call might have run. No relay may isolate a session-level
stop. An opaque failure retains its conservative classification.

Confirm the same reporting at the two other observed boundaries. When
the service mutation gate closes before the runtime call, retain a clean
journal and mark every action in that batch unsubmitted. When the web
fixture loses an endpoint receipt, preserve the ledger's uncertainty
and the fixture's stop reason. Check Q1, D-WEB and SP4-P with no E6 call.

The independent Muejeje review of `733d2f49` confirmed the pre-dispatch
correction and identified both reporting gaps. Five regression checks
failed on `ee81051c`, including a complete product invocation where a
closed gate produced an uncertain effect despite zero sends. Use the
same typed refusal for both admission and dispatch. A web fixture retains
its endpoint diagnostic and never enters the service stage after losing a
receipt. The full suite also exposed eight relay tests using an incomplete
result double. Use the actual configuration result model and verify that
a session stop cannot be confined to one relay.
