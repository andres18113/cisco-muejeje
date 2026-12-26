# SP-3 partial observations and SDK termination

High risk on `feature/server-pt-sp3-mail`, from clean
`3e512de5b978f7adda51d7172558b0cae07aeeac` in cisco-muejeje. Incorporate
SP-4 through `3656667f1597207ccb80b85e6c4dad2a3be91357`. The user prioritized
session safety, SP-4 integration, independent mail evidence and the SDK
termination contract. No new LIVE allocation, public grant, listener,
credential access or automatic resend.

## Specs

1. Preserve the original FAILED Java-02 record and verify later absence
   with the original launch identity, two independent process readings,
   pending files and campaign lock. Absence gives no native release time.
2. Preserve the SP-4 evidence, fixed transport binding, HTTPS identity
   checks, typed DNS and document navigation. Compare the merged tree
   with both parents and rerun both offline suites of affected cases.
3. Keep configuration, dispatch, delivery observations, retrieval and
   authentication separate. Require mail to use a defined mode. Test
   that an out-of-scope mode yields no executable plan, even with a
   candidate catalog. Preserve no-send configuration and valid default
   and explicit message pairs.
4. Exercise the installed Java implementation offline. Separate the local
   shutdown flag, detached connection, remaining factory entries, worker
   lifetime and remote release. Inject close faults. No probe may turn an
   unconfirmed native release into permission to continue.

## Tasks

1. Spec 1. Bind the later Windows observations to the held attempt.
2. Spec 2. Merge reviewed SP-4 changes and replay sealed records.
3. Spec 3. Define the partial matrix and prevent accidental sends.
4. Spec 4. Verify the Java postconditions and preserve the native limit.

## Log

### Recovery and evidence

The original [entry order](server-pt-sp3-entry.md) remains historical.
Follow-up runs on its source commit above used tree
`a1bbe5fe46af3a8a46cd56a1703a8f3e5369d841`, Windows Packet Tracer
9.0.1.0858, and separate authenticated HTTP lifecycles. All times below
are minutes from opening through the closing census, rounded separately.

| Attempt | Launch | Setup | Probe | Restore | Retirement or hold | Total | Outcome |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| SP3-DISCOVERY-02 | 0.331 | 0.223 | 0.076 | 0.180 | 0.631 | 1.442 | INCONCLUSIVE |
| SP3-JAVA-02 | 0.328 | 0.220 | 0.265 | 0.005 | 0.012 | 0.830 | FAILED |

The Workspace List probe stopped for focus, returned no node data and
verified restoration. Java reported an owned endpoint and a matching
port. The factory returned. The helper never reached peer-authorized
reads. The supervisor saw helper exit and no active peer. It withheld
restoration and sent no close to Packet Tracer. Two processes remained.
The raw stage `READY_UNKNOWN` identifies the SDK readiness phase and
an unconfirmed release. It cannot identify the failing condition.

The later Windows census read the PID from the recorded launch. The
log retains the closing digest and absence flags, omitting raw identifiers.
On 26 December 2026 at 05:00:53.716 UTC and 05:00:57.358 UTC both
readings found the original PID absent, zero Packet Tracer processes,
zero pending files, no campaign lock and no observation errors. Absence
VERIFIED. No termination request was necessary. Exit cause, time and
prior in-session SDK release remain UNKNOWN. No campaign was reopened.

| Private local record under `data/services/sp3-tools/` | SHA-256 |
| --- | --- |
| `sp3-discovery-02.sha256` (30 files) | `767fd6c7ea0c2458d9051b52c686533d6f5309d884b726641049e6b0cc5aecab` |
| `sp3-java-02.sha256` (21 files) | `9d846e1438d711c9e31d2a0a93c33b8b30c20dff902e438432f447d5b16117b3` |
| `sp3-java-02/closing.json` | `a67e0aae6b7b67bb27458a0e49b34e4aa814d0b1e2d36d279d47665cb523d866` |
| `sp3-java-02-supplement.log` | `4cfcd663c9f85f5b5c8ebeb3e785a72669323b90bc90dbff93d3c9fd353fb4c2` |

The local copy of the census command was saved after the reading as
`sp3-java-02-supplement-command.ps1`, SHA-256
`300eb8863c528ae8e2ca75c23762f8b590be38e8b81a5267c3f17a44bccc4b87`.

### What can be evaluated independently

These are separate assertions. None grants the public mail capability.
Use one authenticated HTTP execution for secret-bearing operations and
the same deployment's identity for separate file-only DNS, web or native
DHCP checks. Never switch channels inside an execution. Use secret
references only. Do not persist credentials, raw mailbox content or
provider diagnostics.

| Scope | Minimum evidence | Limit and executable control |
| --- | --- | --- |
| MAIL-01 to 03 planning | Client and account identities, server address, site path, explicit pairs or deterministic ring | Offline plan only. `test_service_mail_compiler.py` |
| Configuration | SMTP and POP3 flags separately, domain, account existence and exact client non-secret fields | Existing account password UNKNOWN. No authentication credit. `test_service_mail_script_harness.py` |
| Credential boundary | All references resolved before effects, authenticated HTTP only and sanitized responses and records | A file invocation or missing secret must stop before E5. `test_sp3_bridge_privacy.py` and `test_service_mail_integration.py` |
| MAIL-01 to 03 dispatch | Per-pair operation identity, reservation, fresh nonce and observed outcome | A send callback alone earns no delivery credit. `test_sp3_send_reservations.py` |
| Server delivery evidence | One exact match on sender, recipient, subject, nonce and full body in the intended mailbox | A partial scan cannot prove uniqueness or absence. A server copy cannot prove client receipt. `test_service_mail_observation.py` |
| MAIL-04 authentication | Separate SMTP and POP3 controls with intentionally invalid credentials | P04 SMTP 11 and P05 POP3 9 establish non-success in those executions only. The exact cause remains UNKNOWN. |
| MAIL-05 nonexistent recipient | Independent account absence and no exact delivery proof | P06 returned SMTP 2 despite missing recipient. No delivery credit. |
| MAIL-06 stale or lost result | Reject earlier identity, duplicate, unknown dispatch or incomplete observation | Never resend automatically or release an uncertain reservation. `test_sp3_mail_replay.py` and `test_sp3_batch_runtime.py` |
| Recipient retrieval | Independent target PC and account, exact fresh message after fetch, no stale or duplicate result and safe cleanup | P01 callback lacked recipient identity. P07 recorded 16 empty client readings over 31.006 s. Retrieval UNOBSERVABLE. P1 BLOCKED. |

