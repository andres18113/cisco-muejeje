# SP-3C.5 witnessed A1 receipt status

Base `cdd007d80fe22d3936a0528316f9f299944f10e7` on
`feature/server-pt-sp3-mail`. Risk L. Scope covers the private A1
authorization boundary, durable retrieval reservation and MCP status
projection. Excludes issuer deployment, native calls, changing the
catalog, expanding the public tools and migrating historical ledgers.

## Specs

1. Keep both public calls free of any fetch. Preserve historical response
   bytes and grant files. Require the official client to read a separately
   recorded result after restart with no PT, credentials for PT or ledger
   change. Test denied status and replay without authority.
2. Accept only separate current permission for the exact A1 grant, campaign,
   ledger and lifetime. Check setup and custody before private reads and
   handoffs. Require the first PC baseline before dispatch and a verified
   stored dispatch and delivery before reservation. Exercise replacement,
   expiry, revocation, changed identity, missing and contradictory evidence.
3. Use a new, explicitly selected ledger format for new campaigns. Reserve
   once under the original independent witness before the first Save.
   Refuse replay of Save, Receive and completion. Preserve the hold through
   cancellation, lost replies, races, restart and rollback. Test old and new
   formats independently.
4. Accept only complete, correlated A1 observations from the trusted
   supervisor. Keep full private diagnostics under its custody. Persist fixed
   states and digests only. Exercise each contradictory observation and
   verify no inference about authentication or release from server counts.

## Tasks

- Add the private gate, witnessed state transitions and read projection
  with focused and integration controls (1–4, `5a045c5e` and `ec7d532b`).

## Log

The owner requested independently authorized receipt and durable recovery.
The existing modes promise SMTP and optional server observation only. The
private supervisor remains responsible for genuine permission, current
ownership, PT identity, exact live readings, teardown and review. No
permission is issued here. The spent B.6C issuer, two-advance workflow and
ledger are outside this change.

For a future reviewed A1 campaign, provision `MailReceiptStore` under a
fresh witnessed identity. Open it with `ReceiptOperatorMail` for dispatch
and for status-only restart. Both use the existing tools and default
catalog. The old operator continues to open only `MailReportStore`.
A new independent issuer must support four witness advances after
initialization for one complete operation. The existing issuer is spent.

The private supervisor supplies `A1ReceiptRecorder` with the original
grant, a pinned campaign digest, an independent current approval reader
and a live ownership and setup guard. Revalidate with `current()` before
each private read. Record an empty client baseline before the MCP send.
Reserve after positive delivery and the second empty client reading.
At the Save and Receive boundaries present the exact server and empty PC
readings, with separate confirmation of Save before Receive. Complete
with both server and PC observations while open and after closing, the
worker verdict, release observations and the digest of the full protected
diagnostics. The supervisor must independently correlate every reading
to the actual authorized message and lab. Never recover a UI handoff from
status. Only the original in-memory sequence can proceed.

Linux offline checks reproduced an initial missing API, then five
authorization faults including an expired lookup reaching the session
observer and a numeric substitute comparing equal on policy recheck.
Validate permission before and after the witness and setup checks. The
corrected candidate passed 374 tests including the SDK, rollback,
competing reservations, post-commit reply loss and the old response
byte comparison. Ruff and targeted mypy passed. No real grant, native
execution, new public capability or multi-user recovery follows from these
checks. Existing global holds and per-sender exclusions remain in force.

### Adversarial follow-up at 5a045c5

Independent static review c231a8c7-a5de-4679-89f6-6c66d9bd75d0, Claude
Opus 5.6 High, found two incorrect permissions. A contradictory completed
reading must keep the hold just as a missing reading does. Re-evaluate the
sealed observations inside every guarded transaction that can reserve a
send or fetch. Keep exact evidence readable on restart, including a digest
of the supervisor's observations on status, without any right to retry.
Restrict SP-3C A1 authorization to the measured private profile even when
a default fixture and its own default record agree. Keep historical
composition available. Exercise each broken promise on the old code before
the correction. The review also raised three classic tool cases handled by
the architecture assignment, separately from SMTP.

Eight regression cases failed at 5a045c5. The initial late-fetch test
reused earlier challenge IDs. Repeating on the clean candidate with four
distinct new challenges showed both the durable hold and public unresolved
flag false. Both are now true. Linux passed 1,089 affected tests with two
platform skips. The opaque observation pin is confined to the PC fact.
