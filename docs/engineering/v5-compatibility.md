# V5 replacement inventory

Risk M for this offline comparison within the [deployment contract](change-briefs/agent-deployment.md).
Compare tracked declarations, callers, advertised schemas and pure renderers.
Reject unmapped helpers and UI functions. Never dispatch, evaluate a snippet,
inspect installed modules or infer behavioral equivalence from a name.

## Reproduce the inventory

Run from the repository root in its editable environment.

```sh
.venv/bin/python -m scripts.v5_inventory
.venv/bin/python -m pytest -q tests/test_v5_inventory.py
```

Standard output is one JSON document. The script uses the enterprise
`register_tools` default and both `create_server` modes with an inert backend.
It calls only `list_tools`. The separate developer surface, mail host, resources,
CP-LIVE runners and installed artifacts fall outside this comparison.

- `tools` contains the union keyed by name, both descriptions and complete
  advertised input and output schemas. A missing side and its equality flags
  are null. Equality includes titles, defaults and required fields.
  `related_agent_tools` lists narrower operations for investigation.
- `counts` and `read_only` come from the current composition. At 704594ad
  enterprise advertised 64 tools, observation 3 and opt-in 31 including those
  three. Of 92 distinct names, 61 were enterprise-only and 28 agent-only.
- `topology_examples` compares the enterprise Python display formatter with
  the typed agent renderer. Empty and ordinary addressed-device examples
  match. Synthetic name `R|1` splits the legacy wire record into different
  fields. This tests display behavior without asserting PT accepts that name.
- `legacy` lists six global helpers, 18 other engine functions and 59 webview
  functions including local helpers. Locations are one-based lines in
  `EXTENSION/script-engine/main.js` and `EXTENSION/webview/interface.js`.
  The scanner covers current named declarations and assignments. Anonymous
  callbacks belong to their enclosing operation. HTML bindings, shortcuts,
  generated calls and 11 Quick Build inputs are separate. Review changes
  to syntax, callback bodies or dynamic references manually. Vendored
  Bootstrap is outside the Control Center operation set.

## MCP and helper boundaries

Only `pt_query_topology` matched both schemas at the base. Compare fresh
populated device, port, address and link inventories before acceptance.
`pt_add_device` adds `allow_existing`. `pt_add_link` preserves inputs.
Both switch from text to structured results. Compare refusal, submission,
receipt and independent verification separately. Pair verification does
not identify the cable. No write was invoked for comparison.

Helper caller lists include conditional script generation in
`generation_tools.py`, project export and clipboard preparation through
`project_tools.py`, and classic deployment in `deployment_tools.py`.
They describe public paths to generated calls, not runtime traces.
The enterprise topology tools directly reference external `addDevice`
and `addLink`, distinct from the tracked logical workspace helpers.
Batch module installation uses the device API and external type table.
The single module path calls the global helper.

| Helper | Candidate boundary and remaining observation |
| --- | --- |
| lwAddDevice | Compare owned identity, model and location. A returned name cannot authorize fallback creation. |
| lwAddLink | Check both chosen ports and the actual cable. Reject unknown types instead of defaulting to auto. |
| addModule | Require owned stock hardware, proven vacant compatible slot, explicit power-cycle approval and module, power and port readback. No batch equivalence. |
| configurePcIp | Check exact interface, mask, gateway, DNS and lease separately. Avoid silent port fallback. |
| configurePcIpv6 | Missing SLAAC operation. Require observed RA and resulting address. |
| swapLaptopToWireless | No automatic NIC removal or replacement. Association and power restoration remain unqualified. |

## Control Center and exclusions

`legacy_only` identifies implementation details. `unsupported` denotes a
missing operation. `partial` only identifies a candidate and required check.
`prohibited` excludes behavior from the replacement. Keep any status panel
local and read-only. Do not expose tokens, bootstrap copies, raw editor or
history execution, generic IOS blocks, arbitrary file or HTTP execution,
automatic retries, legacy fallback or uncontrolled hardware changes.

The editor drops comments and blank lines and adds missing semicolons.
Quick Build queues device, link, IOS and IPv4 calls. A queue count proves
neither application nor forwarding. Its eight templates and five routing
choices are inputs. The floating option is read but unused. Static route
acceptance cannot replace DHCP pool configuration, dynamic routing,
configuration persistence or reachability checks. The model table applies
the catalog and category lookup to the six selector models plus PC, server
and cloud. All nine resolve at the base. Each model still needs independent
creation, port, addressing and cleanup observations where applicable.

The engine dependency list in `EXTENSION/script-engine/README.md`
identifies six untracked PTBuilder files. The installed binary, external
globals, type tables, script runner, window host and storage bindings
cannot be reconstructed or qualified from these sources. Preserve the
existing default pending separate authorization, recovery and release review.
