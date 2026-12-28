# SP-3D regression observations

## E1 web and DNS

[SP3D-E1-34](e1-34.json) verified the routed SP-4 E1 fixture on Windows
at `304ce1b` with Packet Tracer `9.0.1.0858`. The official MCP
`ClientSession` called the registered `pt_apply_enterprise_services`
once in memory. The product used FILE for Packet Tracer. The isolated
workspace contained eight managed devices and seven links, plus one
portless Power Distribution Device supplied by the simulator.

| Observation | Result |
| --- | --- |
| Configuration | PARTIAL. Of 19 checks, 11 verified, 6 remained partial and 2 were skipped. |
| Services | VERIFIED. Two HTTP, two HTTPS and one DNS service passed direct readback, behavioral and usability checks. All 36 checks verified. |
| Public record | One completed record matched the SDK response, published source, measured manifest and E1 contract. Of 206 transport operations, 202 were correlated and 4 did not require correlation. |
| Initial retirement | HELD before any removal. The first precleanup comparison reported port drift. |
| Separate inspection | Two matching pairs of physical and targeted reads confirmed exactly two additional router subinterfaces. The original configuration applied both and verified their addresses and administrative state with fresh IOS evidence. |
| Separate retirement | VERIFIED. Eight acknowledged removals in reverse order, eight matching residual inventories, two empty managed inventories, native exit 0 and no helpers. The private desktop disappeared and the supervisor released the claim. |

The two subinterfaces were present at reinspection. The initial refusal
did not retain both raw precleanup readings, so those later observations
cannot reconstruct every input to the earlier comparison. The first
order recorded 64 Realtime confirmations around physical work. There
was no continuous observation of Realtime during the service call.
The separate retirement recorded 30 of 30.

Each order had its own operator inventory, tests on both systems and
independent Claude Opus 5.6 High review through Agents Muejeje. The
evidence digest in each row is SHA-256 of a compact, key-sorted JSON map
from private artifact filename to SHA-256 of its exact bytes. These
digests allow a custodian with the original files to verify integrity.
The public extract omits the host, raw commands, authorization and session
records. All three orders are spent.

This measures one fixture. It grants no permission to run the
[other regression profiles](../../../../engineering/change-briefs/sp3d-regressions.md)
or operate a first-party extension.
