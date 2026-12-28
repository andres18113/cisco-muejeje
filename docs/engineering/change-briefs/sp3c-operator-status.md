# SP-3C · Reopen one witnessed client receipt

Risk L. Base `304ce1b58d35e1336567ac6d382c2b82264ddd45` on
`feature/server-pt-sp3-mail`. Compose an operator for the closed
[SP3C-A1-29 record](../../reference/server-pt/evidence/sp3c/a1-29.json).
Keep the B6C operator, product, catalogs, evidence and general server
unchanged. No provisioning, dispatch, client controls, credential reuse,
Packet Tracer connection or historical attempt during implementation.

## Specs

1. Bind the original two devices and accounts, operator, operation, setup,
   message reference and final observation to the published bytes. Require
   both operator processes to run the selected clean revision. Change each
   identity independently in tests and reject missing or substituted grants.
2. Open the original volume with `ReceiptOperatorMail`, without an execution,
   session or campaign claim. Read the independent five-head witness afresh
   on each transaction. Require the same history and tip and the published
   SHA-256 of the 32-byte final seal. Deny any witness write. Test the
   historical single-receipt seal format, replacement files and remote faults.
3. A previous dispatch or retrieval authorization can have expired. Allow
   only a fresh, short-lived status permission for that original stored grant.
   Keep the bearer in memory and the policy digest in a temporary private
   directory outside the ledger. Revoke on every exit and verify revocation.
   Test success, expiration, cancellation and protocol errors without a sender.
4. Discover only `pt_mail_status` using the official MCP client. Compare two
   canonical byte-identical responses to the published post-receipt digest
   and exact request, delivery and client provenance. Fail closed on errors
   or uncertainty. Exercise the real SDK over a synthetic local transport.
   Never emit private rows or require a stopped Packet Tracer process.

5. Recovery evidence, risk L at `79f597b`. Preserve the original A1-29
   summary and order. Add a separate public record of the read-only
   run. Check the exact reader source and original final response,
   independent witness, revocation and number of SDK reads. Reject
   changes in authority, operations, effect counts and authentication.
   No raw message, grant material or operator identity is needed.

## Tasks

- S1–S2 · Bind the published operation, account pair and history. Commit `1e1306d9`.
- S3–S4 · Compose the temporary authority and verify both SDK reads. Commit `1e1306d9`.

- S5. Match the separate recovery to its immutable public inputs.

## Log

The operator needs a fresh status host after the original owner retired
the lab. The old issuer is tied to another ledger. A1-29 used source
`04f72a8` and the single-receipt schema. The current store still uses
that seal version for a legacy claim. It incorporates both file identities,
so a database copy on another volume cannot establish recovery.

The stored account grant pins the request. Its canonical validity has no
time limit. The external access policy supplies the current expiry and
permission. The status route reads witnessed history without a setup or
execution callback. A fresh status policy therefore needs no renewal of
the former sender or retrieval permissions. The operator independently
confirmed that the published seal digest hashes the raw head bytes.

The fault model covers a wrong ledger, owner, client, request or account,
a stale or ambiguous local record, a changed witness, broader permissions,
an interrupted SDK response, stale evidence and an incomplete shutdown.
The tests will use synthetic records and a read-only witness double.

### Operator boundary

The Linux controller checks the checkout owner, current Windows SID
and clean source. The Windows reader independently checks its current
SID, checkout-local interpreter and the same revision. Both pin the
published A1-29 summary by its exact bytes. The controller uses only the
existing broker's independent history reader. It revalidates the entire
five-entry history including the tip on each request. Neither role can
ask the other to initialize or advance it.

The historical configuration has a PARTIAL public result, which remains
unchanged. Recovery checks the original grant and both account digests
against the fixed A1 plan. The operator accepts only a verified stored
client receipt on the recorded setup, with authentication still UNKNOWN.
An unfinished database, rollback, lost response or contradictory reading
denies recovery. The ledger retains its product transaction semantics.
The receipt host rechecks both original file identities and the witness
before reading. The preliminary SQLite size check is read-only.

The access policy lives for at most 180 seconds under a private WSL
`/dev/shm` directory. Only the digest of the ephemeral bearer reaches
that policy. The inherited pipes carry the private exchange. The reader
uses the dedicated HTTPS host at the grant's original loopback resource
and compares two SDK results. It drains the endpoint, revokes the policy,
confirms the token is invalid and reopens the local observations. The
parent requires witnessed reads during the session and after revocation,
and a successful worker exit. A running simulator does not supply any
identity, authority or transport to this process.

After independent review, the WSL entry point from the matching clean
checkout is `.venv/bin/python -B -m scripts.sp3_mail_operator.receipt_status_parent <approved-commit>`.
It takes a full commit ID only. The original Windows checkout, original
volume, private account grant and independent witness must all remain
available. The controller never grants access to another operation.
A new campaign requires its own reviewed public record and bindings.

### Local evidence

The new tests first failed to import the missing composition. Synthetic
faults then demonstrated that SQLite could accept trailing bytes outside
its last page and that an incomplete worker protocol could report a
published digest without rechecking the witness. The reader now checks
the database extent. The parent requires two witnessed reads while the
policy is active and a fresh read after revocation. A non-Linux controller
is refused before loading Linux account services.

The two focused files passed 96 tests on Linux. The SDK exercised the
normal endpoint client with an in-process ASGI transport, a synthetic
legacy SQLite history and an independent witness double. No live grant,
external witness, real account or Packet Tracer process was accessed.
The normal sandbox also blocked an unmodified asyncio thread round trip.
The SDK tests ran outside that restriction with the same synthetic inputs.
The Windows launcher, WSL path sharing, TLS listener, actual independent
history and original-volume recovery still need separately reviewed
qualification.


On clean commit `4d96315a61886991fabbba9b7f5f7117a5afe1e3`, the affected
SP-3C, B6C and module boundary suites passed 555 tests, including the
96 focused cases. Namespace inventory, documentation privacy and service
qualification architecture passed another 98 tests. The delivery gate
against `cisco/main` at `3656667f1597207ccb80b85e6c4dad2a3be91357`,
Ruff checks, formatting, MkDocs and static type checks for Linux and
Windows passed. The platform type checks ran from Linux. Independent
operator review and any historical status read remain separate decisions.

### Recovery on 28 December

The integrated reader (`1e1306d`, `8b1e401`) ran once on clean
`79f597b` on WSL and Windows after independent review through Agents
Muejeje with Claude Opus 5.6 High. The controller exited zero. The
[recovery record](../../reference/server-pt/evidence/sp3c/a1-29-status.json)
preserves the review ID, source and original evidence digests. A fresh
check found no remaining policy directory, status listener, active
campaign lock or simulator. The earlier A1-29 observation and
authentication limits stand.
