# SP-3B.6C single-operator mail host

Risk L. Start from clean `cc30e66abb85f055ca1fb58c1d79d430c109bb94`
in `cisco-muejeje` on `feature/server-pt-sp3-mail`. Bind one externally
authorized operator to the existing isolated mail host. Preserve the
[tool contract](server-pt-sp3b6b.md). No new issuer, user directory,
background service, setup changes, POP3 operation or catalog override.

## Specs

1. Accept only a pre-provisioned issuer record for the exact operator,
   client and audience. Use the SDK verifier. Check missing, wrong, expired,
   rotated and malformed credentials. No raw tokens in host files or diagnostics.
2. Apply an independent operation pin and explicit current rights. Recover
   an existing witnessed ledger only. Exercise scope loss, changed identity,
   revocation during execution, rollback, concurrent calls and restart.
   No automatic creation, replay, new message or witness replacement.
3. Keep the execution lease on ambiguous outcomes. Admit execution only
   under the original campaign claim and observed session. Require quiescence,
   readable settled history and confirmed cleanup before releasing a claim.
   Stored status makes no simulator or secret calls.
4. Reject observations when authorization consumes the deadline. Remove
   duplicate checks between consecutive samples while preserving current
   authorization before IPC and after every read. Measure guard counts.
5. Exercise the SDK client and default capability decisions independently.
   Check prior phases and exact source on both systems. No production grant
   from synthetic runs. Native qualification requires the real operator,
   independent witness and current owned deployment.

## Tasks

- T1 (4) correct and measure deadline and guard behavior.
- T2 (1–3) compose the single-operator verifier, policy, store and lease.
- T3 (1–5) exercise the public path offline, review and assess deployment.

## Log

The user requested the smallest local deployment preserving B6A protections.
The Linux environment and repository have no configured mail issuer or
independently administered ledger authority. Two folders on C cannot prove
that independence. The historical B5 launcher releases its campaign lock
in a finally block and changes POP3 state. Do not reuse that launcher.
The previous Windows measurement put source and process checks alone at
310 ms median. A clock advanced by the final authorization check reproduced
a positive result exactly at the deadline on the starting commit.

### Operating the host

Use one `OperatorMail` per owned lab. The deployment supplies the issuer
and HTTPS resource URLs, subject, client ID, approval directory, private
storage directory, ledger ID and independent witness. Mount
`operator.host.streamable_http_app()` at the approved resource through the
trusted HTTPS deployment. No listener starts on construction. Keep the
default MCP and PT bridge credentials separate.

The issuer or its trusted provisioning agent must publish current access
metadata in a protected directory outside the ledger restore set. The
host reads a single UTF-8 JSON object from `mail-access.json` there.
Keep the directory and file private on POSIX. On Windows enforce equivalent
access through the operator's ACL. Only the trusted provisioning agent
may update this file. Local checks cannot attest to Windows ACL policy,
external issuance or independent backup administration.

| Field | Trusted source |
| --- | --- |
| `owner` | `mail_owner(issuer, resource, subject, client_id)` using the verified issuer's exact claims |
| `ledger` | Pinned identity of the existing guarded ledger |
| `token_sha256` | SHA-256 of the high-entropy opaque MCP access token from the issuer, in lowercase hexadecimal |
| `expires_at` | Integer UTC epoch seconds no later than token and approval expiry |
| `scopes` | Issuer-authorized subset of `mail:dispatch`, `mail:baseline`, `mail:observe`, `mail:status` |
| `grant` | Independent operator pin from the original approved `MailGrantStore.issue` |
| `permissions` | Operator-approved subset of `request` and `status` for that exact grant |

The record is an external trust input. The verifier has no online issuer
introspection. Its validity depends on the authority atomically replacing
or withdrawing it on revocation or rotation. Keep bearer values, passwords
and bridge credentials out of that record. Without authoritative current
metadata the deployment must stay offline. The client cannot provide
the file, policy, issuer, paths or witness through the tools.

For dispatch, also supply the original `MailExecution`, `MailSession`
and writer `CampaignClaim`. The trusted observer is responsible for current
process, document, launch, topology and forwarding identity. The host
checks both lock and attempt marker. Use the [B6B examples](server-pt-sp3b6b.md)
for the two calls. A status-only restart omits all three live bindings
and uses the original ledger and pinned grant. Never issue on replay.

Stop accepting requests and drain the host before calling
`release_after_shutdown(confirm_cleanup)`. This method stops admission
and invokes the trusted cleanup check only for a held claim with settled
history. Confirm the original lab's actual cleanup before returning true.
The method rechecks history and ownership before releasing the lock.
Missing witness, uncertain transfer or cleanup retains the hold.
Do not clear pending operations or replace the ledger to recover.

### Checks and limits

- `tests/test_sp3b6c_budget.py` reproduced late admission and late credit.
  The clock now runs after the guard. The 16-read path uses 33 monitor
  checks plus 16 wire checks, down from 64 combined. The 15 eliminated
  checks represent about 4.65 seconds at the prior Windows median for
  process and source checks alone. This is an estimate, not a LIVE duration.
- `tests/test_sp3b6c_operator.py` exercises the official client, credential
  rotation, revocation while resolving a secret, status-only recovery,
  tampered and missing claims, policy fields and an uncertain post-read.
  Removing the attempt marker initially allowed a simulated send. Require
  the original recoverable reservation throughout the session.
- Two concurrent requests use a real loopback HTTP bridge and a Node
  simulator for the script engine and webview. The in-process FastMCP
  tests use temporary credentials, a reference witness and synthetic catalog
  grants only inside tests. The default catalog is exercised separately.
- No issuer or policy binding was found in the checkout or relevant Linux
  and Windows environment names. No independently administered witness or
  owned native deployment was identified. Default dispatch, observation,
  stored status and LIVE qualification remain BLOCKED. Existing setup
  support remains unchanged.

### Review and queued authorization

Claude Opus 5.6 via Muejeje read the candidate at `78ed241`, job
`33cec72f-c194-4cc8-8f34-e6e9069f11b5`. It ran no tests. We reproduced
a simulated SMTP invocation at the credential expiry instant, and a real
loopback bridge released queued bytes after the approval was withdrawn.
The correction postdates the review.

Each owned mail command now carries a local admission check in its
bridge slot. Immediately before collection, recheck the writer reservation
and original approval on the local filesystem. A refusal or exception
discards the command and the check. A positive check is still subject to
the queue deadline. The PT-side SMTP execution window also ends by the
credential expiry instant. Exercise these rules in
`tests/test_sp3b6c_operator.py`. Existing callers without the optional
check retain their original behavior.

Keep the approval stable through an operation. Even a change of scope
order or extension of expiry can prevent settlement and require operator
reconciliation. Renew between operations. The bridge cannot recall
collected bytes, revoke a native operation in progress or establish the
native clock from a local test. Preserve the hold on uncertain outcomes.
