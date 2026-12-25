# Module dependency review and method change

Base commit `4fa635f7cba969326037d7ff416ae2d199480ba1`. Risk L, because it moves
a layer boundary and changes the engineering standard.

In scope: a dependency review of every package, the domain boundary, a control
that keeps it, the ODD method, and the hosted CI budget. Out of scope: MCP tool
contracts, LIVE behavior, and splitting large modules.

## Review

Measured from the syntax tree of 450 modules. No import cycle exists at load
time, and the runtime depends only on `mcp` and `pydantic`.

| Package | Lines | Role | Finding |
| --- | --- | --- | --- |
| `adapters/mcp` | 7k | 63 tools and the resources | Thin contract, but `tool_registry.py` registers every tool in one 5,525-line file. |
| `adapters/cli` | 7k | Qualification and commissioning | Composition root. Broad imports are expected here. |
| `application` | 62k | Use cases, qualification workflows, ports | 32 modules name a concrete backend, in 52 imports. |
| `domain` | 58k | Models, rules, compilers | Seven modules imported infrastructure catalogs. Fixed here. |
| `infrastructure` | 55k | Catalogs, generators, execution, persistence | 19 modules use application code that is not a port, in 41 imports. |
| `shared` | 0.5k | Enums and path safety | Clean. |

The 52 application imports reach catalogs (19), execution (13), generators (10)
and persistence (10). Generators and capability catalogs are pure, so moving
them inward is cheap. Execution and persistence need a port.

`application/use_cases` and `application/server_service_qualification` import
each other, although no single module cycle results. `qualify_server_services`
is the only composition point on one side, so it belongs in the second package.

## Specs

| Spec | Acceptance check |
| --- | --- |
| S1. The domain imports no outer layer. | `test_inner_layers_never_import_outward` finds none. |
| S2. The move changes no product behavior. | Catalog contents have equal digests before and after. Plans for 36 requests are byte-equal to those of the base commit. |
| S3. Existing importers keep working. | The old catalog paths re-export the same objects, and the full suite passes. |
| S4. Known exceptions can only shrink. | `test_the_known_exceptions_only_shrink` fails on a new or a stale entry. |
| S5. The standard states ODD and keeps every safety rule. | Only the method, brief format and CI passages change. LIVE authorization, identity, evidence and cleanup stay. |
| S6. A feature push costs no hosted minutes, and hosted CI never gates LIVE. | The workflow triggers and the standard say so. Experimental campaigns, which include every SP-2 campaign, already refuse a CI claim in code. |

## Tasks

| Task | Specs |
| --- | --- |
| T1. Move `devices`, `aliases`, `cables` and `templates` to `domain/catalog`. | S1, S2, S3 |
| T2. Add `tests/test_module_boundaries.py`. | S1, S4 |
| T3. Rewrite the method section of the standard. | S5 |
| T4. Reduce the workflow and run the suite in parallel. | S6 |

Next candidates, in order of value for cost: move the pure CLI generators
inward; register MCP tools by family; give persistence a port. None blocks SP-2.

## Log

- Request, 2026-12-22: "Under Review the architecture and dependencies for each
  MCP module. Although the project currently follows a V-model lifecycle, we will
  shift to an ODD [...] methodology. Focus on time, cost, and quality."
- Correction: ODD means Organic Driven Development.
- Request: hosted minutes were 90% used, CI must be optimized, and a green CI
  status must not be required before LIVE.
- The six-job run took 79 job minutes on `4fa635f`. The commissioned C31 delivery
  campaign still names those six jobs. It is finished, so its check is unchanged.
