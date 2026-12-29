# SP-3B.6B mail tool integration

Risk L. Clean start `86e9b80a747d7ac3be75947a13af0017369cd275` in
`cisco-muejeje` on `feature/server-pt-sp3-mail`. Implement the approved
mail request and stored status contracts on the isolated FastMCP host.
The operator chose offline preparation when the required deployment is
unavailable. Production exposure, real mail and capability promotion
remain blocked without the B6A prerequisites and independent qualification.
No POP3 fetch, listener changes, new identity provider or public override.

On 26 December 2026 the [B6C deployment](server-pt-sp3b6c.md#default-host-recovery)
superseded the B6B decisions below for paired A1 dispatch with server
observation and stored status. The stand-alone dispatch mode remains
BLOCKED. The general MCP host still exposes neither mail tool.

## Specs

1. Preserve the existing public setup tool and the default service catalog
   snapshot. Resolve dispatch, observation and stored status independently
   from reviewed evidence. Check registration and invocation, including
   wrong build, transport, missing evidence and all grant combinations.
2. Implement exactly the six request and two lookup fields. Confirm SDK
   tool discovery and HTTP calls under synthetic verified identities.
   Refuse extras, coercion, unauthorized requests and foreign lookups
   without disclosing existence or credential material.
3. Execute at most one authorized message under a witnessed reservation.
   Reuse the paired setup, fresh baselines, guarded SMTP path and bounded
   server reader. Keep dispatch-only free of post-send mailbox reads.
   Never retry, change listener state, claim POP3 or infer authentication.
4. Persist scoped, sanitized evidence. Return opaque message reference,
   identities, dependencies, provenance and distinct observations. Test
   loss, stale or contradictory samples, interrupted execution, duplicate
   requests and restart. Status and replay require their own authority
   without invoking setup, bridge or secret resolution.
5. Exercise the existing default catalog separately from positive test
   doubles. No fabricated issuer, witness or measured capability may
   reach the default server. Keep the ledger unavailable on rollback.

## Tasks

- T1 (1, 5) independent registration and runtime gates.
- T2 (2–4) implement the isolated tool handlers and durable evidence.
- T3 (3–5) integrate the bounded mail operation, test and review.

## Log

The user requested continuation from B6A. No configured verifier, deployment
policy or independently protected ledger authority was found in the checkout.
Use the existing SDK and private host. A trusted host must still enforce
the setup, session, process and resource constraints from the
[prior brief](server-pt-sp3b6.md). Test-only grants cannot qualify a tool.

### One message from Muejeje

Use the existing paired A1 setup from `pt_apply_enterprise_services`.
The operator approves one sender, recipient, operation and mode. The MCP
client keeps the UUID before its first call. Once qualified, call
`pt_request_mail` once with the six fields below. These example identifiers
are illustrative. Use the IDs from the approved setup and policy.

```json
{
  "deployment_id": "qualification/sp3b5-a1-01",
  "configuration_run_id": "2026-12-26T01-02-03Z-abcd1234",
  "operation_id": "87a23e3b-b9ad-4e12-a392-caaafbe689f4",
  "sender_device_id": "endpoint/hq/default/user_pc/001",
  "recipient_device_id": "endpoint/hq/default/user_pc/002",
  "mode": "dispatch_and_observe"
}
```

The host generates a unique synthetic subject and body. The combined call
checks both empty mailboxes before sending and samples them for at most
40 seconds and 16 post-send reads. Two consecutive exact copies in the
intended account with the other empty verify server presence during those
samples. Delivery also requires a correlated positive dispatch. Choose
`dispatch_only` to omit all post-send reads. Neither mode fetches mail
from the PC or changes listener state.

On response loss, call only `pt_mail_status` with the original IDs.

```json
{
  "deployment_id": "qualification/sp3b5-a1-01",
  "operation_id": "87a23e3b-b9ad-4e12-a392-caaafbe689f4"
}
```

For example, a lost send reply can give `dispatch.status` UNKNOWN,
`server_copy.status` VERIFIED and `delivery.status` UNKNOWN. Authentication
is UNKNOWN and client receipt UNOBSERVABLE. A missing result or BLOCKED
lookup gives no permission to send again. Preserve the original operation,
session and ledger on uncertainty. A stopped reader cannot prove that a
queued read has drained. Hold the transport on unfinished or UNKNOWN
dispatch and on UNOBSERVABLE or INCONCLUSIVE observation.

### Host integration and verification

Use one operator-owned `MailHost` with the existing SDK verifier interface.
Prepare the binding once with `MailSession.prepare`, persist it with
`MailGrantStore.issue` and pin the result in current operator policy.
`register_mail_tools` takes this policy, grant recovery, a guarded
`MailReportStore` and the build. Supply the owned HTTP execution and
live session observer only for requests. Status needs neither of those
dependencies. Reopen the same witnessed ledger after restart. Never replace
a previous ledger, restore the witness alongside it or issue on replay.
The comparison nonce stays in the private grant. The public result carries
an opaque reference and a digest of sanitized evidence.

| Capability | Decision at B6B | Offline evidence |
| --- | --- | --- |
| Paired setup on 9.0.1.0858 over authenticated HTTP | SUPPORTED within its existing scope | Unchanged setup snapshot and surface |
| SMTP dispatch | BLOCKED | SDK call, single generated send, response loss and replay |
| Server observation | BLOCKED | Separate qualification, exact matches, duplicate and wrong account faults |
| Stored status | BLOCKED | Authorized restart read without PT, credential resolution or resubmission |

Run the client example offline with
`python -m pytest -q tests/test_sp3b6b_tools.py -k operator_workflow`
in the checkout environment. The official MCP client uses the in-process
HTTP server. Synthetic identity, policy, qualification, session, witness
storage and a Node simulator limit this evidence to offline behavior.
The remaining tests in `tests/test_sp3b6b_*.py` exercise the default
catalog, credential canaries, deadline boundaries and recovery faults.

The [service contract](../../architecture/sp3b4-service-contract.md)
requires a deployed identity verifier, current operator policy, separately
protected witness and session ownership through uncertain handoff.
No such deployment was available. The default server exposes neither
new tool. Each operation needs its own public qualification before use.
Private Packet Tracer evidence remains historical.

### Review and corrections

Claude Opus 5.6 via Muejeje reviewed `48692f3` statically in job
`90357662-0297-47ec-8bda-f4fcd937fbaf`. It ran no tests and identified
no blocking defect. The follow-up exercises actual AnyIO cancellation
before and after dispatch. If cancellation interrupts settlement, even a
positive send reply can leave stored dispatch UNKNOWN. The reservation
survives and status never retries. Removed a repeated source and session
check between reservation and the first guarded read. Measure guard
latency on the deployment before native qualification.

The full suite identified a runtime invocation outside the application
layer. Five injected action changes after reservation also reached the
runtime. The application now compares the whole action with the approved
plan before invoking the injected runtime. The architecture test remains
unchanged. These corrections postdate the review.

## Request cancellation during transport retirement

On 6338ce94 the Ubuntu 3.11 job in
[CI run 52459566389](https://github.com/andres18113/cisco-muejeje/actions/runs/52459566389)
observed a second read after the authenticated HTTP caller cancelled the
first. FastMCP can run a worker under the server lifespan while the request
retires its stateless transport. Treat the request lifetime and the worker
cancellation scope as separate guards. The worker must check both before
the next operation. Preserve the original reservation, retain uncertainty
on interruption and permit only authorized status for that operation.
Cancellation cannot retract an effect already handed off.

Force the race by delaying stateless transport termination until the worker
returns. Exercise both sides of SMTP dispatch, including the normal
termination ordering, independent status, no replay and unmodified success
controls. Keep identity, transport limits, grants and the separate public
stdio lab unchanged. Review the correction alongside the public candidate.
