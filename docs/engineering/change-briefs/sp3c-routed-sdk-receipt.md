# SP-3C.4 routed receipt through the public mail SDK

Risk L for evidence and authorization semantics. Start at clean
`9e5932ac501eee82f9cdc868914b9819e28ca4e0` on the private branch
`scratch/sp3c-routed-sdk-receipt`. Scope is maintained offline tests
of the existing A2 and A3 contracts. Production, catalogs, grants and
historical records stay unchanged. No native client, remote witness,
credentials, bridge, Windows, publication or LIVE execution.

The Risk L sender check starts at clean `a23f2b3c` on
`scratch/sp3c-sendercheck` with the same exclusions.

## Specs

1. Exercise the measured pairs through the real SDK and request host.
   Keep the paired setup, routed readback, campaign and fresh request
   authority. Observe one send and one verified server copy without
   claiming PC receipt. Compare another request for the same operation
   against the same witness and send count.
2. Bind the exact routed permission to the private recorder, require
   separate challenged server and recipient readings and a durable
   receipt. Refuse a lost reading or withdrawn permission without
   repeating a send or inventing a successful observation.
3. Revoke the writer. Reopen the same ledger and independent witness
   with only status permission, without the lab, session or execution.
   Compare two official SDK reads after a simulated caller loss, the
   canonical witnessed response and stable head. Require a denied
   revoked bearer. No transport or secret access during status.
4. Between the fetched and closed readings, substitute only the sender
   of the single PC copy with another configured address. On A2 and A3
   require an exact first copy and a challenged contradictory second
   copy. Persist the complete observation as `INCONCLUSIVE`. Preserve
   delivery, custody, the original permission and the one-send bound.
   Both read-only restarts must identify the same witnessed evidence.

## Tasks

- Characterize the uncovered boundary between routed delivery and
  durable receipt. Add integrated controls for specs 1–3.
- Run the new tests and neighboring receipt and routed suites. Check
  formatting, namespace and the affected diff.
- Exercise sender substitution through both SDK profiles and check the
  reader's sensitivity to sender identity (spec 4, `6600cbbb`).

## Log

The requested paths existed separately. Routed tests cover setup and
dispatch plus the recorder's initial permission check. The SDK restart
case and the complete supervised operator case use A1. This is a gap
in coverage. There is no known product defect or artificial failing
implementation. Use the production decision points and injected faults
to test both accepted and denied outcomes.

### Results

Commit `b453c960` covers specs 1–3. Each topology uses the public setup
writer on its synthetic lab, the official SDK over memory-only ASGI,
the configured receipt host and the real guarded ledger. A second
request for the same completed operation returns the original report
without another send. The synthetic ports supply the process and source,
fresh network evidence, credentials, UI events and the POP3 transfer.
The generated server and PC scripts read the simulated mailboxes.

Both authorized pairs keep one verified delivery. Withdrawing permission
before Receive or losing the final PC reading leaves receipt unknown
and the ledger unresolved. After revocation, two separate status-only
hosts reopen the same files and witness without a PT port. The tests
compare both reports, witness head, receipt and evidence digest. The
first status response is treated as lost to the caller. This is host
reconstruction in one process. No native process restart was performed.

The initial test retained an outdated copy of the simulator's mailbox.
It now resolves the device at the transfer event. A1's final comparison
also requires a paired exchange. The single routed operation instead
checks its actual witnessed receipt and the public provenance fields.
No paired permission is inferred.

All 238 affected tests passed on Linux, including six routed SDK cases
and module boundaries. Ruff lint, format, namespace inventory and
whitespace checks passed. No independent review or native result is
implied.

### Integrated evidence checks

Risk L for test coverage only. Use the same synthetic PC mailbox
reader across the two operator fixtures. Require all ten distinct
challenges in the accepted transcript and include all ten in its
local digest. Keep unrelated mail intact and preserve the exact
public fields outside the client observation and report digest. Add
a crossed-session reading and require an unresolved outcome. Run both
profile suites and include the cases in the SP-3D selection. No
production or authority change.

The integrated run passed 91 checks across both host fixtures. The
ten routed cases include a stale PC challenge and a syntactically valid
reading with a foreign binding. Neither can settle a receipt. Both
profiles preserve the unrelated mailbox. The routed suite is now
part of `tests/sp3d-regressions.txt`.

### Sender substitution in a single mailbox

SP-3C.3 requires identity and count together. A crossed challenge and a
missing reply exercise uncertainty. An intact challenge with a different
sender exercises a complete negative reading. Set only `from` on the
synthetic recipient copy after the first PC observation, keeping the
marker, recipient and count. Leave the other user's mailbox untouched.
As a sensitivity check, omit the sender comparison in memory for one
isolated pytest process and require the new cases to catch the change.
No production files, permissions or dispatch paths change.

All ten existing cases in `test_sp3c_routed_sdk_receipt.py` still passed
when the isolated reader omitted `m.from===c.rows[0].mail&&`. With the
same omission, both new cases (`2-sender` and `3-sender`) failed because
the final PC reading returned `exact` instead of `other`. With the
original reader, both cases preserved the delivery and returned
`INCONCLUSIVE` with the witnessed observation digest after each restart.
This tests attribution of a received copy. It grants no second sender
and makes no claim about concurrent native submissions.

On Linux with Python 3.12.3 and Node 24.24.0, all 133 tests in the
routed SDK, routed pair, receipt store and receipt status modules passed
at `6600cbbb`. Ruff lint and formatting and Git whitespace checks passed.
