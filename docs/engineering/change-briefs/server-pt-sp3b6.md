# SP-3B.6 secure public integration

Risk L. Base `ff454211a50727538ff8415e0acb5a1c46ad9ac6` on
`feature/server-pt-sp3-mail` in `cisco-muejeje`. Prepare the security
boundary first. Public registration and LIVE qualification depend on a
real trusted principal, host policy and independent rollback protection.
No new identity provider, mailbox fetch, retry or relaxation of SP-3A.

## Specs

1. B6-01. Use verified FastMCP HTTP context. Bind issuer, resource, subject,
   client and expiry. Reject unauthenticated requests, stdio, forged metadata,
   missing fields and switched principals. Exercise the real SDK offline.
2. B6-02. Intersect current caller scopes with host-issued deployment,
   setup, account, session, operation and mode grants. Deny unauthorized
   status and all missing baseline or observation rights before access.
3. B6-03. Recover the same protected grant after restart. Require a current
   policy pin and fresh identity. Reject stale, revoked, missing, malformed
   and changed records. Never reconstruct a new message during replay.
4. B6-04. Require a separately administered monotonic witness for the
   ledger head. Test coordinated restoration of database and pin, missing
   authority, ambiguous advancement and rollback after opening. No
   automatic reinitialization. Local copies alone cannot prove independence.
5. B6-05. Retain reservations before handoff. Preserve uncertainty after
   disconnect, cancellation and restart. Isolate correlated callbacks in
   shared Script Engine batches and reject late results. No automatic resend.
6. B6-06. Exercise credential sentinels through execution, loss, diagnostics,
   recovery and persistence. Never copy a bearer into an intent or record.
7. B6-07. Exercise simultaneous independent processes for the same and
   conflicting operation, sender and message. At most one may submit.
8. B6-08. Preserve the registered setup contract, fire-and-forget and
   existing transport rules. Check the default catalog separately for each
   proposed capability. No public activation by configuration or trial data.

## Tasks

- T1 (1–3, 6) investigate identity, authorize and recover exact grants, 2af9316 and the host follow-up.
- T2 (4–7) guard the ledger and isolate correlated commands, 2af9316.
- T3 (1–8) integrate offline and review, 2af9316 and the host follow-up. Public qualification remains BLOCKED.

## Log

The operator requested B6A before B6B and reuse of existing authentication.
The default stateless FastMCP HTTP server and its stdio alternative have
no verifier. The installed SDK supplies authenticated request context.
The HTTP bridge credential authenticates a different connection. A synthetic
restore of both B5 files in place allowed a duplicate reservation. A Node
batch routed two correlated replies to the last function declaration.
These reproductions define the rollback and concurrency faults above.

### Findings and decision

The default server in `src/packet_tracer_mcp/server.py` binds FastMCP to
loopback with stateless HTTP or uses stdio. It configures neither a token
verifier nor an authorization server. The public surface selector chooses
tools. The PT bearer authenticates the simulator bridge. The private Windows
owner controls a lab session. None identifies the remote MCP subject.

