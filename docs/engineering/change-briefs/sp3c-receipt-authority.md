# SP-3C independent A1 operator authority

Base `35b4443babd290c787fb5c464aa40f154f28b17a`. Risk L for private
authorization, custody and evidence. Bind one existing forward A1 approval
to the maintained receipt session. Exclude provisioning, grant creation,
routed pairs, replies, public tools, recovery, deployment and LIVE execution.

Native reader increment, base `79f597b33eaea431e61f1801c37f8f99b1bac976`.
Risk L. Complete the independent native read port after revocation. Keep
the approved order, supervisor, ledger, workspace and release rules.
Exclude provisioning, release, new endpoints, retries and LIVE use.

## Specs

1. The supervisor supplies a typed, time-limited order, the clean source
   identity, operator identity and original external head independently of
   the worker. Require the actual private A1 sender, recipient, accounts,
   scope, grant, campaign, ledger and resource. Test substitution, stale
   history and impersonation before any authorization.
2. Adapt the private OS pipe and GitHub witness. Start from one root and
   admit only the two SMTP and two client transitions, in order and against
   the exact previous head. Never initialize, retry, reset or replace a
   witness. Test out-of-order operations, ambiguous writes and drift.
3. Issue only request, before and after in sequence with distinct temporary
   authorizations pinned to the original grant. Limit both readers to status
   and the original delivery digest. Remove owned tickets on all exits.
   Reject stale identity, expiry, cancellation, replacement and interrupted
   revocation. Keep bearer data out of files and errors.
4. Compare the exact canonical SDK delivery to an independent native read
   of the committed witnessed operation before granting client effects.
   Reuse the product projection and sealed receipt store with read-only
   SQLite. Test mismatched reports, pending writes, substituted files and
   changed heads. Exercise the SDK with the real store and synthetic IPC.

5. Only the authenticated WSL supervisor may initiate the built-in
   verifier. Start one fixed native Python module on the pinned clean
   checkout with a private, bounded stdin frame and no user arguments.
   Exclude arbitrary environment, child diagnostics, bearer, access
   directory, paths and commands. Verify rejected bindings, timeouts,
   process status, shape, changed source and OS ownership.
6. On the same native host reopen only the A1 grant named by the existing
   order. Verify the exact order seal including its original head, rights
   and expiry before reading the committed ledger against the current
   independently verified head. Bind the canonical reply to a new challenge
   and the entire request. Test substitution, replay, timing and stale
   evidence. Fail with fixed stage codes and never reissue.

## Tasks

- Define the contract and initial faults for 1–4, `ab2493d3`.
- Integrate the owner, native read and worker adapter for 1–4, `6c9b199e`.
- Keep POSIX owner checks confined to Linux for 1, `04a32d8c`.
- Define independent native reader controls for 5–6, `00666a29`.
- Connect and check the native reader for 5–6, `e7c90060`.

## Log

The supervisor requested the missing private authority adapter. The external
witness moves before the local commit. Its value alone cannot establish
the delivery, and the seal includes native file identities. The operator
must supply an independently supervised native read on the original host.
A trusted local pipe carries only bounded requests and replies. The parent
retains the witness and transient permission. The supervisor retains all
lab and release decisions. No approval or evidence is inferred from tests.

### Private supervisor boundary

Both OS processes receive the same trusted `ReceiptOrder` independently.
It holds the existing `ReceiptApproval`, source commit and tree, Windows
subject digest and original 32-byte witness head. The scope must match
the private forward A1 fixture. Use the existing GitHub branch convention
and fixed issuer, client and HTTPS loopback resource. The authority lasts
at most 600 seconds, with a request ceiling of 240 seconds and a 100-second
ceiling for each status reader. Only the request has SMTP permissions.

On WSL the operator enters `supervise(order)`. It passes each
complete private request line to the returned handler's `reply` and sends
the response only to the same child. Leave the context on EOF, timeout
or a pipe error. The approved Windows worker calls
`run_authorized_receipt(order, storage, lab)`. The independent reader
executes `read_native` on the original native host. Existing trusted
supervisors can still inject `native(order, head, observation)`. The worker must
remain blocked while this separate verifier checks the pinned head and
committed delivery or final observation. No worker-supplied path, callback
or self-attestation can substitute for that execution. The supervisor
retains responsibility for subprocess ownership, private framing, deadlines
and termination of the SDK worker. Provisioning remains external.

### Offline checks

The initial contract lacked an adapter. Further failing cases reproduced
expiry during a source check, changed ticket permissions, missing framing
and an independent read without a principal check. Tests also cover a
lost grant reply, changed remote head, duplicate fields, replaced storage,
unsettled SQLite sidecars, tampered reports and three revocations. A first
test collection needed its existing setup fixture imported explicitly.
The combined authority, operator-session and receipt-store selection
passed 221 tests with a synthetic OS, in-memory SDK transport and remote
witness double. Real SQLite and the product projection checked the records.
Ruff and Mypy for Linux and Windows targets passed on all four Python
files after making the platform branch explicit.

No external review, gate, hosted CI, GitHub call, Windows run or LIVE
operation was performed. The local single-branch clone has no cisco/main.
Cross-process native verification, OS access controls, timing, actual remote
continuity and host outcomes remain unverified.

### Independent native process

The operator requested a maintained, temporary reader instead of a
deployment-specific script. The existing trusted parent owns the order
and pins the live head before and after the call. At this point the SDK
access has been revoked. No send authority, policy path or message
credential crosses this second pipe. Retain the original injected reader
contract for existing supervisors. The built-in reader uses the current
Windows qualification checkout and the scope's private native storage.

A dedicated PowerShell invocation starts the checkout's Python with
`-E -s -B` and a restricted environment. The reader accepts one frame
of up to 4 KiB from the supervisor over stdin. It reloads the original
grant by pin and checks the reconstructed order, including its seal,
against that frame. Storage resolves only to the private A1 directory
under the local qualification root. Native principal, checkout, tree,
file identities, receipt, current head and expiry must all agree.
The reply binds the request and its fresh nonce to the canonical report.
The digest checks correlation. Trust depends on the private pipes and
the OS and checkout checks. The parent rejects late replies after
45 seconds or the remaining approval lifetime, whichever is shorter.

On refusal the parent retains only a fixed `A1_NATIVE_` stage. Host,
frame, source, grant, order, expiry, ledger and answer failures have
codes 20–27 respectively. The parent also distinguishes process failure
and timeout. No output on an invalid frame is accepted as evidence.

At `e1e4a2a` the missing reader and required callback failed the new
controls. A separate environment fault then exposed an inherited
variable. At `d424703`, 78 tests in the authority and reader modules
passed on Linux. The synthetic subprocess exercised three independent
reads after revocation, the empty frame (21), altered orders and answers,
expired authority, interrupted execution and replay. Ruff checks and
formatting passed. Mypy passed for Linux and win32 targets on the four
changed Python files. This verifies neither native Windows execution
nor WSL interop, GitHub continuity, timing or LIVE client effects.
