# Server-PT observation extracts

These are read-only extracts of six local archives. Each JSON file contains
the original manifest lines and selected native payloads. The original
command streams, tools, process diagnostics, paths and unrelated device
records remain local. No password, bridge token or real mailbox is needed
to replay the observations.

| Extract | Attempt | Full archive files | Included payloads |
| --- | --- | ---: | ---: |
| [p01](p01.json) | Positive SMTP and POP3 pair | 63 | 16 |
| [p04](p04.json) | Incorrect SMTP credential | 62 | 14 |
| [p05](p05.json) | Incorrect POP3 credential | 64 | 16 |
| [p06](p06.json) | Missing recipient, stopped | 62 | 14 |
| [p07](p07.json) | Listener-free mailbox window, receipt UNOBSERVABLE | 78 | 31 |
| [c03](c03.json) | HTTPS with HTTP disabled | 93 | 13 |

All listed files in the six local archives were checked against
their SHA-256 manifests before extraction. The repository replay checks
each complete manifest against its pinned digest and checks the included
payloads against their individual entries. The manifest uses LF and a
final newline. Native payloads use sorted keys, two-space indentation,
ASCII escapes, CRLF and no final newline. The replay reconstructs those
bytes in memory. A hash proves consistency with the pinned bytes only.

Run `.venv/bin/python -m pytest -q tests/test_sp3_native_records.py`.
The replay checks the attempt and transport, phase observations, semantic
workspace restoration, process exit and mailbox census. The mail assessor
handles the recorded single-poll sequences. A summary flag cannot replace
the underlying observations. P07 has a separate replay that checks the
binding, exact server copy and 16 empty PC reads. The two Q0 replays
exercise earlier HostPort controls only. See the
[P0 decision](../../../../engineering/change-briefs/server-pt-sp3-mail.md#p0-receipt-and-release),
[incident](../../../../engineering/postmortems/server-pt-web-05.md)
and [mail findings](../../../../engineering/change-briefs/server-pt-sp3-mail.md#incident-and-mail-controls).
