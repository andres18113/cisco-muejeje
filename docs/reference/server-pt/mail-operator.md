# Verify mail delivery and client receipt

For a complete multi-user exchange with public DHCP, C# Qt retrieval
and cleanup use [the dedicated public mail workflow](public-mail.md).
This page covers the earlier single-message operator.

From a clean checkout you can check the published mail observations, exercise
one supervised message in a simulator and check recovery of a stored
receipt. These checks need no Packet Tracer desktop, mailbox credentials
or access to the original operator's files.

## Run the offline checks

Start at the repository root on Linux with Python 3.11 or later, Node.js
on `PATH` and the locked dependencies in the local uv cache. The SDK tests
use an in-process HTTP transport.

```bash
node --version
uv sync --offline --locked --all-extras

.venv/bin/python -m pytest -q -rs tests/test_sp3a_native.py tests/test_sp3c_native.py tests/test_sp3c_delivery.py

.venv/bin/python -m pytest -q -rs tests/test_sp3a_public.py tests/test_sp3c_setup.py \
  tests/test_sp3c_operator_session.py

.venv/bin/python -m pytest -q -rs tests/test_sp3c_receipt_status.py \
  tests/test_sp3c_operator_status.py tests/test_sp3c_operator_status_authority.py
```

Check each summary for skipped tests. The `-rs` flag shows the reason.

| Run | What a pass establishes |
| --- | --- |
| Evidence replay | Archived setup, delivery and receipt records pass consistency checks. |
| Supervised session | The official MCP client requests one synthetic message. The simulator also exercises refusal and interruption. |
| Stored status | The reader checks a synthetic ledger against an independent history and rejects altered or incomplete evidence. |

## What Packet Tracer showed

Start with the [recipient observations](evidence/sp3c/README.md).
For each operation compare the initial request with the recorded status
after the PC session. `delivery` identifies the server copy.
`client_receipt` requires the correct destination, sender, subject, body
and message count. A fresh status lookup returns that observation without
opening the PC again.

The proof hash uses the canonical JSON object. The private file index
uses the exact bytes retained by the operator, including formatting.
The public checks verify the redacted records. They cannot reconstruct
private messages or initiate another send.

### Earlier single-message trial

In [A1-29](evidence/sp3c/README.md), Windows Packet Tracer `9.0.1.0858`
used one Server-PT and two wired PCs on one VLAN. The operator called
`pt_apply_enterprise_services` with SMTP and POP3 in `state_only` mode.
Setup sent no message. It returned `PARTIAL` because four credential
checks remained unverified.

The operator then sent one synthetic message from PC-01 to PC-02.
`dispatch`, `server_copy` and `delivery` were verified while
`client_receipt` was still `UNOBSERVABLE`. A separately authorized
supervisor recorded the exact PC copy twice, including after the dialog
closed. Two stored lookups then agreed on `client_receipt = VERIFIED`.
`authentication` remained `UNKNOWN`. This result applies to that trial.

## What a new session needs

The [isolated mail operator](../../tools.md#isolated-mail-operator) needs
a separate host. The standard `pt-mcp` server exposes neither mail tool.
In `scripts/sp3_mail_operator/receipt_session.py`, the supervisor calls
`run_a1_receipt(binding, lab, authority)` with three existing inputs.

- `ReceiptBinding` identifies the approved owner, grant, operation and
  receipt ledger. An independent witness checks the ledger's latest state.
- `ReceiptLab` supplies the configured A1 session, authenticated HTTP
  execution, exclusive campaign claim and isolated desktop target.
  A `PARTIAL` setup result alone cannot authorize a send.
- `ReceiptAuthority` approves the operation, checks the delivery evidence
  before retrieval and issues and revokes access for each phase.

The [session](../../engineering/change-briefs/sp3c-operator-session.md)
checks an empty recipient mailbox, calls `pt_request_mail` once in
`dispatch_and_observe` mode and compares the result with `pt_mail_status`.
The worker handles Save and Receive under separate guards. While retrieval
is pending, `client_receipt` is `UNKNOWN`. After two matching final status
reads the supervisor still holds the claim and must restore the lab and
verify its release.

## Check an uncertain result

Preserve the journal, ledger, witness and reservations. An authorized
status-only host can call `pt_mail_status` with the original `deployment_id`
and `operation_id` without running Packet Tracer. The lookup reads stored
evidence. It cannot retrieve mail or clear a hold. A `BLOCKED` lookup or
an inconclusive result leaves the effect unresolved. Never repeat an
uncertain send, Save, Receive or close.

The [A1-29 recovery entry point](../../engineering/change-briefs/sp3c-operator-status.md#operator-boundary),
`scripts.sp3_mail_operator.receipt_status_parent`, is specific to that
closed operation. It takes the approved full commit ID and requires the
original operator, matching clean WSL and Windows checkouts, the original
volume, private grant and witnessed history. The public summary alone
cannot reopen that receipt. The third offline check exercises this path
with simulated operator inputs.
