# SP-3C access forwarding at the dispatch boundary

Risk L. Base `3bee25e41b8fed552491cce0b31563002ed422d1` on
`feature/server-pt-sp3-mail`. Limit this change to admission of a read on
the neutral access observer and its tests. Exclude bridge protocol changes,
configuration writes, other observers, campaign budgets, LIVE execution,
recovery, prior evidence and promotion of any service.

## Specs

1. Keep the existing absolute wall deadlines, simulation progress limits,
   sample, episode and parent call bounds. A fresh STP sample needs room for
   four ordinary calls (prompt, command, output, attribution). Reserve 250 ms
   per call for admission only. Check every nested call including pagination,
   auxiliary reads and extension clocks against its remaining allowance.
   Never round a timeout up. Verify a deterministic sweep at both sides of
   each threshold, with delays inserted at every stage. Preserve the first
   read when a caller explicitly supplies a shorter invocation than both a
   second and the group window and offers no extension. That read keeps the
   caller's own hard cap. This exception never applies to a window's tail.
2. A refused local dispatch consumes zero channel calls. Keep a partial read
   incomplete and attribute each sample and clock to its own phase. A spent
   window cannot open a late auxiliary read. A channel refusal still latches
   across samples and invocations. Never replay an uncertain command. Verify
   counts, retained history, reasons, and absence of any later call following
   an ambiguous outcome, whether the transport raises or returns no body.
   Count an injected auxiliary in the same episode as the native clock.
3. Preserve the earned extension only under the existing evidence and clock
   rules. A tail with no room for another sample may close the window without
   producing a new observation. A later incomplete or contradictory read
   inside the window must deny the extension. Admit only timely, complete,
   uniquely attributed forwarding on all requested ports. Verify a slow
   learning clock through the real IOS executor, plus withdrawal, terminal
   faults and an overrun. Compare existing access, pagination and other
   configuration observer tests before and after the change.

4. Follow-up at `9ac7a958019fe4c79e1ce6a11b359f989b455c7c`, risk L.
   The access observer must reserve at least the duration of the latest
   timely, complete and attributed STP cycle in this episode, when its
   actual channel calls supply that evidence. Retain the ordinary floor.
   Check an observed ordinary cycle's remaining cost before another show
   after a slow prompt. Apply both rules through the extension. A tail
   too small for a fresh sample cannot create a partial terminal exchange
   or contradict previous evidence. Keep the existing incomplete-read
   refusal, wall and protocol bounds, caller protections and sticky stops.
   Exercise the measured FILE timing sequence, the earlier HTTP control,
   both sides of the learned threshold, clock progress and a slow prompt.

5. Follow-up at `f7834a9`, risk L. The independent review identified a
   1.530 s tail after ordinary FILE cycles of 1.632 s and 1.516 s. Keep
   the largest complete four-call duration and command tail in this
   episode. Never turn a longer opening dialog or paged output into a
   permanent floor. A wakeup 1 ms early when closing a short tail may
   spend the remaining time once. A stalled clock or second early wakeup
   still refuses an extension. Keep every original deadline, authorization,
   evidence requirement and call cap. Exercise both faults and the refusal
   with generated clock costs before changing the decisions.

6. Follow-up at `79f597b`, risk L for evidence and retry semantics.
   Preserve the receiver-continuity rule R-A1 and the S2 prohibition on
   replay after an uncorrelated answer. Over the real registered STP
   JavaScript, distinguish a correlated guard refusal before command
   entry from a missing answer after possible entry. Hold the receiver
   identity and first-call duration constant. Accept a later complete
   sample only in the former case. In the latter require the original
   unanswered sample, a stopped channel, no later dispatch and no
   acceptance, including when the simulator alone knows the command did
   not run. Check the ledger facts in both cases. No runtime, grant,
   transport, time budget, operator or LIVE changes.

## Tasks

- S6. Trace R-A1 against S2, exercise the real submission guard and
  compare the two receiver-preserving outcomes (`45b51630`).

