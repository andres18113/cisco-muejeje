# SP-3 · SMTP and POP3

Starting point `07135c832224e24d20fb9b1382705497d52a3261` on
`feature/server-pt-sp3-mail` in the `cisco-muejeje` checkout.
The SP-4 branch is still separate from main. This change covers fixed PC-PT
clients, a dedicated Server-PT and the four-input registered
`pt_apply_enterprise_services` tool. Keep existing services, the default
unqualified mail fallback and historical evidence intact outside measured
scope. Exclude internet mail, external accounts and claims about encryption.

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

## Tasks

1. Confirm the existing implementation, Cisco reference and previous measurements. Inspect the sealed WEB cases in parallel.
2. Prove observation rules and their failure cases offline. Qualify a minimal isolated native exchange. Prefer direct correlated readback. Measure callback delivery and cleanup if needed.
3. Wire only measured capabilities through the compiler, runtime, fixed transport and public admission. Preserve fallback and prior plans. Add generated faults, scale, secret and no-replay checks.
4. Verify the clean published source on Linux and Windows, self-review, and delegate adversarial review with offline test permission to Claude before each changed LIVE candidate.
5. Exercise the registered path in isolated episodes. Archive inputs without secrets, correlated results, restoration, retirement and verification. Publish measured limits and open checks.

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
