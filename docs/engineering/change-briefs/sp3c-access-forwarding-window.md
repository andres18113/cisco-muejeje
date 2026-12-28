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
   each threshold, with delays inserted at every stage.
2. A refused local dispatch consumes zero channel calls. Keep a partial read
   incomplete and attribute each sample and clock to its own phase. A spent
   window cannot open a late auxiliary read. A channel refusal still latches
   across samples and invocations. Never replay an uncertain command. Verify
   counts, retained history, reasons, and absence of any later call following
   an ambiguous outcome.
3. Preserve the earned extension only under the existing evidence and clock
   rules. A tail with no room for another sample may close the window without
   producing a new observation. A later incomplete or contradictory read
   inside the window must deny the extension. Admit only timely, complete,
   uniquely attributed forwarding on all requested ports. Verify a slow
   learning clock through the real IOS executor, plus withdrawal, terminal
   faults and an overrun. Compare existing access, pagination and other
   configuration observer tests before and after the change.

## Tasks

- S1–S3. Reproduce the short grant with a deterministic terminal. Pending.
- S1–S3. Enforce admission in the access observer and verify the correction. Pending.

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