Reuse the installed MCP Python SDK 1.30.0 authentication middleware.
Require the exact stateless HTTP host, authenticated request, matching
session manager and token context, pinned issuer and resource, live expiry,
subject and client. This follows the [MCP authorization
specification](https://modelcontextprotocol.io/specification/2025-11-25/basic/authorization).
The host verifier remains responsible for token validity. Request metadata,
presentation of a token alone, loopback origin and stdio supply no mail
identity. Older SDKs without the required fields remain outside this path.
No new password database, issuer or global authentication change is needed.

The SDK can discard unexpected arguments and echo malformed inputs in a
validation error. The opt-in `MailHost` checks raw arguments with `decode_mail_call`
before FastMCP coercion. It returns a fixed refusal for invalid input
and exceptions. Supply canonical HTTPS issuer and resource URLs and an
existing SDK verifier. This host starts no listener on construction, carries
no default credentials and registers no public tools. Its in-memory tests
replace only external dependencies. The original MCP server stays unchanged.

### Offline checks

| ID | Rule exercised | Evidence |
| --- | --- | --- |
| B6-01 | Two simultaneous subjects, refreshed token, missing verifier, expiry, wrong resource, forged metadata and foreign host | `tests/test_sp3b6_identity.py` |
| B6-02 | Current host policy indexed by principal, deployment and operation intersects SDK scopes. Bind sender and recipient account hashes to the two original setup clients. Require both accounts for baseline and observation, and separate status permission | `tests/test_sp3b6_authorization.py`, `tests/test_sp3b6_integration.py` |
| B6-03 | Recover a byte-pinned grant with a fresh identity on a new host. Revocation, missing files and changed bindings deny access. A status lookup needs no simulator or secret resolver | Same tests, plus subprocess ledger reopen in `tests/test_sp3b6_store.py` |
| B6-04 | Rewrite both ledger and pin in place to a consistent older snapshot. A separate witness refuses that head. Missing, ambiguous and interrupted updates fail closed | `tests/test_sp3b6_store.py` |
| B6-05 | Reserve before handoff. Block further reservations on that guarded ledger while a row is unfinished or dispatch is UNKNOWN, including after restart. Separate callbacks within one webview batch, preserve the shared receiver, refuse late results | `tests/test_sp3b5_queue.py`, `tests/test_sp3b6_store.py`, `tests/test_sp3b6_integration.py` |
| B6-06 | Synthetic bearer, bridge token and simulated payload credential excluded from logs, recovery files and returned diagnostics in the exercised paths | `tests/test_sp3b6_identity.py`, `tests/test_sp3b6_integration.py`, `tests/test_sp3b4_lifetime.py` |
| B6-07 | Concurrent processes compete for operation, physical sender and message under an exclusive transaction. One may reserve | `tests/test_sp3b6_store.py` |
| B6-08 | Default catalog by exact build and transport, existing four-input setup, both public tool lists and strict argument shapes | `tests/test_sp3b6_surface.py`, `tests/test_service_tools_surface.py` |

The integration test uses a synthetic verifier, in-memory HTTP requests to
the actual SDK, a real loopback PT bridge and simulated handoff. A second
host loads the same grant and status. It sends no second command. These
checks establish offline viability only. They do not measure native effects.

### Operating boundary

Provision one guarded ledger per protected execution domain, shared by
all cooperating processes. The independent authority must commit the next
head only if the previous head still matches. It advances before SQLite
commit. A mismatch preserves uncertainty and stops the operation. Hold
the session on UNKNOWN or unavailable history. Never reinitialize the
store to resolve this condition. The reference SQLite witness demonstrates
the protocol. It requires protection outside the ledger and pin restore
set. Restoring the witness as well can undo the protection.

Host policy independently pins the approved record and must enforce
expiration and revocation. Only the operator issues a grant. The private
record includes the synthetic message reference, which can reconstruct
test content. Keep it private. The host must retain ownership of the
original session through any unresolved transfer, check the live guard
before every read and effect, and refuse a mismatched setup. Retention
of an unresolved operation cannot recall bytes already handed to PT.

### Independent public decisions

| Capability | Decision at this boundary |
| --- | --- |
| `pt_apply_enterprise_services` paired configuration | SUPPORTED on the existing measured HTTP setup path for 9.0.1.0858. No new behavior grant |
| `pt_request_mail` dispatch | BLOCKED. Send action and SMTP verification remain UNKNOWN |
| Server delivery observation | BLOCKED. The server delivery key remains UNKNOWN independently of SMTP dispatch |
| `pt_mail_status` | BLOCKED. No independent public authorization and qualification record |
| POP3 retrieval and end-to-end receipt | UNKNOWN in the default catalog |

Before B6B, provision a real verified issuer and resource, a current
operator policy and an independently protected witness. Verify ownership
through unresolved handoff. Then qualify each proposed public mode with
the default catalog, including loss, restart and cleanup. The
[proposed contract](../../architecture/sp3b4-service-contract.md) remains
unchanged. The private SP-3B.5 run cannot qualify the new public path.

### Review and recovery

Claude Opus 5.6 via Muejeje reviewed the B6A implementation at `2af9316`
statically, job `d4d203be-1a7b-4b91-a1dc-f12d2c40a053`. It ran no tests.
We reproduced a stored result disclosure through a repeated authorized
submission after status permission was removed. The follow-up requires
both current submission and status rights for replay, including a caller
that loses a reservation race. An initial submission may still return its
own outcome. The explicit host, replay correction and clock fixture change
postdate that review.

Access BLOCKED says nothing about a prior send. On a lost reply, missing
witness, pin mismatch or changed volume identity, keep the operation and
session quarantined. Preserve all files and the authoritative head. Check
the original storage mount and policy and reconcile against the independent
history before any further use. Never restore the witness from local state,
clear the pending row or resend to discover the outcome.

An affected Linux run exposed a pre-existing SP-4 clock-sensitive test.
The original launch hash still matched. Later writes were timestamped
0.99 seconds before the simulated process birth. Moving the verifier clock
back one second reproduced the refusal on the second claim. Anchor the
fixture birth two seconds after its synthetic opening, one second after
the reservation. The same injected clock shift then reached the expected
exclusive-creation refusal. Production chronology checks are unchanged.
