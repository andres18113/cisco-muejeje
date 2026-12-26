# SP-3 · SMTP and POP3

Starting point `07135c832224e24d20fb9b1382705497d52a3261` on
`feature/server-pt-sp3-mail` in the `cisco-muejeje` checkout.
The SP-4 branch is still separate from main. This change covers fixed PC-PT
clients, a dedicated Server-PT and the four-input registered
`pt_apply_enterprise_services` tool. Keep existing services, the default
unqualified mail fallback and historical evidence intact outside measured
scope. Exclude internet mail, external accounts and claims about encryption.

The incident follow-up starts at `ec53fc15506d7313658d79ec61ba261e5c93e068`
on the same branch. Treat transport admission, evidence and execution as
high risk. Keep historical archives immutable. Exclude changes to the
deployment identity contract, cross-channel product admission and
promotion of unqualified mail capabilities.

## Specs

| Case | Evidence required |
| --- | --- |
| MAIL-01 | Observe enable flags, domain, account identity and client fields. PC1 sends one identified message. Confirm fresh delivery on the intended server and the same message retrieved by PC2. |
| MAIL-02 | Require the same observations across sites. Confirm endpoint addressing, gateways, links and both forwarding paths before traffic. |
| MAIL-03 | Derive accounts and explicit pairs or a sorted ring. Account for every selected client and planned pair. Check sizes 1, 2, 20 and 200 offline. Bound native claims by the measured population. |
| MAIL-04 | Use an isolated synthetic account with a deliberately mismatched credential. Require an observed failure to claim rejection. Silence is unobservable. |
| MAIL-05 | A missing recipient cannot pass delivery. Refuse an undeclared binding before effects. Exercise an absent mailbox separately in the disposable lab. |
| MAIL-06 | Inject stale, duplicated, mismatched and lost responses. No false success. Reserve before dispatch. Never automatically resend or repeat a retrieval after an ambiguous effect. A later read cannot clear uncertainty. |
| SEC | Resolve opaque references in memory before changes. Use only authenticated HTTP for sensitive operations, with no channel fallback. No credentials in intent, files, logs, results or evidence. Check raw and escaped canaries. Never read stored passwords or collect unrelated mail. |
| OBS | Keep configuration, SMTP and POP3 distinct. Match run, pair, sender, intended receiver, subject and body. Require a fresh, recipient-bound native observation. A command return, empty mailbox, timer or server-only match cannot prove retrieval. Missing evidence stays UNOBSERVABLE or the existing typed equivalent. |
| WEB | Recheck WEB-01 through WEB-07 against the SP-4 seals and public path. Verify protocol mode, fresh marker, identity, switches and release. Test disabled listeners separately, and refuse conflicting shared content before writes. Do not infer rejection from a timeout or claim TLS properties. |
| SP4-F01 | Refuse selected SP-4 checks outside their measured file channel before any E5 or E6 effects. Preserve legacy HTTP admission. |
| WEB-08 | Audit active native page accesses at both starting tips. Exercise switched-off siblings, aliasing, fresh client mode and release. Independently repeat with flag-only reads after HTTP is disabled. |
| CH-01 | A channel asserted in the observed deployment fingerprint must match selection before secrets, retention and effects. Exercise both contradictory selections, both mixed plans and a second invocation against the original deployment. Keep standalone and legacy fixtures. |
| CH-02 | Specify a future same-deployment handoff. Leave all existing single-channel checks in force. Use static IPs for independent mail testing. |
| MAIL-07 | Grade the SMTP acknowledgement, server copy and recipient event separately. Use the P06 counterexample, lost replies, corrupt fields and generated faults. No credential or raw message data in evidence. |

## Tasks

1. Confirm the existing implementation, Cisco reference and previous measurements. Inspect the sealed WEB cases in parallel.
2. Prove observation rules and their failure cases offline. Qualify a minimal isolated native exchange. Prefer direct correlated readback. Measure callback delivery and cleanup if needed.
3. Wire only measured capabilities through the compiler, runtime, fixed transport and public admission. Preserve fallback and prior plans. Add generated faults, scale, secret and no-replay checks.
4. Verify the clean published source on Linux and Windows, self-review, and delegate adversarial review with offline test permission to Claude before each changed LIVE candidate.
5. Exercise the registered path in isolated episodes. Archive inputs without secrets, correlated results, restoration, retirement and verification. Publish measured limits and open checks.

6. WEB-08. Verify the incident, audit source and preserve native results. Record the post-mortem and listener isolation tests.
7. CH-01 and CH-02. Reproduce the inconsistent selection, enforce the fixed binding and describe cross-invocation prerequisites.
8. MAIL-04 through MAIL-07. Review and run disposable controls. Grade native observations with offline regressions. Keep catalog and replay grants unchanged.

## Log

- 2026-12-25. The user authorized SP-3, the additional SP-4 audit, reviews,
  offline tests and repeated necessary Packet Tracer runs. Hosted billing is
  being handled separately. Native Codex agents implement. Claude reviews.
