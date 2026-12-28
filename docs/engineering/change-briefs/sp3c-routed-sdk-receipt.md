# SP-3C.4 routed receipt through the public mail SDK

Risk L for evidence and authorization semantics. Start at clean
`9e5932ac501eee82f9cdc868914b9819e28ca4e0` on the private branch
`scratch/sp3c-routed-sdk-receipt`. Scope is maintained offline tests
of the existing A2 and A3 contracts. Production, catalogs, grants and
historical records stay unchanged. No native client, remote witness,
credentials, bridge, Windows, publication or LIVE execution.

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

## Tasks

- Characterize the uncovered boundary between routed delivery and
  durable receipt. Add integrated controls for specs 1–3.
- Run the new tests and neighboring receipt and routed suites. Check
  formatting, namespace and the affected diff.

## Log

The requested paths existed separately. Routed tests cover setup and
dispatch plus the recorder's initial permission check. The SDK restart
case and the complete supervised operator case use A1. This is a gap
in coverage. There is no known product defect or artificial failing
implementation. Use the production decision points and injected faults
to test both accepted and denied outcomes.
