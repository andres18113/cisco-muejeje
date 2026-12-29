# SP-3B SMTP dispatch and server delivery

Risk L. Clean base `61a44fd31a4b15eb53279523d651b7d0e65fdbe4` on
`feature/server-pt-sp3-mail` in `cisco-muejeje`. Measure the existing
Muejeje send runtime in isolated qualification after public SP-3A
configuration. Exclude listener registration, client receipt claims,
production send grants, real mail, arbitrary scripts and retry.

## Specs

1. Bind the approved deployment, source, run, build, authenticated HTTP,
   sending PC and account, target and server to a fresh per-message ID.
   Generate the exact synthetic subject and body from this ID. Require
   complete empty mailbox and identity observations before reserving.
   Check identities and stage order in replay and fault tests.
2. Consume a durable single-use sender reservation before one production
   send operation. Retain it across success, lost response, exception,
   cancellation and restart. Keep the engine claim. Never repeat a send
   or a fetch. Check generated replay, loss and concurrency faults.
   Report invocation, call return and protocol outcomes independently.
3. Require fresh, complete, bounded readings of all lab accounts after
   dispatch. Require one exact envelope in the target mailbox and no
   other copies or extra messages, twice. Reject stale, incomplete,
   substituted, delayed, duplicate, wrong-account and malformed readings.
   Limit uniqueness to the accounts and observation interval sampled.
4. Check correct and wrong SMTP and POP3 credentials, missing recipient,
   missing sender account, unreachable server, disabled services, lost and
   ambiguous responses and timeouts. Use sealed P01/P04/P05/P06 where
   event observation is necessary. No code or silence proves a cause.
   A connection result, server copy and client receipt are distinct.
5. Use ephemeral credentials, sanitized records, immutable native archives
   and no raw mailbox content. Preserve public configuration without
   traffic and prior transport restrictions. Check both platforms and
   obtain adversarial review before native execution. Require the same
   ownership, restoration and retirement checks as SP-3A.

## Tasks

- B1 (1, 2, 5) bind and reserve one dispatch per sender and measure its result.
- B2 (1, 3, 5) compare the complete lab mailbox census across the action.
- B3 (2–5) inject faults, replay native controls and measure bounded labs.

## Log

The operator requested separately attributable dispatch, server delivery
and negative controls. The P06 counterexample invalidates SMTP code 2 as
delivery proof. Reservation loss in offline replay allows duplicates.
Keep production behavior gated. The public tool configures each lab
before a separate qualification operation on the same HTTP deployment.

Use fresh exclusive blank labs on Windows 9.0.1.0858. SP3B-POS-01 uses
A1 for one positive message. SP3B-NEG-01 uses A2 for five distinct
senders and one target, one fault per sender. SP3B-LOSS-01 uses A1
and withholds the one send response at the transport boundary. Each has
1800 seconds including 300 reserved for reset. No file fallback, no
listener or mailbox deletion. Stop on an unknown owner, incomplete
restoration or retirement. A missing observation never grants retry.