- S5. Reproduce variable FILE costs and early wakeups, bound the wait
  and verify episode-local admission (`0255305d`, `6fdae049`).

- S1–S3. Reproduce the short grant with a deterministic terminal. `8878fd35`.
- S1–S3. Cover injected readers, unresolved dispatches and both limits. `0609486b`.
- S1–S3. Enforce admission in the access observer. `f029cb02`.
- S4. Reproduce a cycle whose observed cost exceeds the floor. `9b1fc4ff`.
- S4. Reserve the measured cycle and its ordinary command tail. `d95a08d6`.

## Log

- The request followed the E9 timing trace on the base commit. The sanitized
  sequence places the final preparation at 0.6638526 s of remaining time and
  the last request at 0.001474 s. Its HTTP queue accepted the request without
  an observed result or confirmed handoff. No execution or forwarding follows
  from those facts. The last script's role is inferred from the prior rounds.
- Across the fifteen complete four-call cycles in positions 14–73, elapsed
  time from the first dispatch to the final outcome was 0.688–0.800 s. The
  largest adjacent dispatch gap inside the cycles, including positions
  74–77, was 0.236 s. A quarter second per call gives a one-second admission
  allowance for the ordinary path. These values guide a conservative local
  decision. They cannot predict a slow response or cancel work in flight.
- The caller's sample window is 30 s. Its existing qualified learning budget
  is 20 simulated seconds under a 45 s wall cap. Learning alone establishes
  neither an eligible group nor an observed transition. Offline verification
  cannot establish a Packet Tracer outcome.
- The recovered tests reproduced the 1.474 ms grant on the base. The
  initial run had 23 failures and 12 passing controls. The affected
  baseline had 309 passes. Adding uncorrelated results and injected clocks
  gave 38 failures and 12 passing controls. The ledger can return `None`
  after a transport exception, and the earlier extension calculation did
  not debit an injected window clock. Both require explicit accounting.
- Existing caller caps of 30, 300 and 500 ms exercise nested deadlines
  and optional clocks. They are retained, including the original product
  gate tests. Trunk and routed observers retain their own dispatch rules.
- A stalled terminal previously described a final failed read as both
  late and out of calls. At the new floor its last poll stops at 11 of
  16 calls, near 29.89 s, after six exhausted samples and 107 total calls.
  Keep that workload and separately exercise both limits together with
  two 16-call samples consuming exactly 15.5 s. A second regression
  reproduced three incomplete extension reads incorrectly classified as
  network measurements when the episode ran out of calls.
- On Linux with the clone's Python 3.12.3, a dummy bridge token and
  simulated terminals, 88 focused tests passed. The 531 affected tests
  cover the access and configuration runtime, native pagination, extension
  clocks, trunk, routed and DHCP readiness, public gate and admission
  evidence. The slow-learning control preserves 16 four-call samples
  and opens the extension clock at the original 30 s boundary. It grants
  forwarding only after a complete, attributed extension sample.
- Self-review covers the changed files. Independent review, a Windows
  run and any Packet Tracer observation remain separate. The diagnostic
  operation limit and recovery reserves remain unchanged.
- The sanitized FILE E29-35 ledger at the original base has ten complete
  ordinary reads after an eight-call opening, then only 1.292 s before
  request 127. The last complete cycle consumed about 1.52 s. Preparation
  took 807 ms and the next request 203 ms. Request 129 had 233 ms left,
  with acceptance unknown and no result. The quarter-second floor alone
  avoids request 129 but still starts that last partial exchange. No FILE
  state or outcome can be established by a synthetic replay.
- The first S4 run had five failures and 61 passing controls. The prior
  code opened a three-call partial read after the eleven complete reads.
  The deterministic FILE model uses the recorded elapsed times to within
  1 ms. Its opening dialog and individual call costs are synthetic. It
  retains six listening and five learning samples, four uniquely matched
  ports each, then spends two extension clocks and four IOS calls after
  the original 30 s boundary. Total cost is 54 calls. The synthetic HTTP
  control still reaches its extension after 64 calls.
