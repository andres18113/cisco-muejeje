# SP-3C.4 offline mail fault matrix

Base `cdd007d80fe22d3936a0528316f9f299944f10e7` on
`feature/server-pt-sp3-mail`. Risk L for evidence and authorization.
Exercise the existing application, generated scripts and witnessed history
with synthetic inputs. Exclude production edits, native calls, transport
access, external credentials, real listeners, catalog changes and new
protocol assumptions.

## Specs

1. Inject distinct sender and recipient credential discrepancies. Check
   actual sender input in the private simulator and preserve independent
   dispatch, server, client and authentication outcomes. Replay existing
   sealed controls for protocol errors and the absent recipient.
2. Remove accounts, the SMTP listener or server at each boundary. Require
   both baselines, forbid extra dispatches and reject partial observations,
   including a fault after one exact reading. Keep the POP3-off control.
3. Exercise stale challenged replies and substituted profile endpoints.
   Generate a fresh wrong DNS answer through the typed DNS verifier for
   a mixed setup. Keep the direct-IP mail findings separate.
4. Reopen every generated submission under the original witnessed ledger.
   Read authorized results with setup and execution unavailable. Check
   replay, retained reservations, privacy and a reproducible test map.

## Tasks

- Run the existing controls and add the missing cross-boundary fault
  experiments in a self-contained test module (1–4, `36d97ada`).

## Log

The operational handoff calls for separate negative controls. Sealed
records already preserve the protocol-specific signals. The gap is their
interpretation alongside generated dispatch and durable observations,
particularly when the observation changes after approval or becomes stale.
The Node harness simulates effects and responses independently. Its
behavior cannot establish Packet Tracer semantics.

### Offline command clock

On `1ff6aaa7` the first-match recipient test observed one transport
handoff but zero simulated SMTP calls. The final report file timestamp
preceded the earlier message reservation by 677 ms and the dispatch
reason was `call_unconfirmed`. Moving Node's clock back 1.8 seconds
reproduced both this failure and the first-call failure in the SDK
lost-reply test on the previous implementation. The original SDK run
did not record clock readings, so its cause remains unconfirmed.

Keep the tests for account loss and lost replies independent of host
clock corrections. Give the synthetic issuer and Node one shared instant
per test. Retain real access expiry and independent monotonic budgets.
Exercise early and expired commands explicitly through the whole
synthetic transport. Keep the existing before-expiry check and raw
engine tests. No changes to production timing or LIVE evidence.

With the fixture pinned, all 28 focused cases passed both with Node
1.8 seconds behind and 12 seconds ahead. The explicit handoff test
delivers one script each at -1, 0 and +10,000 ms from issue. Only the
middle case records an SMTP call. The others observe no client claim
and retain the unconfirmed dispatch. The SDK test still loses the
answer for the reply after its effect and checks that the reply is never resent.

### Reproduction

Run from the checkout with Node and the local test environment. The files
named `native` replay sealed artifacts offline. The third command drives
the application under the default configuration catalog and the injected
authorized submission port. It does not register a new public capability.

```sh
.venv/bin/python -m pytest -q tests/test_sp3b_controls.py tests/test_mail_qualification.py \
  tests/test_sp3_native_records.py tests/test_sp3b_native.py tests/test_sp3b4_native.py
.venv/bin/python -m pytest -q tests/test_sp3b_census.py tests/test_sp3b4_monitor.py \
  tests/test_sp3b4_reader.py tests/test_sp3b6b_execution.py tests/test_sp3b5_engine.py \
  tests/test_service_mail_compiler.py \
  tests/test_service_runtime.py::test_dns_behavior_rejects_a_fresh_but_wrong_address
.venv/bin/python -m pytest -q tests/test_sp3c_mail_faults.py
```

| Control | Existing evidence | Added check in `test_sp3c_mail_faults.py` |
| --- | --- | --- |
| SMTP and POP3 credentials | `test_sp3b_controls` isolates P04 SMTP 11 and P05 POP3 9. Neither code identifies the cause. | `independent_credential_discrepancies` checks the transmitted sender value and stored recipient profile separately. It varies the synthetic send result independently of delivery. `credential_mismatch_remains_private_and_unverified` checks both paired setup records. |
| Missing sender or recipient | `test_service_mail_compiler` rejects unknown accounts. P06 acknowledged an absent recipient. `test_sp3b_native` preserves the unexpected sender mailbox change. | `loss_at_each_observation_boundary` removes each account after the profile, after the server baseline and after one exact sample. Missing observations cannot confirm delivery. |
| Listeners and reachability | `test_sp3b_native` replays OFF-02 and UNUSED-02. Both controls remained inconclusive. `test_sp3b4_native` separately verifies server delivery with POP3 off. | The same boundary test disables SMTP or removes the simulated server. The missing device only models unavailable observations. It cannot diagnose routing. |
| DNS and profile | `test_service_runtime` rejects a fresh response with the wrong address. The paired plan uses a direct IP. | `mixed_setup_keeps_wrong_dns_separate_from_mail` follows the contradiction into the typed client results while the direct mail readback remains verified. `hostname_cannot_replace_the_pinned_direct_address` changes SMTP and POP3 fields separately. |
| Challenge and replay | `test_sp3b4_monitor` checks bounded sequences and `test_sp3b5_engine` checks retained claims. | `prior_reply_is_never_a_new_read` substitutes a previous response for the next challenge. Every generated submission reopens the original witnessed history and checks duplicate and status projections with live ports unavailable. |

The current path resolves only the sender credential and performs no
POP3 retrieval. The recipient mismatch exercises the boundary of that
claim. P05 supplies the independent historical POP3 error. A positive
server copy alone cannot identify a password check or a client receipt.
The DNS control uses the mixed setup's web hostname. Native domain-based
mail, routed reachability and authentication remain outside these checks.

On Linux with Python 3.12.3 and Node 24.24.0 the three groups passed
169, 205 and 24 cases respectively. The new cases also passed alongside
the proposed receipt and recovery changes. Ruff, formatting and Git
whitespace checks passed. Both pre-existing credential discrepancies left
the paired run and service results partial, with the unverified password
limitations intact. None of the 21 generated submission cases inferred
authentication or client receipt.
