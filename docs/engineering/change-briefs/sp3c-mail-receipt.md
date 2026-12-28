# SP-3C.3 complete mailbox comparison

Base `cdd007d80fe22d3936a0528316f9f299944f10e7` on
`feature/server-pt-sp3-mail`. Risk L for evidence. Offline comparison of
synthetic observations only. Excludes acquisition, authorization, dispatch,
fetch, persistence, cleanup, changes to plan identity or dependencies and
any catalog or LIVE claim.

## Specs

1. Derive each expected four-field envelope from an operation and the
   selected clients. Reject reused markers or operation IDs, account or
   setup drift and two destination PCs competing for one server inbox.
   Test repeated pairs with fresh identities and a shared-address decoy.
2. Compare complete joint censuses before sending, at delivery, immediately
   before retrieval, after retrieval and after closing. Pin the scope and
   independent challenges. Preserve unrelated messages including equal
   copies. Withhold the whole match on a stale marker, changed multiplicity,
   substituted field, missing box, inconsistent total or truncation.
   Generate orderings and faults at each phase. Exchanging fields between
   copies must break the match even when each column retains its counts.
3. Exercise real compiled rings, fan-in, fan-out and disjoint pairs at 20
   and 200 PCs. Respect the 100-message per-box bound even when more sends
   compile. Measure offline workloads separately from native qualification.

## Tasks

- Add the domain comparison and generated offline controls (1–3, complete).
- Challenge association of fields within one inbox at each phase after
  dispatch (2). Require rejection of the entire affected group.

## Log

The mission requires exact receipt for authorized pairs. The synthetic
P0-C study established that individual matches can hide inconsistent
snapshots. Discovery 27 measured one fresh copy around one Receive, with
a second PC reading after release. The comparison extends the synthetic
case to complete counted snapshots. It assumes trusted input from one
owned lab and independently checked effects. It cannot establish those
preconditions, grant a fetch or settle an uncertain operation.

The compared cohort covers the declared client PCs and their server
accounts. A target server inbox must start empty because a fetch could
drain other mail. An existing PC message is admissible only when unrelated
to every planned marker and preserved in every subsequent observation.
A shared account has one intended physical consumer per observed batch.
The pure comparison returns no operation IDs for a partial match. It
never records message content or creates authority for an observation.

The initial test could not import the missing comparison. Further faults
reproduced a substituted profile with the same names and addresses and
a missing scope exception. The fix binds the complete configured client
actions and rejects a missing scope. Linux offline checks passed 21 focused
tests with all 56 measured branches exercised and 187 affected tests with
loopback. At 20 and 200 PCs the complete synthetic ring, fan-out and
disjoint pair histories matched. The 19-copy fan-in matched. The 199-copy
fan-in exceeded the bound and earned no matches. This measures compilation
and synthetic comparison only. The existing per-PC claim still prevents
arbitrary repeated sends.

### Crossed envelopes on 304ce1b

In a disposable copy, a test double compared the four columns of a
mailbox separately. It passed the existing 41 comparison and runtime
controls. Swapping a sender, subject or body between two different
messages preserved each field's counts. All twelve new controls failed
on that double. The unchanged product compares complete envelopes.
This extension covers the two server and two client snapshots with
offline data only.
The 53 focused cases passed on Linux after integration.
