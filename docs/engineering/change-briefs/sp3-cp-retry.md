# CP-SCALE observation retry boundaries

Risk L. At a9aee50, isolate decisions about serial readiness, forwarding and
registered spanning-tree reads from individual observations. Preserve current
history, refusal reasons, wait budgets and exceptions. This is offline work.
Exclude deployment, permissions, mutation, executor internals, product tools,
catalogs and historical evidence.

## Specs

1. Keep fixed IP pings separate from probes bound to selected endpoints.
   Exercise both directions and generated sequences. A fixed target stops
   on fresh reachability. A site additionally requires the exact source,
   destination and unique provenance for its final verdict. A selected probe
   retries only an observed reachability mismatch. Preserve all probe and
   ping objects in order, including failures without a ping.
2. Preserve one initial forwarding read and up to four total by default,
   five seconds between attempts. Poll complete serial snapshots at most
   ten times by default, two seconds apart, and keep the last one. Test
   limits, ordering, readiness and exceptions without real delays.
3. Preserve STP refusal precedence. Retry a qualified pager failure at most
   once, with confirmed terminal safety and identity. Retain each execution
   separately and never reinterpret an uncertain outcome as permission.
   Use the existing combined-fault and history controls and extend the
   decision boundary where necessary.
4. Share pure verification decisions inward. Remove the observation import
   of the forwarding stage from the boundary exceptions. Check the stage,
   observation, history and public surface without broadening any allowlist.

## Tasks

- [x] Characterize acquisition, refusal and timing at the base (1–3).
- [x] Separate rules and bounded reads in the proposed increment (1–4).
- [x] Verify parity, boundaries, Ruff, documentation and patch scope (1–4).

## Log

The architecture brief requests separation of retry decisions from reads.
A previous increment (831f8a5) already limits the STP decision to the first
incomplete execution. Keep those controls. The fixed ping loop historically
rechecks unverified reads inside its budget. Its policy cannot be applied to
selected endpoints. Unknown effects never grant a new mutation.

The observation module has 18 pre-existing Ruff findings and needs formatting.
The forwarding stage also has legacy lint debt. Limit mechanical repairs to
the files involved. The delivery checkout owns independent review and the
full delivery gate.

At the base, 36 acquisition and STP controls passed. Removing the single
forwarding-stage exception then failed only the boundary rule that checks
inward imports. The candidate imports the two fixed-target verdicts from
domain in both users. The existing selected-probe mismatch rule still owns
the decision for a bound endpoint. The adapter decodes the registered IOS
facts and the domain orders the STP refusals. There is one ordered window
for forwarding. Serial polls retain only the last complete round of devices.

The original and candidate functions were compared offline on 3,584 STP
inputs, 6,144 fixed-target histories, 1,536 selected endpoint histories
and 1,536 serial histories. Results, reads, recorded evidence and applicable
pauses agreed. The proposed controls generate histories on both Router0
directions and exercise failure to resolve, uncertain probes, exceptions,
budget exhaustion and incomplete serial output.

A diagnostic Ruff C901 measurement reduced site observation complexity
from 9 to 5, core from 4 to 2 and user forwarding from 5 to 3. The shared
window scores 3. The STP adapter went from 7 to 2 and the ordered domain
rule scores 6. After mandatory formatting, an AST comparison found the
other 38 observation functions and three stage functions unchanged apart
from docstrings and the equivalent UTC alias.

Ruff and the configured mypy scope passed, as did the new domain file
checked directly. An additional mypy check of the legacy observation
adapter and forwarding stage found 14 existing errors, down from 15 at
the base. The site history now accepts both supported observation types.
Remaining optional manifest and tuple annotations, evidence protocols,
and DHCP or STP object typing are outside this extraction.

The candidate passed 829 offline CP-SCALE, run-history and module-boundary
tests and 167 separate service-tool, MCP client and classic transport tests
on Linux. No new LIVE observation, capability or release claim follows.
