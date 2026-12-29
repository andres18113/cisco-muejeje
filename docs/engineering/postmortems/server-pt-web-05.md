# Server-PT crash during WEB-05

On 25 December 2026, two isolated attempts to observe an HTTP request with
HTTP disabled stopped in Packet Tracer 9.0.1.858. Neither reached that request.
The application showed a crash dialog. A Windows process can still respond
to window messages in this state. The two runs lost their bridge observations
and could not verify restoration inside the lab. No mail operation ran in
either experiment. The stopped attempts provide no evidence of rejection.

## What happened

All times are Bogotá time. The timestamps of saved observations bound when
the controller lost contact. Windows logged its events later.

| Time | Observation |
| --- | --- |
| 18:48:35 | C01 verified an HTTP marker and client release, then reconfirmed both listeners. |
| 18:48:44 | The combined HTTP disable and server state check returned no observation. |
| 18:56:54 | Windows event 1000 for PID 41184 followed handling of the diagnostic dialog. |
| 19:04:44 | C02 read both listeners enabled before any client request. |
| 19:04:47 | The HTTP setter evaluation completed. That acknowledgement alone cannot establish the new state. |
| 19:04:54 | The following identity, flags and page evaluation had no result. |
| 19:15:15 | Windows event 1000 for PID 26952 followed dismissal of the second crash dialog by the operator. |
| 19:16:22 | Neither Packet Tracer process remained. The later mailbox census found zero pending commands and no campaign lock. |

Both Windows events name `PacketTracer.exe`, exception `0xc0000005` at
offset `0x19ae2c4`. The exception records of both local dumps indicate a
read near address zero. The two Packet Tracer logs each contained 128 encoded
records. There is no symbolized stack tying the fault to a particular call.
The dumps remain local. The event times cannot pinpoint the original fault.

## Cause and contributing decisions

The experimental read tried both page handles after asking HTTP to stop.
Shared storage made it tempting to treat both handles as equally readable.
It establishes no such guarantee. A native access violation can terminate
the process before JavaScript catches an exception.

C02 removed client traffic and separated the setter from the read, but
retained the same risky getter. We changed the order without comparing all
calls in the failing evaluation with the earlier successful controls. That
made the second failure avoidable. SP4-P04 observed flags and fetched HTTPS
after disabling HTTP. E1 used the enabled HTTPS handle successfully in that
state. Those observations make a disabled HTTP page read the leading
suspect. A delayed effect of the toggle or another call in the combined
read remains possible. Reproducing that getter would expose the lab to
another crash without changing the prevention rule.

## Preventive controls

The controller must require an exact boolean true from the selected handle
immediately before accessing its page. Use `isEnabled()` for HTTP and
`isHttpsEnabled()` for HTTPS. Never use a sibling flag as permission.
Do not enable a listener to check it. Retain the difference between a
pre-write refusal, a write with an unobserved result and a direct
contradiction. No automatic retry follows a missing mutation result.

The audit compared SP-4 `7bc81bb` and SP-3 `ec53fc1`. Search tracked
source, scripts, the extension and tests for both native member names,
including bracket notation and references without a call. Inspect the
surrounding generator and callers. Classify documentation, test doubles,
recorded scripts and local tools separately.

| Active generator | Page access | Protection |
| --- | --- | --- |
| `enterprise_service_runtime._family` via `_mutation_lines` | One getter expression used twice and one setter | Separate checks before the pre-read, setter and post-read |
| `enterprise_service_runtime._verify_direct` | One getter | Read only if the selected flag is true |
| `service_qualification_probes._cell` | One getter | Check each named handle independently |
| `service_qualification_probes.write_index_marker` | One setter | Both pre-reads complete and both flags rechecked before the setter |
| `service_qualification_probes.prepare_marker_page` | Two setters and one getter expression | Require both listeners initially and guard individual accesses |

The eight expressions are in two modules under
`src/packet_tracer_mcp/infrastructure/execution/`. No other caller was found
in the 477 tracked Python and JavaScript files under `src`, `scripts` and
`EXTENSION` at the audited tips. This is a source audit. It does not cover
compiled vendor binaries or arbitrary code supplied to a raw execution tool.
The local C01 and C02 scripts remain historical artifacts. Their one-shot
attempts are spent. Never reuse those scripts or copy their reads into new
controls.

In future reviews, compare the post-toggle calls with a successful native
trace before approving another run. Check the switched-off listener with
flags and an isolated client. Require client ownership, actual protocol
mode, fresh content, expected server, and confirmed release. No-response
windows are inconclusive. Retain the full safe observation and stop on a
lost state read. Verify workspace restoration twice and verify process exit
separately. No TLS or cryptographic conclusion follows from simulated HTTPS.

## What the follow-up verified

C03 used the file bridge on source `ec53fc15506d7313658d79ec61ba261e5c93e068`.
It published one fresh page with both listeners confirmed on. It never used
a server page getter. The same production client reader ran in a private
disposable lab. Each request had its own temporary client. The run verified
the server address, observed the selected protocol and released all four
clients.

| Request | Listeners | Fresh marker | Finding |
| --- | --- | --- | --- |
| HTTP positive | Both on | Yes | Verified |
| HTTPS positive | Both on | Yes | Verified |
| HTTPS after disabling HTTP | HTTP off, HTTPS on before and after | Yes | Verified |
| HTTP after disabling HTTP | HTTP off, HTTPS on | No | Inconclusive within the deadline |

The third request establishes that the enabled HTTPS listener still served
the expected content in this configuration. It does not prove that every
listener transition is safe. The last request established no successful
retrieval. It cannot establish an explicit rejection. The process retired
normally after two matching semantic restoration checks. Packet Tracer may
retain a backend-managed power distribution device. The restoration rule
checks semantic devices and links separately from that device.

C03 completed 113 calls in 2.40 minutes. Startup and measurement took
1.82 minutes, cleanup 0.08 and retirement 0.50. The lab recovered without
restarting the earlier topology. Twelve offline cases checked the selected
process and native method, content readback, retrieval by address and by
name, freshness and release across distinct and aliased handles. Deliberately
swapping the two process mappings broke all twelve cases.

## Evidence retained

No historical archive was edited. Local verification covered the following
manifest entries. These are records at their original source revisions.
The earlier E1 and E2 public results remain applicable to their measured
build, workloads and file transport.

| Record | Members | Interpretation |
| --- | ---: | --- |
| Q batch at `0850de3` | 14 | Historical HTTP-off timeout without a same-mode positive |
| SP4-P04 | 65 | HTTPS marker with HTTP on and off |
| SP4-E1 and SP4-E2 | 68 and 89 | 22 fresh web retrievals including routed HTTPS |
| WEB-C01 and WEB-C02 | 56 and 53 | Stopped before the negative request |
| C01 recovery | 10 | Exit observed separately |
| SP3-P01 | 63 | Independent mail control, outside the crash sequence |
| WEB-C03 | 93 | Three fresh positive results, one inconclusive control |

C01 and C02 ran at `a82e9d0`. Keep their original archive manifests
`2060e82bd2a6cc06c94c254c0fc75bf31a06d192d8a548f296a8e1943e898140` and
`7dba9c87d8d57f13a2ac31ad6b960f89b90c539a95843b6012d0fbd2e462e39c`.
The [C03 observation extract](../../reference/server-pt/evidence/sp3-controls/c03.json)
includes its original manifest. Run
`.venv/bin/python -m pytest -q tests/test_sp3_native_records.py tests/test_web_listener_isolation.py`
to verify the selected records and the independent listener regression.
These checks use no live bridge.
