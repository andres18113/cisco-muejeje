# V5 replacement inventory

V5 remains the default under the [deployment contract](change-briefs/agent-deployment.md).
The offline comparison (risk M) covers tracked declarations, callers,
advertised schemas and pure renderers. Reject unmapped helpers and UI
functions. Keep the comparison free of dispatch, snippet execution and
installed-module inspection. Separate native trials below cover specific
exports only. The fixed CP-SCALE plan also has a separate native run.
Comparative native latency and general replacement remain open.

## Fixed CP-SCALE deployment at 6e9beb83

The [full deployment record](change-briefs/agent-deployment.md#native-full-deployment-and-read-only-reload-at-6e9beb83)
covers a one-trial On Demand module built by `scripts.build_closed_agent`.
The approved controller starts from an empty disposable project, saves
once, then opens a copy in a fresh process for readback. An imported
module alone cannot authorize deployment. The interactive agent and the
historical coverage figures below retain their original scope.

- The fixed plan created all 314 devices, including the 123 outside the
  earlier fixture. All 219 cables matched. Each of the three 2811 routers
  exposed four serial ports after NM-4A/S installation. All six connected
  endpoints were up/up. All three routers learned RIP transit routes.
- Of 445 configuration actions, 428 were accepted. Direct and startup
  evidence fully matched 374 distinct actions. The 17 AccessPoint-PT
  management addresses remain reservations. The bridge model does not
  expose the required host IPv4 operation.
- The running project had zero registrations. After reload all 107
  data clients and all 69 phones had unique in-pool addresses. All 69
  phones registered with the expected Vlan1 identity and matching Vlan20
  address. The Switch port carries the cable. Calls, wireless association
  and end-to-end forwarding remain untested.

For offline review, use the exact checkout that produced the tested
build. Pass two separate flat directories of sealed JSON copies.

```sh
.venv/bin/python -m scripts.closed_audit --profile full --trial "$TRIAL" --deploy "$DEPLOY_COPY" --reopen "$REOPEN_COPY"
```

Exit 1 in this trial preserves the deployment registration failures and
differences across sessions. Check the role-specific registration
summary and separate evidence alongside that verdict. The offline
audit cannot establish file identity, process exit or inventory
restoration. Check those independently.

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
- At `fe75aed6`, `counts` reports 64 enterprise tools and 32 opt-in agent
  tools, including the three in `read_only`. The union has 92 names. Of
  these, 60 are enterprise-only, 28 agent-only and four shared.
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

Both input and output schemas match for `pt_query_topology` and
`pt_list_modules`. The latter also returns the same catalog results for
the tested filters. Compare fresh device, port, address and link inventories
before accepting topology equivalence.
`pt_add_device` adds `allow_existing`. `pt_add_link` preserves inputs.
Both switch from text to structured results. Compare refusal, submission,
receipt and independent verification separately. Pair verification does
not identify the cable. No write was invoked for comparison.

Helper caller lists include conditional script generation in
`generation_tools.py`, project export and clipboard preparation through
`project_tools.py`, and classic deployment in `deployment_tools.py`.
They identify where public operations can generate calls. Actual execution
requires independent evidence.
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

## Native observations by export

The operator recorded these isolated imports on Windows Packet Tracer
`9.0.1.0858`. Each source revision produced a separate export. The short
export identifiers locate the records only. Use the full trusted digest for
installation. Receipt counts include reads.

| Source | Export | Import PID | Receipts | Observed scope |
| --- | --- | --- | --- | --- |
| `771de0bf` | `a95345f3` | 15952 | 34 | Owned 2911, HWIC-2T requested at `0/0`, restored power and two new serial ports |
| `771de0bf` | `a95345f3` | 9024 | 33 | Independent repeat of the same power and serial port checks |
| `d53c829f` | `f17f245a` | 44952 | 29/29 | 2811 type 0 with 3 ports, 3560-24PS type 16 with 27 ports, PC-PT type 8, link and IPv4 readback |
| `85960bd7` | `bd99fcfd` | 23616 | 9/9 | 3650-24PS type 16 with 29 ports |
| `85960bd7` | `bd99fcfd` | 23576 | 9/9 | 7960 type 12 with PC, Switch and Vlan1, one create and no cables |

The phone trial used the same archived export and the host at `78c123cf`.
The global inventory had one phone and no power distribution device.
The requested position was (480, 120) and the observation was (454, 100).
The compatibility report records the mismatch separately from creation.

For each listed import, both observers recorded Packet Tracer exit code
zero. The helper exited zero and the 60-second follow-up found no associated
crash. The 2911 checks observed the addition of `Serial0/0/0` and
`Serial0/0/1`. Card identity and placement remain unobservable. The 3650
trial used an explicit native type. The integrated agent mapping resolves
both `3650` and `3650-24PS` to `3650-24PS` type 16. The public alias test
at `fe75aed6` ran offline. These trials do not qualify a combined build.

In separate panel tests on `fe75aed6` and `78c123cf`, the engine reached
ready and recorded `CREATE` with the existing permissions. The latter
import of `4d459208` failed during method lookup or creation
before an ID or HTML assignment was observed. Neither trial showed a
usable window. Both exited cleanly without processing requests.

The next experiment at `cced3878` packaged a separate Custom Interface.
Cisco exported `d8e0c315` in PID 49228. PID 41476 imported it while
stopped and listed exactly `main.js` and `Interface0.htm` in their
respective tabs. Both independent editor exports matched the staged files
after CRLF normalization. The local `this-sm:Interface0.htm` URL still
produced `CREATE` without a visible view. No reads or writes followed.
Both processes exited zero with restored inventory, stable custody and no
fault at 60 seconds. Keep the panel experimental.

## Native panel readback at a921a4c1

Packet Tracer 9.0.1.0858 exported the On Demand resource build
`d8360b62f8` in a private Windows desktop. The SHA-256 of the local
`.pts` was
`382240aa894c70f5076e486ee41bcb17133a8384493c2cccc2cb94f31afc30c6`.
Another process imported it stopped. Both editor exports matched
`main.js` and `Interface0.htm` after CRLF normalization. This isolated
trial used all eleven privileges. It establishes neither the minimum set
nor approval to distribute a privileged module.

One launch on a blank workspace produced a visible **Ready** panel.
Two samples before the reads showed zero results. The controller sent
`hello` and `topology.observe` once each. Two later samples showed both
completed in order, the expected version and build prefix, and zero
devices, links and ports. No change or approval was requested. The
observations came from the mailbox controller. The resource server
rejects `--operations`, including the plan tool on that surface.

Stopping closed the view. Both processes and their helpers exited zero,
the seven prior registrations were restored and the follow-up found no
associated fault over 68 seconds per process. A PowerShell precedence
error weakened the local stop check for 64-bit sequence values.
Independent comparison of the saved engine identity, stopped heartbeat,
sequence 2 and both receipt hashes after exit confirmed the result.
The local check was corrected for future trials. Keep V5 as the default.

## What a CP-SCALE comparison covers

A complete synthetic stage contains 314 planned devices and 219 cables.
A preview of the historical inventory shape also includes five managed
power devices and 112 one-ended signals, giving 319 devices and 331 link
records. A signal occupies a port. Its presence says nothing about
association. Validate unique names, port bindings and both cable ends
before using these totals. Preserve unknown integral device types for
observation. Compare numeric types only for exact qualified pairs.
The write guards have separate limits.

`pt_agent_reconcile_plan` reports `verified=false` even on `MATCH`.
Its `scope` counts supplied configuration actions. At the final stage,
132 endpoint actions can be compared after a complete address sweep.
The six serial interfaces and nine router subinterfaces can each
contribute an IPv4 address and mask when reported for that exact device
and interface. If no addresses are available on those interfaces, 313
of 445 actions remain unexamined. With all six serial addresses the gap
falls to 307 and with all fifteen addresses it falls to 298. Other
topologies can also include switch virtual interfaces. Physical drift
can end the comparison earlier.
A contradiction counts as a comparison. The legacy `other_actions`
field still counts all non-endpoint actions.

Separate reads can observe different instants. Cable medium and serial
clock direction, installed cards, placement, 802.1Q encapsulation,
wireless association and power delivery remain outside this comparison.
The 217 control-plane actions and 153 voice actions are separate plans.
Neither synthetic matches nor the empty-workspace trial qualify a
314-device deployment.

A fresh store lacks the PoE evidence required by the production compiler.
In an isolated offline check, `restore_cp_scale_poe` verified the archived
3560-24PS and 3650-24PS measurements and the promotion record. With those
two stable snapshots the production adapter composed all eight stages.
The 314 device labels and models and the 219 pairs of cable ends matched
the two recorded December workspace inventories. The historical reader
deduplicated port names. The archive lacks numeric device types, positions
and interface addresses. These historical inputs cannot prove current
delivery of power to the 69 phones or substitute for a fresh agent read.

## CP-SCALE prerequisites at fe75aed6

Run `.venv/bin/python -m tests.agent_deviceplan` with Node available.
The synthetic fixture stops at the creation boundary before any native
effect. It counts each link once by the models at its two ends.

| Check | Offline result | Remaining requirement |
| --- | --- | --- |
| Stock creation | 191 of 314 devices reach entry | 104 PC-PT, 69 phones, 11 3560-24PS, 3 3650-24PS, 3 2811 and 1 2960-24TT still require a full deployment together. |
| Link prerequisites | Both models admitted for 191 of 219 pairs | Verify free ports, cable, both peers and operation on the intended build. The other 28 pairs need 17 access points, 8 printers and 3 laptops. |
| Multilayer branch | 19 links touch three 3650-24PS switches | MLS3 and MLS4 provide access, MLS7 distribution. The 19 comprise 5 infrastructure links, 12 phone links and 2 access point links. |
| Voice | 69 instances of 7960 reach the type 12 guard | One native creation produced the expected stock inventory. PoE, voice VLANs, registration and calls remain unqualified on the agent. |
| WAN | Three serial pairs pass the model check | Each 2811 needs NM-4A/S at root slot `1`, which the agent refuses. Require all four ports `Serial1/0` through `Serial1/3` even though only the first two carry links. |

The 123 blocked devices include the 28 access points, printers and laptops
above plus 95 wireless endpoints. These comprise 42 Smoke Detectors,
26 Webcams, 22 Motion Detectors, 3 Temperature Monitors and 2 Humiture
Monitors. The 2911 hardware trial
cannot qualify the 2811. The agent can select serial cable code 8106 for
catalogued free ports in simulated tests. It cannot establish DCE/DTE
orientation from endpoint order. The classic path requires fresh controller
observations at both ends or validated inheritance of unchanged bindings.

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
