# SP-3D offline product and transport regressions

Risk L within SP-3. Base `cdd007d`. Scope includes test composition and
client-visible contract evidence. Excludes production changes, LIVE execution,
new grants, evidence edits and extension shutdown experiments.

## Specs

1. Exercise the general MCP registration through an SDK client in memory.
   Check the service inputs, separation from the mail operator, protocol
   response and persisted product identity. Use simulated Packet Tracer ports.
2. Exercise the public mixed DHCP profile with a fresh physical deployment.
   Confirm the file binding, both relays and all eleven clients. A change
   of channel must stop before service effects. The projected manifest is
   insufficient for these checks.
3. Keep the HTTP mail configuration boundary. Verify the client sees
   state-only evidence and no credentials or traffic. A file-channel
   refusal must reach the client without configuration effects.
4. Provide one offline selection spanning the affected SP-1 through SP-4
   products, Voice, Printer, CP-SCALE, MCP and transport tests. Record any
   skips and distinguish replay, simulation and remaining LIVE obligations.

## Tasks

| Task | Specs | Commit |
| --- | --- | --- |
| Inventory earlier evidence and select the affected suites | 4 | `59660df3` |
| Close the SDK client and deployment evidence gaps | 1–3 | `59660df3`, `6ab9dfef` |
| Run the offline selection and delimit its claims | 1–4 | `304ce1b5`, `823949ed` |

## Log

The SP-3 operational handoff requests regression coverage for products that
share deployment, transport and service boundaries. Existing public product
tests call registered FastMCP handlers directly. The dedicated mail host
already exercises a client. The general host needs independent client coverage.

### Repeatable offline selection

Use the locked checkout environment (pytest supports argument files from
8.2) with Node available for the Script Engine doubles. Keep the quoted
argument file on Windows and use the checkout's Scripts interpreter there.

```sh
.venv/bin/python -m pytest -q -rs -n 3 --dist worksteal '@tests/sp3d-regressions.txt'
```

The selection exercises the SP-1 routed archive, six-client simulation and
route faults, both public SP-2 profiles and relay controls, SP-3A replay
and simulated paired configuration, SP-4 web archives and name checks,
voice registration and fresh calls, addressed printer ports, canonical
scale and cleanup, and the general and dedicated MCP surfaces. Real socket
tests and the complete delivery suite remain separate.

The new SDK client uses in-memory streams. The HTTP setup and file refusal
exercise the general registration. A simulated physical runtime and its
own port inventory exercise the registered v2 deployment path. A second
in-memory client invokes the registered services handler over the SP-2
campus simulator using the resulting reloaded manifest and default grants.
Removing either required model's evidence blocks deployment. Switching
from file to HTTP stops the mixed cohort at A7 before E5. These checks
establish neither native port observations nor delivery of a message.

### LIVE entry points and limits at the base

A public services call needs a verified deployment ID, its intent, the
exact build and the same channel. The general MCP host has no mail
dispatch authority. A prospective SP-3 run needs a reviewed supervisor
on the isolated desktop, fresh ownership and observations, and a terminal
and cleanup record. A projected fixture manifest cannot supply that ID.

| Family | Existing entry and evidence | Remaining boundary |
| --- | --- | --- |
| SP-1 | `sp1_routed_qualification.sp1_routed_product_contract`, W2, six clients. See the e5 archive. | The file operator in `service_qualification` belongs to the earlier foundations branch. |
| SP-2 | `sp2_public_qualification.sp2_public_contract`, file, 11 or 54 clients. See [E29 and E30](server-pt-sp2-capacity-successor.md). | The old operator also pins sealed E12 and E18 parents. Preserve the real post-setup inventory, relays and lease attribution. |
| SP-3A | `sp3a_fixtures.sp3a_fixture`, A1–A3. See [state readback](../../reference/server-pt/evidence/sp3a/README.md). | Use authenticated HTTP for paired setup. A sender needs separate authority. |
| SP-4 | `sp4_fixtures.sp4_fixture`, E1/E2. See [web verification](server-pt-sp4-verification.md). | The old SP-4 branch operator has spent its episodes. Name probes require file. Exclude the unsafe disabled-listener control. |
| Voice, Printer, CP-SCALE | `adapters.cli.cp_scale_live` and the [canonical repeat](server-pt-sp4-cp-scale.md). | The previous branches and grants cannot commission SP-3. The default checkpoints request input. A fresh unattended run needs an owned HTTP lab and reviewed checkpoint policy. |

