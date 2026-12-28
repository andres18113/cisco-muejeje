# Configured private workspace selection and mailbox reading

Risk L. Base `04f72a8` for the registered reader and controls on top of
`cdd007d`. Scope includes a separate Windows worker entry, closed
inventories and a read-only script for the authorized pair. Excludes
the supervisor, launch, pipe controller, issuer, grants, LIVE activation,
native qualification and any changes to historical sources or evidence.

## Specs

1. The empty-PC launcher must retain its existing sources, capabilities and
   response. Only the configured entry compiles the mail continuation.
   Compile both with independent Windows controls that never call the
   real entry or open a Packet Tracer session.
2. Admit only A1, A2 and A3, with exact inventories and account pairs
   verified against the maintained fixtures. Reject wrong cardinality,
   aliases, duplicates, role changes, site swaps and unobservable cells.
   Recheck the inventory, ownership and recipient before directed input.
3. The configured worker requires one matching inherited authorization
   before effects, checks cancellation before each new effect and uses the
   existing IPC challenge and save, baseline and fetched gates. Cancellation
   must still permit bounded cleanup. No new global input, credential reads,
   private labels or message contents may leave the worker.
4. Keep the read-only script byte-identical for the default A1 call.
   Configure A2 and A3 through an explicit closed choice. Exercise
   substitutions and recipient mailbox controls in a synthetic Node engine.
   Keep the real desktop, readback, cleanup and transport claims separate.

## Tasks

| Task | Specs | Commit |
| --- | --- | --- |
| Pin compatibility and negative controls | 1–4 | `34cf0a82` |
| Share selection logic and isolate the configured entry | 1–3 | `34cf0a82` |
| Bind the reader to the exact pair and test offline | 2, 4 | `34cf0a82` |

## Log

The requested increment provides the maintained worker and read-only
boundary. It adds no live grant. An independently reviewed supervisor owns
desktop creation, the exact profile decision, challenge replies, child
deadlines, durable reservations and final cleanup.

The configured entry under `scripts/sp3/private_qt/mail/` takes the same
`ProcessId`, `StartTicks`, `Document` and `LogHandle` as the empty worker and
one exact `Profile` from A1, A2 and A3. Inherit `SP3_DESK`, `SP3_CANCEL_PATH`
(the absolute local path to the supervisor's CANCEL signal), `SP3_SENDER`
and `SP3_SUBJECT` only in the worker. Never persist these values. Bind the
actual process and desktop before requesting `authorize:A1`, `authorize:A2`
or `authorize:A3`. Only an exact `allow` from the inherited channel permits
the selected scope. Existing `observe`, `save`, `baseline` and `fetched`
round trips remain mandatory for a complete receipt. Only the configured
response extends Tab with `EmailAttempted`, `EmailReturned` and nullable
`Mail`. The supervisor must validate these separately from restoration.

The pure Windows check runs from the checkout root with
`powershell.exe -NoProfile -NonInteractive -Mta -File tests/fixtures/sp3/ConfiguredCheck.ps1`.
It compiles the same C# sources and exercises only synthetic delegates,
inventories and metadata. It has no operational arguments, launcher or
entry call. The empty check remains independent.

Offline development reproduced 38 missing reader-profile cases and five
missing worker cases before implementation. The focused Linux selection
passed 83 checks and skipped the two Windows assembly checks. Node ran
11 synthetic observations per profile, including a stale message, wrong
owner, incomplete data and read failure. The old default A1 fixture and
explicit A1 produced identical bytes. Ruff and targeted mypy passed.
Windows compilation, native timing and visibility of all 4, 9 or 16 rows
remain unverified. A hidden cell, extra grid or incomplete inventory
prevents configured activation. No policy, grant or LIVE evidence changed.
