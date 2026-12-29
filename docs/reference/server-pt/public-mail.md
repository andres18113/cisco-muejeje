# Run a public mail exchange

Use `pt-mcp-mail` from a clean editable checkout for a bounded Packet Tracer
exchange. A single MCP job owns the lab from startup through release. The
[observed results](evidence/public-mail/README.md) identify the builds and
limits actually exercised. For earlier single-message grants and their
stored status see the [mail operator guide](mail-operator.md).

For installed offline planning and package checks, see the
[distribution guide](distribution.md).

## Choose the traffic

| Profile | PCs | Directed messages | Network and coverage |
| --- | ---: | ---: | --- |
| `pair` | 2 | 2 | Static LAN. PC01 sends `Connectivity Test.` to PC02, then PC02 sends back to PC01. |
| `dhcp3` | 3 | 6 | One DHCP pool. All ordered pairs. Two messages per PC. |
| `vlan6` | 6 | 30 | Two VLANs of three PCs. All ordered pairs, including 18 inter-VLAN messages. |
| `sites9` | 9 | 18 | HQ, BR1 and BR2. Bidirectional ring covering all PCs and all six directed site pairs. |
| `lan20` | 20 | 20 | Single LAN. Directed ring. Every PC sends and receives once. |

Start `.venv/bin/pt-mcp-mail` without arguments as an MCP stdio server
to plan offline. Call `pt_plan_mail_exchange` with `pcs` from 2 to 1,000.
The default count is `pcs * (pcs - 1)`. Set `representative` to true for
the rings. For example, 20 PCs have 380 possible directed pairs and the
representative profile schedules 20. Only the returned profiles are
eligible for LIVE on an explicitly approved server.

## Prepare a fresh lab

Use the qualified operator account on WSL and Windows. Keep a separate
clean checkout of the same commit and tree on each system. Use Windows
Git on Windows. Install locked dependencies into each checkout's own
`.venv` with `uv sync --locked --extra test --extra quality`. Keep
`PYTHONPATH` unset. Windows needs Packet Tracer 9.0.1.0858, its configured
authenticated HTTP bridge, the existing protected local profile and
Windows PowerShell with UI Automation. Preserve the shared campaign
lock, permanent reservations and the independent WSL witness. Keep
Packet Tracer and both bridge ports idle before the job.

In WSL set `WIN_ROOT` to the Windows checkout's WSL path and `WIN_GIT`
to the native Windows directory containing `git.exe`. Inspect the
installation and allocate a new candidate job ID.

```bash
.venv/bin/pt-mcp-mail --inspect --windows-root "$WIN_ROOT" --windows-git "$WIN_GIT"
job=$(.venv/bin/python -I -c 'import secrets; print(secrets.token_hex(16))')
printf '%s\n' "$job"
```

Use the printed `source`, `tree`, `inventory`, new job and chosen profile
for the [required review](../../engineering/change-briefs/sp3-public-flow.md).
Use an empty output directory outside both checkouts. Set `SOURCE`,
`INVENTORY`, `PROFILE` and `OUT` to the approved values and directory.
Keep the same job ID. Check that previous work has released the lab.

## Start once and check the result

```bash
common=(--windows-root "$WIN_ROOT" --windows-git "$WIN_GIT"
        --source "$SOURCE" --inventory "$INVENTORY" --job "$job")
.venv/bin/python -I -B scripts/mail_flow_example.py "${common[@]}" \
  --approve "$PROFILE" --output "$OUT/result.json"
```

The example is an official MCP SDK client. It plans, calls
`pt_run_mail_exchange` once and polls `pt_mail_exchange_status`. The start call
accepts `job` and `profile`. The status call takes only `job`. The operator fixes
authority at launch. The product controls the private Windows desktop,
deployment, services, routing checks, SMTP, C# Qt Save and Receive,
mailbox observations and cleanup. No separate experimental controller,
manual clicks or passwords in the tool call are needed.

On `dhcp3`, the same job configures the existing SP-2 server and pool,
switches all clients to DHCP and verifies their leases before setting up
the accounts. It checks again after setup, before and after every send
and retrieval and once at the end. The 21 observations require server
and client agreement, positive leases, unchanged addresses, the gateway
and DNS option. The gateway and DNS observations concern client settings.
The mail exercise uses the server IP directly.

After completion query the same native history and independent WSL
witness with a fresh, read-only host. Keep the original checked-out
revision, profile, job, state directory and inventory.

```bash
.venv/bin/python -I -B scripts/mail_flow_example.py "${common[@]}" \
  --status-only "$PROFILE" --output "$OUT/reread.json"
cmp "$OUT/result.json" "$OUT/reread.json"
```

A verified result reports every message index, sender and recipient PC,
subject, body SHA-256 and separate server delivery and PC receipt. Indices
start at zero. The first subject is `Connectivity Test.` in the pair
and `Connectivity Test` in the other profiles. Subsequent subjects use
`SP3 Mail ` and a one-based, six-digit number. For those same numbers
the expected ASCII body is `SP3-<job>-<number>`. The bridge compares
the full contents and counts before publishing the digest. The public
record excludes raw mail, credentials and native window identifiers.

A stopped job can report partial or uncertain effects. Preserve the
original private records and consult status only. A missing answer,
`INTERRUPTED` or `UNAVAILABLE` never permits a second start or a repeated
Send, Save or Receive. Inspect the recorded closure and custody before
any separately reviewed recovery. A spent job cannot be reused. A new
scenario needs its own review, job ID and disposable lab.