See [sealed control extracts](../../reference/server-pt/evidence/sp3-controls/README.md)
and `tests/test_sp3_native_records.py`. Results apply to the recorded
sources. An isolated planning check cannot qualify inter-site mail.

### Java termination

The offline fixture uses installed Cisco framework 9.0.0.0 with SHA-256
`34f40bc053a436fca33ffa1502410466a978cbe8d6474b5ed884ddc224adb8b1`.
The bundled Javadocs for `PacketTracerSession` and
`PacketTracerSessionFactory` describe local close and possible I/O
failure. They supply no remote acknowledgement or callback-drain deadline.

| Check | Observed implementation | Interpretation |
| --- | --- | --- |
| `isShutdown()` | During both reader stop and transport disconnect the flag was false on normal close and true on emergency shutdown. Both still had the connection attached. | Local flag only. It can precede disconnect. |
| `isConnected()` | On return from normal close the connection was null. The getter dereferenced it and threw `NullPointerException`. | Unsafe post-close check on this version. |
| `openSessionCount()` | Direct and factory close retained the seeded entry. The count stayed one. | List size, unsuitable as a release condition. |
| `connection()` and event manager | Normal close detached both references. A held local interrupt notification kept the actual event manager alive until the fixture released and joined it. | Detachment cannot establish quiescence. |

A failed disconnect-message write produced the same local state as
normal return. A synthetic transport that threw on disconnect propagated
the exception and retained the connection. Record the attempted close,
return or exception, local state, bounded worker termination, helper exit,
socket census and native release independently. With a retained factory entry, the old zero-count
check could never signal a successful release after opening. Static
inspection with `javap -c -p` of `com.cisco.pt.ptmp.impl.PacketTracerSessionImpl`
shows `close` clearing the connection at offset 123 and setting the
flag at 135. `isConnected` dereferences the field at offset 4.
Emergency shutdown sets the flag at offset 10 before disconnect at 74. Native release is UNKNOWN.

The test uses unmodified close methods with simulated dependencies in
an isolated JDK 17 process. The fixture skips both network-opening
constructors through the JDK serialization constructor and uses reflection
on version-specific fields. Neither technique belongs in the product.
No SDK negotiation, Packet Tracer process or native subscription participates.

The revised private probe distinguishes readiness, peer permission and
read failures. Its independent close result distinguishes a thrown
close, unset shutdown flag, unreadable local state, attached connection
and local detachment. A denied permission check confirmed the test JVM
could not open the target socket. No socket was created. The ordinary
session fixture observed a connected reference before invoking close. The old operator is bound to the earlier
inventory. Do not pair it with a new helper, promote a local observation
to confirmed release or retrospectively regrade Java-02.

To reproduce, supply the installed `JAR` and a `LIBS` directory with
the four local Commons jars for codec, collections, lang and logging.
Use JDK 17 on Linux. The test policy grants no socket permission.
The JDK reports its security manager deprecation warning.

```bash
out=$(mktemp -d)
javac -proc:none -Xlint:all -Werror -cp "$JAR" -d "$out" \
  scripts/sp3/BlankProbe.java tests/fixtures/sp3/{ProbeTest,SessionCloseContract}.java
for test in ProbeTest SessionCloseContract; do
  timeout 12s java -Djava.security.manager \
    -Djava.security.policy==tests/fixtures/sp3/local.policy \
    -cp "$out:$JAR:$LIBS/*" "$test" || exit 1
done
```

### Offline verification

SMTP with `state_only` previously compiled two sends for a two-PC ring
and one with an explicit pair. That mode belongs to DHCP. The compiler
now refuses it for SMTP and POP3 with `EMAIL_MODE_INVALID`. Four plan
cases and two candidate-catalog integrations reproduced the problem.
The corrected checks cover required and optional services and verify
composition refusal before any device action. Only SMTP
`configure_only` suppresses sending. Setting the POP3 mode alone does
not control the sender. No default catalog grant changed.

Twenty-one Java helper cases and nine SDK checks passed with sockets denied.
The earlier helper failed the injected post-close accessor check. Old
evidence stays bound to its original sources and checks.


### Integration record

SP-4 pull request 2 merged at `3656667`. Its tree matched the tested
`3e61e8b` exactly. The maintainer authorized local checks while GitHub
declined to start the job for account billing. Linux passed 10,599 cases
and Windows passed 10,600 across two disjoint shards. The two test-only
changes retain the real filesystem redirect test without Windows link
privileges and correct a simulated clock that previously mixed host
and fixture time.

SP-3 commit `644780a` delivered the mode guard and the first SDK checks.
Merge `bb49d96` retained both navigation sections. The SP-4 resolver,
frozen work order and sealed web records matched main. All 796 affected
cases passed on Linux after integration. The follow-up SDK diagnostics
are separate from the immutable Java-02 operator inventory.
