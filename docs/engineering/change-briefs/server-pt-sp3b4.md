# SP-3B.4 independent server mailbox observation

Risk L. Start at clean `5a55078e998eb9c0eb96a569b8e88c824e135fe4`
on `feature/server-pt-sp3-mail` in `cisco-muejeje`. Evaluate SMTP and
server mailbox evidence with the POP3 listener off. Design the public
contract without publishing a new capability. Preserve paired SP-3A
setup, receipt and listener gates, existing reservations and archives.

## Specs

1. Bind a single explicit message to a trusted paired configuration,
   current deployment, owner, build, channel, account cohort and durable
   operation. Describe public authorization, replay, privacy, deadlines,
   release and status semantics. Test that configuration stays silent
   and no public behavior is granted.
2. Read owned server accounts in one bounded evaluation without PC,
   POP3, password, listener, callback, deletion or mutation. Challenge
   every read and isolate its binding from earlier SP-3B observations.
   Test privacy and deny foreign, stale, oversize and incomplete replies.
3. Require an empty baseline before dispatch and fresh ordered samples
   afterward. Separate the observed copy from dispatch, authentication,
   client receipt and resource release. Generate missing, duplicate,
   delayed, unexpected sender mail, lost-response, cancellation and
   budget faults. A monitor never sends, retries a send or clears claims.
4. Use one owned Windows 9.0.1.0858 lab SP3B4-A1-01 on authenticated
   HTTP after review. Reuse the two-PC public state_only setup. Turn
   off POP3 alone and keep SMTP on. Confirm both flags around sampling.
   Check forwarding and PC identity independently before one new send.
   Keep all reservations. No fetch, listener, file fallback, new
   public grant or modification of existing user labs. Limit to 1800 s,
   reserve 300 s for cleanup. Require two restored readings and retirement.
   Stop on ambiguity and preserve sanitized original observations.

## Tasks

- T1 (1, 3) define a public operation and an evidence-only status lookup.
- T2 (2, 3) implement the server reader and bounded synchronous monitor.
- T3 (1–4) rehearse faults, review, run A1 and replay sealed observations.

## Log

The user requested SP-3B.4 and an evaluation of independence from POP3.
The earlier OFF-02 disabled SMTP first. POS-02 began with POP3 enabled.
NEG-01 found unrelated sender mail. LOSS-01 withheld a reply. These
drive the fault model along with finite resource limits and stale
replies from prior runs. No inference of cause from silence, a positive
native return, or an unidentified sender-side message. Multiple sends
per sender, arbitrary mailbox browsing and standalone provisioning
are outside this experiment.
