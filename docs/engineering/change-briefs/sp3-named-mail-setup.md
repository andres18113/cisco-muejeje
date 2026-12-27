# Private SP-3C.4 A1 mail server names

Risk L. Isolated development base `cdd007d`. Scope is an opt-in configuration-only
observation on the registered four-input service path. It adds neither
public catalog support nor dispatch, retrieval or client-receipt authority.
The measured mail and DNS capabilities keep their existing provenance.

## Specs

1. Preserve the default IP plan and its hashes, including legacy uses of
   hostname and metadata. Only a reserved SMTP metadata marker selects a
   closed synthetic A1 intent. Reject malformed or misplaced markers.
2. Bind two exact static PC identities, accounts, opaque references and the
   single Server-PT to one owned HQ segment and one explicit DNS A record.
   Require effective E5 resolver and address agreement, state-only paired
   SMTP and POP3, and no message pairs. Compile the name into the two
   configuration actions and their readbacks before computing the plan
   hash. Keep the server's physical address unchanged.
3. Keep ordinary and eager invocations closed to named configuration.
   A private host must bind the precise authorized deployment, source,
   full intent and plan, build, channel and label. Require the existing
   closure admission independently. Refuse a missing or mismatched authority
   before resolving credentials or starting effects. Deny direct application
   of a named plan without that admission. The first closure decision
   consumes its opportunity even on refusal. A grant cannot rearm a
   completed handoff or transfer it to a second execution via a copy.
4. Exercise generated substitutions, catalog and signature compatibility,
   the registered service handler, independent client readbacks and negative
   controls offline. Preserve valid uncertainty. The experiment establishes
   neither use of a name during mail traffic nor authentication.

## Tasks

| Task | Specs | Commit |
| --- | --- | --- |
| Pin existing IP behavior and malformed-profile controls | 1–2 | Checked offline |
| Implement closed planning and private admission | 2–3 | Checked offline |
| Exercise the handler and adversarial omissions | 3–4 | Checked offline |

## Log

The private operator can derive the whole request from
`adapters.cli.sp3_named_setup.named_a1_intent(scope)`. The namespace is
`sp3c-name-a1-` followed by two to six digits. Reserve a new scope before
any LIVE use. The deployment ID is `qualification/<scope>` and the run
label is the uppercased scope. The exact metadata keys `sp3_named_setup`
and `sp3_named_scope` belong only on SMTP, with version `a1-v1` and the
same scope. The single A points back to that Server-PT. Its name under
`.test` is used for the account domain and both client server fields.

`application.use_cases.named_mail_trial.named_setup_permit` calculates
the comparison value from the reviewed intent, plan, observed deployment
including runtime IDs, clean source and label. A trusted private supervisor
must independently hold the expected scope and digest. Its zero-argument
`ServiceInvocationBinding.named_setup_reader` supplies a preissued
`NamedSetupPermit` once. Never implement this reader by recomputing a
digest from the pending request. No default session supplies an issuer.
The ordinary A11 closure guard is separately mandatory and must return
the empty string. The supervisor owns durable one-shot reservation,
revocation and crash recovery. The in-process claim only guards accidental
reuse of the same issuer answer. All secret resolution for this profile
waits for both gates. The product catalog and public tool inputs are unchanged.

Before implementation, 29 of 34 planning cases failed. Both public entry
paths and the direct applicator accepted the new plan without a separate
grant. Additional controls exposed false or missing A11 replies, reuse,
a misplaced marker and a changed runtime identity. All 65 focused tests
now pass offline. An in-memory official MCP client drove the registered
handler. Generated JavaScript ran in Node over synthetic client accounts
and DNS records. A changed POP3 server after configuration denied that
client's verification. The DNS command responses were simulated. Neither
this test nor a successful setup would establish that the mail client used
DNS in a real transaction. No Windows, LIVE, catalog promotion, proof of
delivery, retrieval authority or acceptance is part of this increment.

Integration on a9aee50 exposed five rearm paths after a closure decision.
Three additional faults let a replaced permit, a permit from a mismatched
source or a failed closure check escape the one-shot rule. Each failed
before correction. A shared, locked state consumes the permit on issuer
read and takes a closure decision before evaluating it. A second handoff
fails after rejection, interruption, copying or completion. All 271
focused checks passed with the related service tests. Type checking the
admission module passed. The external issuer remains responsible for
durable one-shot use across processes.
