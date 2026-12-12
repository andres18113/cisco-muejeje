# SP-2 E11 Windows write-ahead persistence

Risk L. Checkout `/tmp/cisco-sp2-public-cohort-e0570ee`, branch
`fix/sp2-e11-windows-persistence`, starting at clean
`e0570ee192c116addf8d961fd2cb6eea8f309eec`.

The mixed native candidate completed six protected starts. Windows denied
the atomic replacement that would persist the seventh start intent. The
product withheld that dispatch and all dependent requests. The sealed
qualification record has SHA-256
`c6a7a604b247cdb0c0c6543a99061d7ed81fcda918a2278169003c44940cbffa`.
An independent native two-file reproduction causes the same `WinError 5`
with an open reader, then replaces successfully after the reader releases
the target. The reproduction establishes a matching mechanism. The E11
record does not identify which process held the target.

| Requirement | Acceptance |
| --- | --- |
| Tolerate a short Windows interruption while sealing a write-ahead record | A transient Windows replacement refusal retries the same fsynced temporary file and advances the record only after successful replacement. |
| Preserve write-ahead and identity on a permanent or conflicting failure | Exhaustion preserves the previous bytes and leaves no temporary file. An observed change to the target refuses further replacement. Other errors take the existing failure path. |
| Retain the first persistence failure in a completed product record | A failed advance remains visible in the terminal record even when the terminal write succeeds. A protected dispatch still requires a successful write of its own intent. |

The store owns the short retry for the existing-record atomic replacement.
Create-only publication and the application mutation gate retain their
semantics. The retry consumes at most 300 milliseconds of explicit wait and
revalidates the prior bytes before each additional replacement. It never
retries a Packet Tracer command, acquisition, or record create. Campaign
retirement and public capability changes have their own evidence and design.

Run the focused persistence regression with a substituted Windows failure
and controls for denied, changed and unrelated failures. Run the real product
path with injected intent persistence refusal to exercise containment.
Repeat the narrow reproduction with the actual filesystem and a scratch
record under the checkout-local Windows interpreter. The next governed
mixed run requires the clean delivery gate, full offline tests, exact-source CI
and independent review. The failed E11 remains immutable.

The E11 terminal sample reported DHCP mode active on all 11 PCs, six assigned
addresses and five link-local addresses. The physical tables showed three
rows in `serverPool`, three in `BR2_DATA` and zero in `BR1_DATA`. The
product withheld the dependent services, so the sample establishes no stable
end-to-end acceptance. Owned-workspace restoration was observed. The episode
closed with retirement unverified and a fresh empty process and mailbox
census. The archived close retains the retirement refusal and its digest.

The original code failed the transient replacement, retry exhaustion and
terminal persistence-error regressions. The corrected affected suite passes
227 tests. The native reproducer verified the operating-system mechanism
without Packet Tracer. Native verification of this code remains pending.
