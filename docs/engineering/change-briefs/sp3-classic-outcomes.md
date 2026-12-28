# Classic mutation outcomes and module power recovery

Risk L. Base `cdd007d` plus the isolated classic transport increment.
Scope includes VLAN dispatch, ACL object receipts and batch module scripts.
Excludes extension activation, native qualification, new tools and retries.

## Specs

1. Preserve VLAN order and stop at the first uncertain submission. If the
   switch submission succeeds before a router loss, retain the partial
   dispatch evidence. Every uncertain attempt must warn against replay.
   An accepted enqueue alone can never establish application.
2. A missing or malformed ACL object receipt for either operation must
   preserve uncertainty without exposing raw text. Keep the pre-dispatch
   refusals separate. Exercise HTTP and file with one selected channel.
3. If an exception interrupts a batch, attempt power restoration on each
   previously powered device even when restoring another fails. Keep the
   defensive Script Engine guard. Do not retry an insertion or turn on a
   device that started off. Test generated scripts with injected failures.
4. Keep the MCP descriptors, valid input handling and preview semantics.
   Compare the general and investigation registrations and rerun affected
   tests. No simulator observation is evidence of Packet Tracer behavior.

## Tasks

| Task | Specs | Commit |
| --- | --- | --- |
| Reproduce the partial dispatch and receipt findings | 1, 2 | `8dffb280` |
| Exercise interrupted batches and isolated cleanup | 3 | `8dffb280` |
| Correct the outcomes and run differential checks | 1–4 | `8dffb280` |

## Log

The independent review raised a lost second VLAN dispatch, an ACL object
timeout and a possible power loss during batch insertion. The single-module
extension helper is separate from this generated batch.

Both simulated channels reproduced the three findings. The first run
failed 38 controls with six passing. Four additional faults showed an
untrusted ACL result could echo arbitrary detail despite a success flag.

VLAN preserves the accepted prefix and distinguishes the first unconfirmed
target. The legacy `sent` boolean still requires all submissions. ACL
object calls retain that boolean and expose `outcome_unknown` for a lost
or inconclusive reply. Neither operation retries. Batch scripts record a
powered target before attempting shutdown and isolate each restoration
inside `finally`. The outer transport guard remains in place. A failed
restoration can still leave a device off. There is no native readback.

All 375 targeted offline checks passed, including generated Node faults
and the architecture and containment suites. Ruff and formatting passed on
the five Python paths. Mypy passed on VLAN, ACL and module tools. Relative
to the preceding classic increment both MCP descriptor lists remained
byte-identical (64 and 65 tools). Of 26 response pairs, the batch script
and its preview changed, as did the VLAN and two ACL object submission
summaries. Only the batch changed the script submitted to the bridge.