The unmodified v2 physical preflight on `9.0.1.0858` refused all eight
service fixtures above before effects. Server-PT lacks verified port
inventory. W2, both SP-2 profiles, A3 and SP-4 E2 also require a 2911
without a module. The catalog measures another module state. The
[earlier scoped qualifier](server-pt-c31-commissioning.md) explains how
to observe fresh inventories and prove restoration. Its authority ends
with that campaign.

### Local Windows worker paths

On 59660df the two deployment-to-service SDK cases refused with WinError 3.
Both final content addresses would have been 276 characters on this host.
The refusal before E5 was correct. Allocate a compact independent pytest
root for this pair and shorten the simulated deployment folder. Preserve
the real manifest writer, reload and semantic comparison. The historical
operator and the deployed folder layout are unchanged.

### Recheck of the offline selection

The 39e8d34 audit added 14 selectors for aggregate status, native DHCP
admission, CP-SCALE retries, operator shutdown, recovery, routed eligibility
and receipt evidence. The new selection contained 104 entries in 97 files.
The isolated Linux run on that revision passed 2,221 and skipped 11. One
case requires Windows and ten require private SP-2 E19–E28 openings.
All 259 added checks ran. The
[mail evidence index](../../reference/server-pt/evidence/sp3c/README.md)
records the native observations separately.

### E1 on 304ce1b

[Public record and separate retirement](../../reference/server-pt/evidence/sp3d/README.md).
The original HTTP, HTTPS and DNS verification passed. Its automatic
retirement remained held. Before the separately authorized removal,
the supervisor admitted only additional ports proven by applied
subinterface configuration and fresh verified IOS readback. The
same engine turn rechecked every expected port, device, link, cable
class and Realtime mode before each removal. The backend-managed
device survived every check. This changes no catalog or manifest.

The follow-up operators must retain the complete precleanup readings
even on refusal, reject duplicates before normalization and admit no
change solely because it was observed. The same review of the
[HTTP lifecycle](sp3d-idle-results.md) guards the separate DHCP
calibration and named-server work.

### Include the dispatch and receipt controls in the repeatable selection

Risk L for evidence coverage at `42159e9c`. Keep the prior regression
selection. Include the maintained mail client, receipt, multiplicity,
authorization, named setup, DHCP and STP controls added or changed in
the SP-3 continuation. Require the collected test IDs to cover those
modules once each. Compare the selection against actual Linux and
Windows results for each source. Record unexecuted cases separately.
Exercise the additions in a fresh run. This changes only the offline
selection and its account. Historical observations, grants and service
eligibility stay unchanged.

At `42159e9c`, 31 of the 43 changed modules selected for SP-3 were
absent. The new argument file retains the original 104 selectors, adds
those 31 full modules and both independent lease evidence suites. Linux
collection reported 3,638 unique test IDs from 137 selectors in 130
files. This count is a collection check only.

At `823949edcf9e74d021d2c9709e40eff1b2b21dd0`, tree
`f6da7023bf44c3f3fb887e26c6cf720115025a97`, both fresh installations
used the lock and passed local delivery validation. Linux passed 3,625
and skipped 13. Windows passed 3,619 and skipped 19. Comparing both
JUnit reports by case yielded the same 3,638 identities. The three
Windows-only controls ran on Windows. Five POSIX checks and four
symlink cases ran on Linux. The ordinary Windows test user lacked link
creation privileges. The separate privileged checks of `9e5932a` do
not change these counts.

Both workspaces lacked the private E19–E28 openings. The original
Linux workspace at `9e5932a` passed all 46 registered verification
checks including those ten. On `823949ed`, the two interpreters
independently called the registered verification policy on the original
13 openings across those ten episodes. Both accepted every opening
twice with the same inventory digest. These direct checks do not
turn the skips into suite passes. No discovery record, service verdict
or LIVE authority follows from this replay.
