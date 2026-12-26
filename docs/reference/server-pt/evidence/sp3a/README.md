# SP-3A public mail configuration

**Configuration was VERIFIED in three Windows labs** on Packet Tracer
9.0.1.0858 at commit `eb41d580ea56b60ecde2e0345751eab2baf0f3ea`,
tree `53d402d59b6b8d280f45e458eb71cdbe33c10bad`. These observations
cover one Server-PT per lab and 17 PC-PT profiles in total.

| Lab and evidence | Placement | Public direct checks | Independent readings | Configuration |
| --- | --- | ---: | --- | --- |
| [A1 first attempt](sp3a-a1-01.json) | 2 PCs in the server VLAN | 4 | Stopped before sampling | INCONCLUSIVE |
| [A1 fresh lab](sp3a-a1-02.json) | 2 PCs in the server VLAN | 4 | 2 accounts, 2 PCs, 3 gateways | VERIFIED |
| [A2](sp3a-a2-02.json) | 3 PCs per VLAN across 2 VLANs | 8 | 6 accounts, 6 PCs, 7 gateways | VERIFIED |
| [A3](sp3a-a3-02.json) | 3 PCs each at HQ, BR1 and BR2 | 11 | 9 accounts, 9 PCs, 10 gateways | VERIFIED |

The [work order](../../../../engineering/change-briefs/server-pt-sp3a.md)
remains frozen at launch. This report records T1 and T2 at the commit above
and T3 in the four linked archives. A private supplement reserved fresh
attempts ending in `-02` after A1. Every run used the same product tree.

## What the tool established

The operator deployed each fixture with the production physical adapters,
observed the deployment and supplied its manifest to the registered FastMCP
handler `pt_apply_enterprise_services`. The harness bound one authenticated
HTTP session, a guarded record store and an ephemeral environment resolver.
It used the normal public parameters, compiler, catalogs and runtimes. The
test did not exercise a separate remote MCP client or the interactive
transport picker. See [public usage](../../../../tools.md).

The SMTP and POP3 requirements both selected `state_only`. The server
checks covered both enabled flags, the run-specific domain and each
expected account. Each PC check covered the display name, username,
mail address and both server IP settings. Independent reads compared each
interface address and mask, then took two samples of the server and
client profiles, default gateways and server mailbox counts. A3 included
the routes from each branch to the server segment and the return paths
to both client segments. Route configuration does not prove mail transit.

Each completed lab had exactly one account and one client setup command per
PC. The dispatch guard covered all three bridge call forms. The plans had
no message actions and the guard saw no send, retrieval or listener
command. Both mailbox samples had zero messages per account. This covers
the operations issued by the tool. No packet capture was made.

The operator generated one ephemeral credential per account, resolved
references in process and removed the environment entries. It checked the
intent, product writes and public response against the generated values.
The independent reader never requested a password. The public record
retains its limited overall result because passwords and protocol
usability remain unverified. **Authentication is UNKNOWN.** The product
scope is configuration on this build and transport. File remains the
separate channel for qualified DHCP, native name lookup and named web
checks. SP-3B dispatch, delivery to a server mailbox and POP3 receipt
remain three separate BLOCKED claims.

## Reset and timing

Begin with an exclusive, blank real-time workspace. Reserve the last five
minutes of the 30-minute budget for cleanup. Check process, window,
reservation and inventory ownership. Remove only confirmed lab devices
in reverse order. Require two matching empty baselines in real time.
Stop the bridge and close only the owned document without saving.
Check process exit, mailbox and lock release. Hold on ambiguity.
All four attempts restored the baseline and retired their owned process.

| Attempt | Setup and deployment | Public tool | Independent reads | Reset | Launch and retirement | Total minutes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A1-01 | 0.33 | 0.30 | — | 0.18 | 1.10 | 1.91 |
| A1-02 | 0.28 | 0.24 | 0.05 | 0.14 | 1.01 | 1.73 |
| A2-02 | 0.47 | 1.16 | 0.11 | 0.32 | 1.03 | 3.10 |
| A3-02 | 0.86 | 1.72 | 0.13 | 0.41 | 1.05 | 4.18 |

Times are independently rounded. Launch and retirement include the
remaining time outside the measured workload.

The first verifier expected a change for every enable operation. POP3
was already enabled. Both reads agreed and the product recorded a
correlated, unchanged setter. The verifier stopped before independent
sampling. The new operator accepts that case only for an enable setter
with full coverage, satisfied postcondition, no error or residual change,
and the same fresh readings. The original record reproduced the refusal
offline. Ten contradictory variants stayed rejected. No production
code changed for the repeat.

## Evidence and replay

Run `.venv/bin/python -m pytest -q tests/test_sp3a_native.py`. Each
extract contains the original local file manifest and selected native
payloads. The test pins the extract, reconstructs native bytes, checks
each against the manifest and compares the evidence with the compiled
fixture. The `product_projection` is a sanitized selection of the public
response and durable record. The full records, raw operator diagnostics
and local filesystem paths stay private. The product digest in each
completed lab was checked against the original record. A digest checks
consistency only. The replay does not launch Packet Tracer.
