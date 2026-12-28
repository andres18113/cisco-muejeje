# SP-3C.4 · Private mail across VLANs and sites

Base `37acec7decf9e7b6b5909b6b8ec9ad574e91686a` on
`feature/server-pt-sp3-mail`, isolated development branch `scratch/sp3-routed`.
Risk L. Extend setup and dispatch eligibility for one ordered pair in one
private run. Exclude LIVE execution, operator changes, grant issuance, POP3
retrieval, recovery, general MCP permissions and historical evidence changes.

## Specs

1. Preserve each historical fixture and the private A1 contract. Admit a new
   private option only for A2 `user04` to `user01` or A3 `user07` to `user01`
   and the matching `sp3c-a2-` or `sp3c-a3-` scope with two through six ASCII
   digits. Derive the short domain from the full scope. Exercise malformed
   scopes, conflicting options, historical aliases and every directed pair.
2. Verify the exact recomposed fixture, source, manifest and store receipt.
   Preserve both PARTIAL decisions, action journals, all credentials'
   evidence limits and fresh configuration checks for all six or nine PCs.
   Exercise the real offline writer and contradict both selected and
   unselected rows. Reject substituted bindings and unrequested service modes.
3. Check the planned SMTP and POP3 destinations, compiled paths and exact
   applicable E5 effects including forward and return routes. Reuse the
   existing path admission and E5 dependency closure. Test omitted, stale and
   foreign facts. Leave irrelevant static routes outside the required set.
4. Before routed mail access require a fresh host observation for the pinned
   invocation covering identity, forwarding, IP reachability and enabled
   listeners. Validate missing and contradictory observations before any
   mailbox read, secret resolution or send. Preserve the A1 checks and the
   continuing session guard. Never require a previous mail transmission.
5. Keep census access in sender then recipient order for exactly those two
   accounts. Require one bounded grant, one send, and the existing trace
   semantics. Verify generated operations against a simulated bridge with
   unrelated mail present. Leave receipt and delivery claims separate.

## Tasks

- Restrict routed fixture and setup eligibility (1–3, `b55ed9df` and `14104cb9`).
- Gate the two-account operation and exercise the simulated bridge (4–5, `b55ed9df`).

## Log

The request limits each episode to one directional pair and preserves the
silent state of other clients. Both configured services use the same private
IPv4 address. The SMTP service declares all PCs. POP3 declares no clients
in the configuration-only plan. Its listener and the recipient's configured
server address need independent validation before a later retrieval.

The initial offline A3 recording applied 40 applicable E5 actions. It skipped
three unrelated static routes and six hostnames. The endpoint observations
include IPv4 and netmask but omit the gateway. Configuration alone cannot
prove forwarding, current reachability, authentication or protocol effects.

### Host integration and evidence limits

A private operator must construct the fixture with its own fresh matching
scope and an explicit `private_routed_pair`. Keep the general MCP host,
historical grants and all A1 operators unchanged. The short `.com` value is
an isolated email address suffix. Use the planned private server address
directly, keep external routing and DNS isolated and make no DNS claim.

| Fixture option | TCP/25 submission from the selected sender | TCP/110 retrieval from the selected recipient |
| --- | --- | --- |
| A2 `("user04", "user01")` | HQ server VLAN to its local server | HQ data VLAN to HQ server VLAN through one gateway |
| A3 `("user07", "user01")` | HQ data VLAN to HQ server VLAN through one gateway | BR1 data VLAN to HQ server VLAN with forward and return static routes |

The paths run between each PC and the server. The recipient initiates POP3.
There is no direct PC-to-PC mail connection. The plan checks the listener
protocol and port numbers, which do not prove a TCP handshake.

The host must hold the isolated deployment and independently authorize one
`dispatch_and_observe` operation. Pin the real Git identity, public receipt,
complete manifest, running session and both account digests under the
existing policy and independent rollback witness. Use the challenge-bound
`MailExecution.routed_readback(grant_digest, challenge)` callback only in that
host. The digest covers the entire grant. Match it to the independently
stored grant before reading the lab. Bind fresh evidence to the supplied
challenge, retain sanitized source observations privately, and return
`RoutedMailReadback` only within the operation budget.

| Required evidence | Existing source and limit |
| --- | --- |
| Profiles, private addresses and masks | Use the SP-3A structured client and server getters and E5 endpoint reads for the exact deployed identities. Match the domain, all planned account bindings, both configured server addresses and the current interfaces. Never read a password or another account's mail. |
| Gateways and VLAN forwarding | Compare the SP-1 host gateway getter with each planned gateway. Check the access ports, VLANs, trunks and gateway-facing ports through the existing forwarding and continuity observers. |
| Forward and return IP paths | Reuse SP-1 path admission, the routed forwarding observer and the existing routed readiness verdicts. Compare each applicable gateway, transit interface and next hop against the live interface and routing table readings. Same-VLAN access still requires forwarding evidence. |
| Reachability | Use bounded, separately authorized IP observations from both selected PCs to their server, such as the existing typed ping under the same lease. Missing evidence withholds permission. An unanswered ping does not establish a protocol failure. |
| Enabled listeners | Re-read the SMTP domain and both enabled flags using the SP-3A service getters. This confirms configuration only. |

The [SP-1 routing contract](server-pt-sp1-routed-dns-http.md#requirements-and-acceptance)
and [SP-3A findings](../../reference/server-pt/evidence/sp3a/README.md#what-the-tool-established)
describe the measured sources. The operator must invalidate the continuous
guard on drift, cancellation, loss of ownership or expiry. Never source
a positive response from a plan, historical recording or an unconditional
callback. The route observer receives no mailbox permission. The normal
census keeps exactly the sender and recipient accounts in that order.
A successful send and verified server delivery still need independent,
single-use POP3 authority and exact PC observation before claiming receipt.
No routed LIVE operator or retrieval is provided by this increment.

### Offline verification

The original code accepted a historical A1 setup with a reserved A2 or A3
label. The first routed variant accepted stale E5 route rows and did not
require a current observation before the census. Fault injection also exposed
a different recipient in the application predicate and an oversized sample
at the trace boundary. The regression suite now refuses these cases and
preserves any reservation after an uncertain or completed dispatch.

All 28 dedicated cases passed. On the simulated bridge each operation issued
one send, used only the sender's secret and performed four two-account
censuses. An unrelated pre-existing message was neither read nor changed.
The 64-file mail, routing and architecture regression required local loopback
permission. It passed 1,124 tests and skipped two Windows UI Automation
checks. Ruff, formatting, the configured mypy scope and the four modified
production modules passed. MkDocs built with the two existing CP-SCALE
links to the absent handoff still unresolved. Independent review, the
integrated delivery gate and routed LIVE qualification remain outstanding.

### Private receipt authority after A1-29

Share the empty-inbox order and witness machinery. The A1 entry continues
to require the original type of approval. The routed entry independently
checks its ordered pair, device IDs, physical sender, short domain and
account digests. The old shape is ineligible even when the SMTP grant
matches. Tests challenge the pair, grant, permission, source campaign and
each device before any current-session reading. No new tool or catalog
entry is introduced. The private host must still verify a fresh network,
user interface, cleanup and digest-bound status for each topology.
