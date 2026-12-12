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

BR1 had also lost its fresh routed observation during recovery. One counted
read with a 3 s allowance returned after 205.429 s. Windows recorded entry into
Modern Standby from its idle timer at 16:40:45 UTC and a return at 16:44:32 UTC
on 2026-12-12. The 60 s routed window refused the late result. Keep that
deadline and require fresh evidence in the next run. Use a temporary Win32
system-required request on the dedicated launcher thread, and clear it as the
launcher exits. A scratch invocation on AC power verified that Windows
accepted and cleared the request. [Microsoft Win32 sleep criteria](https://learn.microsoft.com/en-us/windows/win32/power/system-sleep-criteria)

After E11, the ordinary campaign balance was 15,306 operations and
10,756.949988 seconds, without an open episode. This admits a bounded
mixed successor. It falls below the current capacity profile's 10,800 s
stage grant even before separate lifecycle time. Preserve the ledger and its
cleanup reserve when commissioning a capacity run.

Independent review of `035a6af` reproduced record replacement by another
writer both between attempts and between a byte check and a retried replace.
It also reproduced a terminal write that overwrote bytes after the store had
reported a conflict. The follow-up starts at that clean SHA in the maintainer
checkout on `feature/server-pt-goal-foundations`. It remains risk L.

Serialize cooperating publishers at the contained record path from initial
read through retries and atomic publication. A second publisher must refuse
before reading a replacement base. Record conflicts are sticky in the owning
invocation. Subsequent stages and finalization keep observations in memory,
withhold a record citation, and cannot overwrite the conflicting path. The
operational contract covers publishers using the service store. External
processes that edit its files directly are outside the writer protocol.

A focused test forces a second independent publisher into the replacement
window. A product-path test changes the bytes during the first denied replace
and verifies that the acquisition and terminal overwrite are both withheld.
Retain the transient reader recovery and permanent-failure tests. The
superseded candidate's verification does not authorize a native attempt.

Both targeted regressions failed on the superseded code. After the
correction, 164 affected tests passed with the real Windows file-sharing
test skipped on Linux. A separate admission check also verified that a
second invocation with the same record identity cannot complete over the
first invocation's bytes.

The follow-up audit found an evidence consumer outside the direct response.
The cold HTTP acceptance envelope could reload an uncited product record by
run ID and attribute another writer's bytes to the rejected invocation.
In the increment starting at `9d22567507cbed268e59bdeae435a107adcd5e15`,
require the product's own record citation before reloading. Verify that
the durable envelope retains the refusal and contains no reloaded digest
when a record conflict withdraws that citation.