- The existing mail contract records a fallback after an event-release
  experiment. The initial catalog blocks required mail. This is a capability
  investigation until a public run satisfies the independent evidence rules.
- Each native allocation uses a fresh blank owned Packet Tracer 9.0.1.0858
  on the dedicated idle host. Bind the SHA, tree, review and checks, prove
  production import isolation, hold the lifecycle lock and record one launch.
  Never attach to another lab. Require a fresh authenticated poll, empty
  semantic baseline and Realtime. Reserve time for cleanup, verify restoration
  twice and exit normally. Preserve stopped attempts and use fresh identities
  for repeats. The initial probe allows one server, one switch and two PCs,
  one isolated pair, read-only observation plus setup and teardown. Allow
  15 minutes including 4 minutes for cleanup. Record time by phase.
- The user identified a possible transport mismatch. Reproduce against the
  registered product entry and test both measured and unmeasured channels.
- SP4-F01 reproduced in six cases before correction. The public admission
  gate now checks the fixed channel against the selected operations before
  E5. Refused results retain the same capability snapshot as the durable
  record. The 134 focused cases passed, including registered E1 and E2
  refusals on HTTP, acceptance over file and unchanged legacy HTTP.
- Keep the typed opt-in nslookup reader. It can distinguish a matching
  answer from a resolver header, stale terminal output and other addresses.
  WEB-05 requires a supplemental disabled HTTP observation. Allow a separate
  15-minute file-only blank lab with the same topology, fresh content,
  both switch readbacks, bounded disabled requests between positives and
  owned retirement. No credentials or mail operation in the web lab.
- The [WEB-05 incident](server-pt-sp4-https-dns.md#web-05-incident-and-containment)
  stopped both supplemental WEB attempts. Keep their records separate from
  the mail probe. Neither session reached the HTTP-off client check.

### Incident and mail controls

The user requested an incident review and authorized additional isolated
trials after review. The [WEB-05 post-mortem](../postmortems/server-pt-web-05.md)
covers the two stopped attempts, the C03 verification, and the access
inventory. The [transport design](../../architecture/enterprise-services.md#one-deployment-and-fixed-transports)
records why a required mixed workload remains inadmissible. Two injected
sessions reproduced conflicting channel selections before the new A8 check.
That check rejects a selected channel that contradicts the observed
deployment channel. Empty legacy fingerprints grant no capabilities.

Three mailbox regressions established that a prefix, suffix or extra
newline could count as supporting presence. The reader now compares the
whole body as well as the subject, sender and recipient. Even one exact
match can provide only supporting presence under the public fallback.

Each native mail trial used a fresh disposable Packet Tracer 9.0.1.0858
workspace, authenticated HTTP on loopback, static server IPs, synthetic
credentials and one pair. These are private observations. The public
catalog still requires a qualified Q2 and safe handling of subscriptions
when no callback arrives. A successful unregister call is insufficient
proof of detachment. The trials made listeners inert and retired the owned
process after checking restoration twice.
The field `release_verified: false` in every mail summary records that
callback detachment was unverified even where unregister returned without
error. The deliberately mismatched credential is a controlled input of the
reviewed launcher. The mode records which fault was requested. It provides
no evidence of authentication or of the value Packet Tracer stored.

| Attempt | Build source | Correlated SMTP event | Server copy | Recipient observation | Disposition |
| --- | --- | --- | --- | --- | --- |
| P01 | `a82e9d0` | 2 | Exact message | Matching `mailReceived` on PC2 | Observed in the lab |
| P04, wrong SMTP password | `ec53fc1` | 11 | Empty at observation | No fetch | Explicit non-success |
| P05, wrong POP3 password | `ec53fc1` | 2 | Exact message retained | `errorReceivingMail` code 9 | Explicit non-success |
| P06, absent recipient | `ec53fc1` | 2 | No recipient account | No fetch | Stopped, delivery inconclusive |

The error codes name protocol outcomes in the installed Cisco IPC
reference (`class_smtp_client.html`, `class_pop3_client.html`). Neither
code uniquely identifies a bad password. The POP3 error has no message ID.
It is scoped to the sole recipient operation and its phase after confirmed
delivery. P06 contradicts the assumption that code 2 on a matching
`mailSent` proves delivery. An absent intended account was observed both
before and after the one send. No later delivery, bounce or explicit
rejection is inferred. No message was resent.

| Attempt | Startup and measurement (min) | Cleanup (min) | Retirement (min) | Total (min) |
| --- | ---: | ---: | ---: | ---: |
| P01 | 1.36 | 0.07 | 0.84 | 2.27 |
| P04 | 1.37 | 0.06 | 0.76 | 2.19 |
| P05 | 1.34 | 0.06 | 0.77 | 2.17 |
| P06 | 1.31 | 0.06 | 0.77 | 2.13 |

Times are rounded independently. P06 uses the opening and closing timestamps
because the stopped launcher has no completed duration.

[Portable observation extracts](../../reference/server-pt/evidence/sp3-controls/README.md)
support offline replay. They preserve source, observation, authorization and
cleanup provenance. They cannot qualify the current product, site-to-site
mail, a population size or credentials in a different run.
