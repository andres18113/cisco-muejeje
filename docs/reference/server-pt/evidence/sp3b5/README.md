# SP-3B.5 private SMTP authorization and replay

**VERIFIED** for one private A1 execution on 26 December 2026. **BLOCKED**
for independent public SMTP and server delivery. The public operation here
was paired, silent configuration through `pt_apply_enterprise_services`.
The private operator then disabled POP3 and submitted one synthetic message.
[Proposed public contract](../../../../architecture/sp3b4-service-contract.md)
and [change brief](../../../../engineering/change-briefs/server-pt-sp3b5.md).

## What the lab observed

The [sanitized record](sp3b5-a1-01.json) covers Windows Packet Tracer
9.0.1.0858, a locally owned authenticated HTTP bridge and two PCs on the
same VLAN. Setup run `2026-12-26T16-51-39Z-cc2304c7` supplied six actions,
four fresh checks and two configuration observations. Both mailboxes
were empty. SMTP was enabled and POP3 disabled at all four subsequent
listener checks, including those around dispatch.

| Check | Result | Scope of the observation |
| --- | --- | --- |
| SMTP dispatch | VERIFIED | One request with a correlated attempted call and boolean return |
| Server copy | VERIFIED | At 3.45 and 5.39 seconds after submission, one exact match in the target account and zero items in the other account |
| Server delivery | VERIFIED | Both dispatch and copy were verified for the same order, sender, recipient, subject and content |
| Changed endpoint, simulated foreign principal and foreign lookup | BLOCKED | The altered request and both foreign accesses were refused |
| Authorized status and repeated request | VERIFIED | Reopened ledger returned the three original outcomes with zero additional bridge calls |
| SMTP credential validation | UNKNOWN | No independent authentication result |
| PC receipt | UNOBSERVABLE | No POP3 fetch or client listener |
| Closure | VERIFIED | Two blank realtime observations, owned process retired, empty exit census and no release findings |

A later duplicate remains possible. The foreign identity was an injected
digest in the private adapter. The operator identity came from the Windows
process token. No second Windows account was used. After retirement a fresh
Windows process reopened the same ledger, reconstructed the original grant
from private evidence, read all three VERIFIED outcomes and found exactly
one settled row. That check used no running Packet Tracer instance.

Total time was 2.54 minutes. Launch and retirement together took 0.89,
fixture and poll checks 0.02, baseline 0.03, deployment 0.24, public setup
0.32, readback 0.06, qualification 0.86 and restoration 0.12 minutes.
The limit was 30 minutes with five reserved for cleanup.

## Offline evidence and limits

- The real loopback tests force timeout, cancellation, delayed POST, lost
  POST and GET responses, expiry, restart and both orders of handoff.
  Only a locally owned bridge can revoke a staged command synchronously.
  Queue withdrawal cannot recall executable bytes after handoff. The
  generated send checks its PC profile and a wall-clock window of at most
  ten seconds. This assumes a trustworthy clock. Missing answers stay
  UNKNOWN. No live timing fault was injected.
- Concurrent and restarted callers share a SQLite ledger in a private
  directory. Operation, sender and message keys are consumed together
  before private effects. Pending reservations survive exceptions.
  The separate integrity pin detects a stale database alone. The operator
  must protect both files. Coordinated rollback of both files in place
  requires an external monotonic authority. Never reinitialize on failure.
- Setup tests alter provenance, service identities, check IDs and account
  mappings. The private grant binds the process and document, manifest,
  original setup digest, operator, endpoints, mode and synthetic message.
  The bridge bearer alone cannot confer that grant. A revoked caller sees
  BLOCKED while a reservation without a terminal result stays UNKNOWN.
  A private handler exception can lose its detailed reason. Preserve
  partial observations and treat the cause as UNKNOWN when this happens.

## Reproduction and provenance

The reviewed source was `050f6498b82219d173213ad2e0f6fb5e41ce6024`,
tree `5e713c45caf9a438c8175efba5f3da86726143a1`.
The private kit inventory SHA-256 was
`0d620d770a628572dde497426c2ff8a193f8f6e3b4062d48d1a1a4b795321a48`.
Claude Opus 5.6 reviewed the private runner and core changes statically
through Muejeje, job `ade6d6ba-f504-4c13-b224-5a32762d2372`. It covered
parts of the bridge, callers and tests and ran no commands. The operator
verified the source and inventory independently before launch.

The exact candidate passed the delivery gate, 1,343 affected tests on each
system and 140 rehearsal tests on each system. The first Linux suite
ended with signal 15 before reporting totals. A complete rerun had
11,129 passes and 23 skips. The later evidence and replay tests were
outside the preflight review.

All 58 original files were checked against the local manifest, SHA-256
`20c5883b6e9455b367394d09ae2a900a22e87a59c28151ab83d54bb010dfe81e`.
The setup record digest is
`a2dcb28e183193f17aa28df082e9845a2e4a7b7f4dc8b92ba53aed61a3b2dfeb`.
The export retains 41 native records and selected setup and verification
fields. The principal digest, ledger, pin and credentials stay private.
Synthetic content can be derived from the test nonce. Never return this
record as a public response.

Run `.venv/bin/python -m pytest -q tests/test_sp3b4_native.py` offline.
It verifies both archive digests, included native bytes and order bindings,
recomputes the message match, checks closure and rejects altered
authorization results. It cannot reproduce omitted private fields, native
execution or Windows identity from the export.
