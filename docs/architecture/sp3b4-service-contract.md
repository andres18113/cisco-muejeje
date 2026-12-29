# Proposed public contract for SMTP and server mailbox evidence

**Public execution is BLOCKED.** The two operations below are proposals.
SP-3A remains a silent, paired SMTP and POP3 `state_only` configuration.
No public tool, behavior grant or change to service readiness follows
from the experiment. SMTP dispatch and server observation can each
be defined without a POP3 fetch or event listener. Independent provisioning
and repeated sends from a PC remain outside this scope.

## Request one message

Proposed `pt_request_mail` accepts exactly these required fields.

| Field | Type | Rule |
| --- | --- | --- |
| `deployment_id` | string | Existing authorized deployment |
| `configuration_run_id` | string | Completed paired setup on that deployment |
| `operation_id` | UUID | Caller generates once before submission and retains for status |
| `sender_device_id` | string | One configured PC |
| `recipient_device_id` | string | A different configured PC |
| `mode` | enum | `dispatch_only` or `dispatch_and_observe` |

Both modes request one synthetic message. The service generates a fresh
nonce and derives the subject and body with `mail_message_text`. No
implicit pairs, caller text, addresses, passwords, secret references,
paths, scripts or transport overrides are accepted.

1. Authenticate the caller and authorize sending and baseline access to
   all lab accounts. Observation also requires post-send read permission.
   Resolve the trusted setup record and verify its digest and provenance.
   Require a sealed mapping of PCs, accounts, domain, server, secret
   references and service plan to that record. The current run record
   alone lacks this mapping. Refuse missing or mismatched authority.
2. Restrict the initial scope to one owned disposable two-PC lab on
   build `9.0.1.0858`. Bind the same process, workspace, deployment,
   manifest and authenticated HTTP session. Recheck the measured service
   flags, identities, addressing and port forwarding before effects.
   Require fresh direct setup evidence. Credential validation remains
   UNKNOWN. The request never changes listener settings.
3. Under exclusive ownership, record the owner, operation, request digest,
   dependencies and fresh nonce durably. A repeated ID returns only its
   stored result after authorization. Changed inputs or unreadable history
   block execution. Take a fresh complete empty baseline of every owned
   account before reserving the sender and message. Block reuse across
   operation IDs, run labels and restarts. Resolve the sender credential
   in memory only. Persist both reservations before the sole submission.
4. `dispatch_only` ends after recording the request result.
   `dispatch_and_observe` also samples server mailboxes synchronously.
   Each read uses a new challenge bound to this operation and sequence.
   Read all owned accounts together within fixed limits. Never access a
   PC, fetch, register an observer, delete mail or read credentials during
   sampling. Stop on cancellation, deadline, incomplete evidence or
   contamination. Keep the cleanup allowance separate.

## Read an existing result

Proposed `pt_mail_status(deployment_id, operation_id)` takes a string and
a UUID. Authorize the principal for the deployment and original operation
on every lookup. Refuse foreign and absent IDs identically. Read only
the protected durable record. No bridge, new sampling, secret resolution,
send or retry is permitted. Interrupted operations retain uncertainty.

Both operations return the authorized operation ID, deployment and setup
run IDs, mode, message reference, endpoint IDs, evidence digest and
independent results. Each result carries a status, fixed reason,
dependencies and provenance. Report only sanitized counts, sample times
and exact-match flags. Never persist credential values, message contents,
bridge commands, raw errors or unrelated mailbox data.

| Result | Interpretation |
| --- | --- |
| Dispatch | VERIFIED requires one correlated attempted call returning boolean true. A lost response is UNKNOWN. |
| Server copy | VERIFIED requires two consecutive fresh exact matches of sender, recipient, subject and body, one recipient item and zero other items after the empty baseline. Limit uniqueness to observed samples. Omit this result in dispatch-only mode. |
| Delivery | VERIFIED requires both verified dispatch and server copy. Never infer delivery from a return, SMTP code or silence. Omit in dispatch-only mode. |
| Authentication and client receipt | UNKNOWN and UNOBSERVABLE respectively. Neither contributes a positive result. |
| Cleanup | Report reader termination, retained sender reservation and unresolved transport work separately. |

No background polling remains after the call. SP-3B.4 showed that a timed-out
waiter could leave a command queued for later execution. Keep the sender quarantined
and its engine claim occupied even after observing a copy. Never clear a
claim, retry a send or close a user session to recover. Public release
requires measured operation-specific grants, authenticated ownership,
restart-safe reservations, bounded cleanup and evidence that delayed
work cannot escape the authorized session.

## Decision after the isolated trial

The [POP3-off trial](../reference/server-pt/evidence/sp3b4/README.md)
establishes that an active POP3 listener is unnecessary for the measured
send and mailbox reads after paired provisioning. Keep the public
request and stored status contracts separate from POP3 retrieval.
Retain the configuration dependency until provisioning itself is measured.

The trial's retained nonce allows reconstruction of synthetic content.
Use an opaque public message reference and protect the internal comparison
material. Do not export the nonce or any reversible content in the
public response. Treat even synthetic evidence as deployment-private.

Before exposing sends, prove expiry or revocation of queued commands in
the authorized session and contain credential lifetime. Test loss before
dequeue separately from loss after execution. If transport work cannot
be accounted for, keep dispatch UNKNOWN and further use BLOCKED.
Read access to an authorized stored result can be designed independently.
It never grants permission to probe an arbitrary mailbox.

## SP-3B.5 private implementation

[One Windows trial](../reference/server-pt/evidence/sp3b5/README.md)
verified the combined operation and durable replay after paired setup.
Keep public execution BLOCKED. The following decisions apply to the
initial private implementation.

1. Use only the authenticated HTTP bridge owned by this process. Stage
   a payload against one result slot. Post an empty body and a single-use
   permit. Under the same lock, either hand off the script once or invalidate
   it. Timeout, revocation and shutdown prevent subsequent collection.
   A different bridge cannot supply that guarantee after a lost POST.
   Leave fire-and-forget and the file transport outside this contract.
2. Accept a trusted host grant independently of the request. Reconstruct
   the paired fixture, check the original public record and bind the
   operator and exact session. Repeat the checks before effects and reads.
   Reserve operation, sender and message atomically before entering the
   private handler, even before baseline reads. This deliberately consumes
   the grant if a later precondition fails. Keep the original sender and
   message claims at submission as well. Never retry or release on loss.
3. Authorize stored results with the same owner and exact grant binding.
   Reconstruct that grant from protected host records. Reopening the ledger
   alone confers no right to read it. Store only digests and closed outcomes.
   Independent status access never invokes a bridge or resolves a password.

A public adapter still needs a trusted MCP caller identity, explicit
operation and account permissions, durable grant recovery across host
restarts and ownership of the session through any unresolved handoff.
The private operator's POP3 switch is a lab control. Public requests must
leave listeners untouched. Qualify each public mode and its cleanup
separately before adding any catalog entry.
