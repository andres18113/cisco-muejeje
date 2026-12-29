# SP-3C receipt timing and private worker shutdown

Risk L. Started on feature/server-pt-sp3-mail at f405d6b in the isolated
Linux successor checkout. This work changes supervision of a real recipient.
Keep the service catalog, existing claims, status and legacy A1 encoding
stable. Leave historical reservations and failed attempts untouched.

## Specs

1. A paired reader takes the two post-Save samples only after an explicit,
   one-use Save acknowledgement. It takes the final two only after the
   previous two readings and positive return and restoration. Reject early,
   repeated, stale or inconsistent acknowledgements before reading. Keep
   the reservation on any uncertain handoff. Never infer a positive receipt
   from successful cleanup.
2. Both requests in the paired private host require the live recorder and
   its matching accepted baseline through the dispatch guard. A reply must
   start from the exact sealed forward receipt. Keep other mail flows usable.
   Drain the host before supervised stop. Check for residual reservations
   again in the parent before release.
3. Propagate supervisor aborts to the private child before breaking the
   pipe. Budget a bounded release period independent of the action deadline.
   Report forced termination distinctly. Keep uncertain ownership held.
   Inspection requires the same unselected recipient cell as the click path.
4. Neither this work nor the earlier reviews authorize a LIVE attempt.
   Recheck the resulting immutable sources, including private composition,
   with independent review before a new experiment.

## Tasks

- Reproduce early reads with a real ledger and count reader calls. Inject
  bad acknowledgements on both legs and vary the mailbox across close.
- Exercise delayed cleanup and ignored cancellation in subprocesses, and
  generate selection faults. Recheck compiled Qt controls on Windows.
- Test both dispatch guards through the SDK, a late reservation after stop
  and mixed-version recovery. Retain status limits in the operator record.

## Log

Claude Opus 5.6 High reported gaps in the order of paired samples, private
dispatch admission and draining in review 795b027f-d4ec-429d-a7c3-9055643113a9.
Review 0039ba84-6784-41b0-83b5-7c8a9efabff8 identified a cleanup timeout
shorter than the child's fixed waits and a weaker preflight selection check.
Neither review established a cause for the failed A2-32 observation.

### Compatibility finding

On f405d6b the a9aee50 reader opened a pending paired ledger before it
interpreted the retrieval field. Reject older readers at transaction entry
from the first paired reservation, including through a handle opened before
that reservation. Select a separate format in the same witnessed transaction.
Keep the v1 format for unpaired and empty histories. No paired data from this
development branch has been used in a LIVE experiment. Recheck both pending
and complete histories with the original a9aee50 interpreter.

The uncorrected reader admitted both early slot 4 reads. The old store
accepted both paired histories during the v1 compatibility tests. After
the fix, 266 focused tests passed on Linux. A separate two-interpreter
test generated pending and complete ledgers with the successor code and
opened each from a9aee50. Both attempts failed closed at open and the
local files and independent witness retained their bytes and timestamps.
A forced stop just before reservation suppressed dispatch and left a
durable hold visible to a fresh reader, as required for the parent check.

The worker reproduced all five abort and selection faults before correction.
The parent now publishes cancellation before EOF, records forced termination
and allows a bounded 20 seconds for release. The receive loop checks the
signal. A missing selection pattern or existing selection refuses inspection.
Offscreen cells keep the bounded bounds reason through release. Linux
reported 356 passes and four platform skips. Both Windows C# fixtures
compiled, the five expected diagnostic outcomes returned, and the hidden-cell
check retained the first cause. These were synthetic, with no GUI effects.

### Independent recheck at e4a494c

Static review 3e19dbd1-4f14-49f6-a54c-6d275c9ba42e found no blocking
defect in the published code. It identified two untested cases. Exercise
the same cell selection predicate for inspection and actuation. Interrupt
the pipe at the observation request after device entry, then prove that a
normal child exit with no restoration evidence still reports retained
custody. Only a positive decoded release can clear it. This review did
not inspect the private composition or authorize any launch.

The additional controls passed in both Windows C# fixtures. The Linux
workspace, private worker and diagnostic selection passed 357 tests and
skipped four Windows-only checks.