- The reservation uses wall time from the first actual dispatch to the
  end of the last timely, authoritative cycle. A four-call cycle also
  measures the time from the second dispatch through attribution. An
  incomplete, stalled or non-monotonic clock trace supplies no new
  estimate. A larger future delay can still exhaust the window. No
  measurement implies simulation progress or permission to retry.
- At 3 s per call the listening control used 100 s and then had only 10 s
  left for a measured 12 s cycle. It reports insufficient dispatch time.
  At 1 s or 1.25 s per call the same workload reaches the actual 110 s
  wall boundary. The three cases refuse forwarding. Additional red
  controls covered an exact wall boundary and a stopped clock. All 144
  focused checks passed after correction. The observed HTTP and FILE
  histories remain unchanged.
### S5 review and integrated verification

The maintainer branch integrates the first three controls as `8878fd3`,
`0609486` and `f029cb0`, and S4 as `9b1fc4f` and `d95a08d`.
The source commits above identify the delegated checkout. Claude Opus
5.6 High reviewed the implementation at `f7834a9` through Agents Muejeje
(job `718ff86f-5e20-47e0-a982-44c610ce5494`). It found no blocking
authorization defect and suggested the two timing controls in S5.
Four new cases failed on the prior implementation. The variable-cost
case recorded a third window sample with three calls before it stopped.
The corrected observer reserved the longer ordinary query and preserved
the timely learning rows until the original deadline. A second early
wake could not open an extension. All 75 focused tests and 766 affected
tests passed on Linux. Synthetic timings establish the decision rule.
Performance on a later Windows run needs its own observation.

### S6 receiver continuity and command uncertainty

The [22 September execution contract](server-pt-goal-foundations.md#2026-09-22-execution-contract-repair-and-scalable-http-by-ip-profile-after-7736546-risk-l)
requires recovery from a failed product read with an unchanged receiver
in R-A1. Its R-A1 verification row names
`test_a_failed_read_sample_with_an_unchanged_receiver_is_still_accepted`.
Its per-dispatch observation establishes receiver identity. The answer to
an IOS submission is a separate fact. S2 requires a stop if it is missing.
The earlier positive control used a missing answer for both facts. It
discarded the first response by simulating a billion seconds of latency.
The local clock spent the 10-second timeout on the STP submission after
the prompt. The receiver stayed bound and no fire-and-forget send was
pending. Neither observation settles a waited submission.

On `3bee25e` the original test passed with 32 counted calls and a later
complete sample. On `79f597b` the same test failed its acceptance assertion
after 21 calls. The ledger records missing bodies as acceptance unknown
and result not observed. No FILE timeout disposition proves non-execution.
Tests in `150e522` keep the original missing-answer simulation as a
negative control. Node runs the generated submission against a stub
terminal. The stub records every command independently of the JS reply.
The process identity, budget and first submission's 10-second elapsed
time are the same in all three cases.

- With the reply delivered, the script reports `IOS terminal unavailable`
  before calling `enterCommand`. The ledger records the accepted script
  and its correlated answer. The first sample has no rows. A fresh
  sample calls `enterCommand` exactly once and returns three rows.
  The attempt is accepted after 32 calls and 32 receiver checks.
- With the reply lost, the script may have refused the command or entered
  `show spanning-tree` once. In both cases the caller sees `None`. Call 21
  is the last one. The sole sample remains incomplete with
  `channel_refused:no_response`, the product status is partial and HTTP
  acceptance is false. Receiver identity cannot resolve this uncertainty.

On Linux the new controls passed 3/3 at `79f597b` with the design note
applied. At `3bee25e` the correlated case passed and both lost-answer
cases failed because the ledger showed later work through owned release.
All 456 tests in the cold HTTP, access forwarding and sample phase suites
passed locally. Ruff check and format passed for the changed test.
These observations cover the offline harness. Production code and the
E29 and W2 decisions are unchanged.
