# SP-3C maintained A1 receipt session

Base `3bee25e41b8fed552491cce0b31563002ed422d1`. Risk L for authority,
custody and evidence. Compose one forward A1 operation on a supervised
configured lab through the existing operator host and official SDK. Exclude
provisioning, new authority, public tool changes, routed or reply operations,
historical readers, desktop launch, lab release and LIVE execution.

## Specs

1. Require an independent operator approval of exactly one existing grant,
   owner, ledger, campaign, operation and active forward A1 deployment.
   Require the pinned paired configuration through MailSession.current,
   exact recipient, authenticated transport, matching process target and
   original campaign lock. Reject substitution, expiry and prior history
   before dispatch. Keep user inputs and arbitrary script hooks out.
2. Use the normal catalog and the existing SDK-backed request handler once.
   Require the original server trace, a new status-only host with the same
   bytes and an unchanged witnessed delivery head. Require fresh status-only
   credentials and confirmed revocation across all phases. Test SDK
   discovery, denial, timeouts, witness drift and response substitution.
3. Require separate approval of the current report and witness before
   reserving retrieval. Bind all ten fresh observations to the recorder,
   using the configured worker, the product readers and the actual A1
   target. Admit one Save and one Receive only in their respective states.
   Require observed completion, restored UI and two exact copies read on
   the PC, including one after closing. Generate stale, missing, out-of-order
   and contradictory observations and handoffs.
4. Require two identical final SDK status responses without changing the
   final witness. Preserve the original delivery evidence, mark only exact
   client receipt and keep authentication unknown. Prevent replay with
   permanent reservations and an exclusive, minimal journal. Leave the
   campaign held even on success. Test interruption, revocation, privacy
   and loss of any publication or ownership check.

## Tasks

- Define the single forward session and faults for specs 1–4, `fd066bbd`.
- Bind the operator, SDK, readers and receipt store for specs 1–4, `2db1054e`.
- Exercise refusal, privacy, exact evidence and custody for specs 1–4, `2db1054e`.

## Log

The SP-3 review identified that the maintained classes had no maintained
composition for a new observed session. The operator supplies pre-existing
permissions, a separate witness, an approved campaign, an authenticated
lab and its current identity. It remains responsible for lab teardown and
any recovery. The composition owns the sequence, reads, outcome and
receipts. Offline synthetic observations cannot qualify Packet Tracer.

### Offline evidence

The initial test failed to import the missing session. The recovered draft
passed its original 44 offline cases. Ten of the next 22 checks failed.
Revocation or a change to the journal, cancellation signal, witness or
bridge could leave a staged command eligible for delivery. A replacement
journal and conflicting SDK metadata could also pass. The session now
checks the live supervisor again at HTTP dequeue alongside the existing
operator authorization. It pins the private paths, requires a single
canonical text response and records the SMTP and worker reservations.

The next tests showed that a new authorization file could appear after
approval and leave the worker free to act. The private reads and UI
handoffs now require continued revocation. The journal retains the worker's
bounded decoded facts even after an incomplete exchange. The observation
digest binds them to all ten challenged readings. Only a category and
observed reading summaries accompany a failed stage.

`tests/test_sp3c_operator_session.py` passed all 81 cases on Linux with
Python 3.12 and MCP 1.30.0. The tests exercise FastMCP and the official SDK
through ASGI, the real local stores, the A1 Script Engine reader in Node
and the worker protocol with simulated UI observations. Each slot rejects a
stale challenge. The checks cover admission, the queued handoff, discovery,
all four SDK replies, lost acknowledgements, duplicate actions, final
receipt provenance, revocation and continued custody. A separate synthetic
loopback run used the pinned HTTPS endpoint on one ephemeral port for
three successive hosts. The three modules passed type checking and the
clean implementation commit passed the local delivery gate.

The supervisor retains the claim and all cleanup responsibility. Its
observer and approval callback must be safe on SDK and HTTP queue threads
and must never wait on the same bridge. Independent review, Windows and
native Packet Tracer outcomes remain outside this offline increment.
