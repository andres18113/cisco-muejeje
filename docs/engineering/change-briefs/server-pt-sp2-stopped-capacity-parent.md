# Sealed stopped SP-2 capacity parent

Risk L. Start from clean `2609e5347163c6a5d5fc0ae39fc1bed52a51c84a` in
`/tmp/cisco-sp2-e13-stopped-parent-2609e53`, branch `fix/sp2-stopped-parent`.
The E13 capture contains a settled stopped qualification, a refused managed
retirement and two later zero censuses from the operator. Future capacity
authority needs those facts and their distinct meanings preserved.

| Requirement | Acceptance evidence |
| --- | --- |
| Verify the fixed, contained E13 JSON manifest and its 45 members against a caller-supplied reviewed digest. | Check exact inventory and original hashes, reject redirects, malformed catalogs, added or missing members, oversized and changed bytes. Verify the real private archive in place. |
| Bind the stopped result to the admitted attempt and native qualification evidence. | A complete offline control passes. Changed phase, source, qualification, retirement refusal or a claim of successful cleanup fails even with a matching newly computed fixture seal. |
| Verify independent, ordered Windows/WMI zero censuses after the refusal. | Missing, positive, unbound, duplicate-time or dirty observations fail closed. The original launcher refusal remains part of the proof. |

The persistence verifier uses the fixed ignored archive path and takes the
reviewed manifest digest from its caller. It reads bounded regular files and
correlates the evidence needed for this stopped attempt. The pinned manifest
binds the native index and the other original artifacts by hash. The archive keeps the
original open-episode hold. The later operator observations establish process
absence, while restoration and maintained retirement remain unverified.
Campaign registration, policy pins, charter, CLI wiring, native runs and
publication of raw evidence are outside this increment.

The integration boundary is the read-only verifier over a filesystem fixture
and the actual sealed local archive. Linux offline verification exercises the
same parser and semantics. An exact-commit quality gate checks delivery bytes.
Windows process behavior is outside scope because the verifier reads captured
evidence and has no process-control boundary.

The private in-place audit verified 45 original members, a stopped result
charged at 80 operations, both measurements unrun, retirement exit 2 and two
later native zero censuses. Fixture tests also exercise mismatched seals,
redirected byte-identical files, a resealed previous close and a resealed
contradiction of the qualification, retirement or operator evidence.
