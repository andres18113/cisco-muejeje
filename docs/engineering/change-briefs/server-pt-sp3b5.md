# SP-3B.5 command lifetime, idempotency and authorization

Risk L. Clean base `850c393efbd08cee2891451966884f1ae5dde505` on
`feature/server-pt-sp3-mail` in `cisco-muejeje`. Resolve preconditions
for independent mail operations. Keep public behavior, capability grants
and POP3 retrieval closed. Preserve paired silent configuration, legacy
fire-and-forget, transport restrictions and historical native records.

## Specs

1. A correlated command awaiting collection must cease to be executable
   on timeout, revocation, expiry or bridge shutdown. Discard its queued
   payload, reject late results and prevent stale tickets from releasing
   a new command. Test real authenticated HTTP and both orders of the
   dequeue race. Already handed-off work stays UNKNOWN without a receipt.
2. Before the sole submission, durably consume the operation ID, message
   identity and sender in trusted storage. Bind the complete request and
   deployment. Repeat calls return only recorded evidence. Deny conflicting
   or absent ownership, broken history and changed scope. Test collisions,
   concurrent calls and restart after commit with no answer.
3. Authenticate and authorize independently of the HTTP bearer. Bind the
   verified setup record, approved plan, build, deployment, process and
   document, sender, target, mode and operation. Reject drift before effects
   and before reads. Lookup must never touch the bridge or resolve secrets.
   Exercise wrong identities, credentials excluded from persistence, and
   revocation. No new MCP registration or caller-provided authority.
4. Integrate behind the private operator boundary. Rehearse lost replies,
   stale evidence, cancellation, exceptions and late dispatch. Keep the
   prior server-only reader, empty baseline, confirmed PC profile, retained
   claims, separate delivery outcomes and exact final closure requirements.
   No automatic resend, listener, message deletion or POP3 fetch.

## Tasks

- T1 (1, 4) bind pending command lifetime to the result channel.
- T2 (2, 3) enforce durable reservations and authorized replay.
- T3 (1–4) integrate, review and verify the private candidate.

## Log

The operator requested these controls before public exposure. SP-3B.4
reproduced a credential-bearing script still available after waiter
timeout. The existing private evidence directory cannot deduplicate
across invocations. Session ownership and authenticated HTTP alone do
not establish caller authorization. Tests must distinguish queued from
handed-off work. Native execution cannot be inferred from queue status.

After offline checks and bounded review, use SP3B5-A1-01 once on the
owned blank Windows 9.0.1.0858 HTTP lab, 1800 seconds including 300
for cleanup. Use paired public setup and the SP-3B.4 POP3-off controls.
Check one fresh send, authorized replay and refused alternate access.
No other process may use the lab. Retain all reservations. Require two
restored workspace observations and verified retirement.
