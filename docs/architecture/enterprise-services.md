# E6 enterprise network services

E6 starts only after E4 and E5 have produced immutable plans:

```text
Concrete TopologyPlan       E4: physical devices, ports, links, layout
           |
ConfigurationPlan          E5: addressing, VLANs, trunks, L3, DHCP
           |
ServicePlan                E6: service hosts, service actions and acceptance
           |
   compile / apply / verify
```

The E6 compiler does not create devices, choose models, allocate addresses, or
run E5. A service host is an existing E4 device and its address is an existing
static endpoint action in E5. Every `ServicePlan` embeds both source semantic
hashes, so an applicator rejects stale topology or foundational configuration
before contacting a runtime.

## Intent and plan boundary

The existing `ServiceRequirement` is extended instead of introducing a second
intent hierarchy. It identifies one of the closed service types DNS, HTTP,
HTTPS, NTP, TFTP, SMTP, POP3 or DHCP; an optional explicit E4 host; client scope; and
only the service-specific data needed by that type. Host selection is deterministic:
an explicit device wins, then a matching service role, then a generic server,
all within the requested site and ordered by stable device identity. E6 never
reselects the concrete model chosen upstream.

`ServicePlan` is separate from `ConfigurationPlan` because application service
lifecycle and client acceptance are distinct from foundational network
configuration. The plans nevertheless share E5's issue representation,
execution states, failure taxonomy, and deterministic topological sorter.

The action set is closed and backend-neutral:

- `EnableDnsService` and `AddDnsRecord`
- `EnableHttpService`, `SetHttpContent`, and `EnableHttpsService`
- `ConfigureNtpService`
- `EnableTftpService` and `PublishTftpFile`
- `EnableSmtpService`, `EnablePop3Service`, `EnsureEmailAccount`,
  `ConfigureEmailClient` and `SendMailMessage` (see
  [Mail under the event fallback](#mail-under-the-event-fallback))
- `EnableServerDhcp`, `ConfigureServerDhcpPool` and `AcquireDhcpLease`
  (see [Server-PT DHCP under the event fallback](#server-pt-dhcp-under-the-event-fallback))

There is no raw server command, arbitrary JavaScript, host-file import, or
generic client shell command. DNS currently compiles only A records. HTTP test
content is bounded printable text. TFTP accepts only a safe server-local
filename and in-memory content, retaining a SHA-256 fingerprint rather than a
host filesystem path.

## Dependencies and identity

Service actions use the E5 Kahn/heap sorter with stable phase, target, type, and
action-ID tie breaking. Records and content depend on their service enable
action. Explicit service dependencies become graph edges and missing nodes or
cycles are compile errors. Identical DNS records and TFTP file requirements are
deduplicated; contradictory DNS answers are rejected.

HTTP and HTTPS on one Server-PT share one measured `index.html` store. The
compiled `SetHttpContent` therefore records every sharing service in
`shared_service_ids` and carries one payload. Product admission selects one
writer from the services that remain eligible, resolves that writer's exact
operation capability, and removes only dependencies owned by an excluded
sharing service. The source plan id/hash stay unchanged while the run record
stores the selected service/action ids and the source-to-selected writer
binding. No other service key can authorize the writer, and a projection with
a missing dependency refuses before E5.

The semantic hash is canonical SHA-256 over the complete plan excluding only
the hash field itself. It includes E4 and E5 source hashes, service placement,
actions, foundational requirements, protocol metadata, and verification
expectations. Timestamps, live session identifiers, and runtime output never
enter it.

## Apply, observe, and accept

`COMPILED`, `APPLIED`, and `VERIFIED` remain separate. The applicator requires
every referenced E5 foundation to have independent `VERIFIED` status. Static
endpoints use the attributable IPv4/netmask core; delegated DHCP clients use a
distinct mode-only foundation from a fresh `HostPort.isDhcpClientOn()` read on
the manifest-bound interface. A merely applied action is insufficient, an
address is not mode proof, and E6 never tries to repair either foundation.
Runtime target name/model identity and per-service application capability are
also checked before mutation.

The capability matrix records compile support, application support, direct
read-back, and behavioral verification independently. Unknown application
support is skipped rather than attempted. Missing direct observation can leave
direct state partial while strong client behavior establishes service
usability.

Verification evidence is classified as:

- `DIRECT_STATE`: structured service state read from the host;
- `BEHAVIORAL`: a client resolves, fetches, synchronizes, or retrieves;
- `COMPOSED_BEHAVIORAL`: a path such as HTTP by DNS hostname succeeds only
  after DNS resolution and HTTP-by-IP behavior are independently verified.

If DNS resolution fails, HTTP-by-hostname is `DEPENDENCY_BLOCKED`; it is not
misreported as an HTTP server failure. An accepted configuration request never
promotes a service to verified without fresh independent evidence.

## Mutation and observation vocabulary

These terms are the shared meaning of every E5/E6 runtime row. They are
implemented by the fact enums and the single `decide_mutation` rule in
`domain/enterprise/models/execution.py`, and no producer may collapse two of
them into one field.

- **Channel acceptance** (`dispatch`): the transport proved the request entered
  the channel — the local bridge answered 200 on `/queue`, or the request file
  was published. It never means Packet Tracer executed anything.
- **Attempt knowledge** (`result`): whether a correlated result came back and
  parsed (`CORRELATED`), the engine reported an error (`ENGINE_ERROR`), the body
  was not a valid response (`MALFORMED`), none arrived (`NOT_OBSERVED`), or the
  result slot was lost (`LOST`).
- **Observed transition** (`transition`): whether the bracketing reads around
  the setter differ (`CHANGED`), are equal (`UNCHANGED`), or could not both be
  read (`UNOBSERVED`). A transition is observed between two reads of one
  dispatch; it is never proof of an execution count or of sole causation.
- **Postcondition** (`postcondition`): whether the post-read equals the intended
  value (`SATISFIED`), differs (`UNSATISFIED`), or was not obtained
  (`UNOBSERVED`).
- **Effect footprint** (`footprint`): whether the observed scope covers
  everything the setter is documented to change. A partial footprint can never
  be reported CLEAN.
- **Residual change**: `transition is CHANGED and postcondition is UNSATISFIED`.
- **Fresh read**: a correlated result of a read dispatched in this run for this
  expectation, which parsed to its typed shape and located its subject.
  Freshness does not require a changed value, and a fresh read that contradicts
  the expectation is fresh *negative* evidence.
- **Inconclusive read**: a completed read whose predicate cannot decide — the
  marker was present before the request, the window was incomplete, the command
  was refused. It is evidence neither for nor against the service.

Two supersessions bind every family: the classifier reads the original runtime
input rather than a repaired copy (TD-12.1), and a missing list item never
synthesizes channel acceptance (TD-12.2). Digests of a read value are bounded
diagnostics only: equal digests, equal lengths and a truthy native return value
are never authority for `UNCHANGED`, `SATISFIED` or a clean footprint (RD-11).

Operations are classified by the effect they may leave behind, and that class —
not the caller — decides whether a repeat is admissible:

| Class | Examples | Repeat after an ambiguous outcome | Release obligation |
| --- | --- | --- | --- |
| read-only | getters, `getOutput`, `getLastPageContent`, mailbox listing, lease table | bounded polling inside the deadline | none |
| declarative setter | `setEnable`, `setPageContents`, `setServerDomainName`, pool setters | none after dispatch; the postcondition decides | none |
| ensure-present | `addARecordToNameServerDb`, `addUser`, `addPool` | none; pre-read, act, post-read | none |
| owned temporary | `createClient`/`deleteClient`, `registerEvent` | none | released on every exit path |
| user-state, execute-once | `sendMail`, `dhcpRelease`/`dhcpRun` | never after ambiguity; one claim per subject per session | none |
| disposable qualification fixture | device creation and removal in a Q stage | none | owned devices removed, then two fresh restoration observations |

## One deployment and fixed transports

Each invocation of `pt_apply_enterprise_services` binds one transport before
effect admission. The bridge channel and a simulated PC's HTTP/HTTPS request
mode are independent.

| Selected operation | Required channel |
| --- | --- |
| Native `nslookup` and the SP-4 named web checks, including their IP controls | `file` |
| Qualified native DHCP pools, including relay | `file` |
| Account creation, mail client setup and sending with credentials | Authenticated loopback `http` |

Channel eligibility is necessary but cannot grant unsupported capabilities.
Use server IPs for the mail lab. The mail compiler supplies those IPs to
SMTP and POP3, so this case needs no native name lookup. Legacy DNS and
HTTP retain their existing rules.

The dedicated [public mail host](../reference/server-pt/public-mail.md)
owns a separate, bounded workflow. Its `dhcp3` profile drives the SP-2
pool and enable actions through a guarded runtime between E5 and E6.
Configuration, lease reads and mail share one authenticated HTTP
transport throughout the job. The standard SP-2 catalog entries retain their
file requirement. The DNS and gateway observations here are lease options.
This profile does not exercise name resolution or DHCP renewal.

### When a workload also requires native DNS

Today a mixed required plan cannot be admitted. Even two ordinary executions
on the same deployment ID cannot switch bridges. The deployment manifest
binds its environment to the original transport. The environment hash covers
the transport, and the configuration and service stages both enforce that
identity. Removing DNS from a later intent can also remove E5 resolver
assignments. Never edit a stored manifest, ignore an environment field,
force a catalog grant, or retry with a different bridge to get around this.

A future coordinator would need all of the following before such a workflow
can be qualified.

1. At deployment, attest two immutable session bindings to the same owned
   process instance and workspace. Bind the deployment ID, physical hash,
   model, device and port identities, link inventory, backend build,
   extension, runtime mode and exact source. Include both independent channel
   fingerprints and a common configuration plan hash. Reject existing
   single-channel deployments for a two-channel campaign.
2. Compile the complete addressing, gateways, DNS and DHCP policy once.
   Keep a single exclusive lease. Preflight both bindings before mutations.
   The file invocation owns the network preparation and native checks. Its
   input projection must exclude mail effects and credentials. Retain the
   observed DNS answer, resolver, client identity and address with the
   original record ID and immutable provenance.
3. Close that invocation. Re-observe the same deployment and authenticated
   HTTP binding independently, and check freshness, drift, forwarding and
   resolved target address. Require the exact admitted E5 result and a
   verified handoff. No E5 recomputation from a reduced intent, no E6 result
   reuse and no carryover of a file-channel capability to HTTP. If the
   identity, any required observation or exclusive ownership is missing,
   stop before resolving secrets or issuing mail.
4. In the HTTP invocation resolve only opaque secret references. Reserve
   each pair durably before sending, require exact fresh delivery before
   retrieval and bind both outcomes to the same fresh message. No automatic
   resend or repeated retrieval after ambiguity, including after a restart.
   Report each stage independently. A file-side DNS result cannot prove
   that the simulated mail client performed a lookup.
5. Require separate acceptance evidence for this coordinator and its
   retention policy. The current four-input tool has no dual-binding
   manifest, cross-channel handoff or replay authorization.

## Mail under the event fallback

Mail is compiled from one SMTP requirement that owns its accounts, its email
clients and its message pairs, plus an optional POP3 requirement on the same
host that owns only its enable and direct read-back. Accounts carry an opaque
`secret_ref`; a password never enters an intent, plan, hash, record or
response.

| Step | Action or expectation | Contract |
| --- | --- | --- |
| server | `EnableSmtpService(domain_name)`, `EnablePop3Service` | enable flag and SMTP domain set and read back in one bracketed evaluation |
| server | `EnsureEmailAccount(username, secret_ref)` | ensure-present: `addUser` only after a completed pre-read proved absence; an existing account is never changed and its credential stays unverified; an unreadable pre-read refuses rather than adding |
| client | `ConfigureEmailClient` | every field except the password is read back; refused while any claim is held on that client |
| message | `SendMailMessage` (execute-once) | one `sendMail` per pair per run under a pre-effect claim; never reported successful, because no same-evaluation observation of `mailSent` is qualified |
| server read | `smtp_delivered` | bounded read-only scan of the intended recipient's mailbox for the pair's nonce; presence only, returned as counts and flags, and reported PARTIAL so it never makes the mail service VERIFIED |
| gated | `smtp_send`, `pop3_retrieve`, `email_end_to_end` | optional rows that register no observer and never call `getMailIpc` |

Pairs are explicit, else a ring over the sorted selected clients (a self-send
for one client), never all pairs. Each pair has one stable `message_ref`, and a
fresh nonce per run is bound into subject and body before application and kept
in the run record, so an earlier run's message can never satisfy a later one.

Dispatch, server-mailbox presence and client retrieval are three different
claims. Mailbox presence is not a `mailSent` success and not POP3 evidence, and
a read-only recovery read after the unresolved send never clears that send's
uncertainty. Under the measured fallback (no safe zero-event release on either
channel), event-dependent verification does not exist in production; its rows
report a typed blocked result instead.

Claims live in `__mcpE6Claims` under `email_client:<device>`. A claim is
written `in_progress` in the same evaluation before the effect and becomes
`completed` or `unknown`; a foreign claim refuses, this operation's own claim
reports the earlier effect as unknown, and product code never resets one. The
claim bounds duplicates only within one evaluation, an inference the HTTP
channel has not qualified. Message operations in this catalog stay UNKNOWN.
[SP-3A](../engineering/change-briefs/server-pt-sp3a.md) scopes P07 setup and
non-secret readback to a required configuration pair on the measured
build over authenticated HTTP. This path creates no message or claim. Secret-bearing actions are admitted only on the authenticated
HTTP channel, after every reference resolved, and every resolved value is
redacted from runtime rows in raw, JSON-escaped and URL-encoded form.

### Public mail exchange profiles

`pt-mcp-mail` owns the [qualified exchanges](../reference/server-pt/evidence/public-mail/README.md)
in separate, approved labs. It pins each planned envelope and reserves its
send before dispatch. It compares the server and PC mailboxes before and
after each send, drives one Qt Receive per recipient and checks the exact
destination mailbox again after closing the dialog. Every directed message
needs a unique matching copy with the expected sender, recipient, subject
and body. This result is scoped to those profiles. It grants no authority
to the generic E6 send or event observers.

## Server-PT DHCP under the event fallback

DHCP authority is decided once inside canonical composition, after site,
segment and device identities exist and before E5 compilation. A delegated
segment carries one explicit Server-PT owner. E5 emits no IOS pool for that
segment, records `DHCP_DELEGATED_TO_SERVICE`, and still emits each client's
`SetEndpointDhcp` with its access/VLAN prerequisite. An explicit IOS owner,
two Server-PT owners, a foreign-segment server/client or a remaining E5 IOS
pool is a typed refusal; product code disables no existing DHCP server.

`ServerDhcpPoolRequirement` carries only operator choices: interface, pool
name, start offset and maximum users. Empty/zero structural defaults are
derived from the resolved E5 allocation or refused. Pool arithmetic validates
the IPv4 network, mask, usable window and bounded capacity without
materializing the subnet. Server, gateway and static-client exclusions are
stored as compact ranges. The exact Server-PT interface comes from its static
E5 foundation.

| Step | Action or expectation | Contract |
| --- | --- | --- |
| E5 bootstrap | `endpoint_dhcp_mode` | nonfailed/nonuncertain `SetEndpointDhcp` plus a fresh true mode read on the exact interface; no address is required |
| server | `EnableServerDhcp(interface)` | `getDhcpServerProcessByPortName`, `isEnable` and `setEnable`; before/after reads are separate from setter return |
| server | `ConfigureServerDhcpPool(...)` | ensure-present; `addPool` is void and is followed by `getPool`; matching state is a no-op, conflicts/getter failures refuse, unrelated pools/exclusions are preserved |
| client effect | `AcquireDhcpLease(interface)` | one void `dhcpRun(port)` under `dhcp_client:<device>:<interface>`; any existing claim refuses and product code never releases, resets or deletes it |
| client read | `dhcp_lease` | exact-boolean mode plus fresh address/mask/MAC/lease-time; only an address inside the compiled lease window and outside its compact exclusions is compatible, and it remains UNKNOWN `acquisition_unattributed`; a subnet-compatible address outside that allocation contradicts |
| server read | `dhcp_lease_attributed` | bounded intended-pool scan with coherent metadata, usable client/row identities and finite lease-time numbers; an exact IP/MAC row supports only `attributed_to_intended_server`, survives a later scan limitation, and loses aggregate precedence to a valid same-IP foreign-MAC contradiction |

Acquisition and verification are deliberately different phases. The existing
applicator may evaluate a named verification prerequisite after its producing
action and before a dependent action. Every effect or behavior on a delegated
client waits for that client's `DHCP_LEASE` to be VERIFIED; mode and an
intended-pool row are insufficient. Server configuration and independent
static-client work do not wait on a lease. Each action is classified once,
uncertainty is never redispatched, and a mixed action/verification cycle closes
without a call.

The measured R-EVT-05 fallback registers no DHCP observer. `getLeaseTimeStr()`
has no qualified causality; `getLeaseAt(i)` has no documented count or end
condition; MAC representation equivalence and the pool setter interaction are
also unmeasured. A positive row may be retained, but a null, throw, repeated
row, timeout or reaching `max_users` never proves completion, absence or pool
exhaustion. `configure_only` emits no acquisition action and keeps a typed
NOT_ATTEMPTED acquisition row.

Every new DHCP boolean is accepted only when the native return is an actual
boolean; invalid truthy/falsy values never admit an effect. Server exclusion
enumeration validates a finite integral count and refuses above the internal
4096-row ceiling before iterating or setting anything. A failed post-effect
read preserves uncertainty, and missing subjects, engine errors and malformed
success payloads remain separate categories.

The default catalog carries one recorded single-segment binding for build
9.0.1.0858, sourced from the [one-client episode 8](../reference/server-pt/evidence/dhcp-autonomy-02/e8/README.md),
[capacity-two episode 9](../reference/server-pt/evidence/dhcp-autonomy-02/e9/README.md)
and [shifted-policy episode 10](../reference/server-pt/evidence/dhcp-autonomy-02/e10/README.md).
Its scope is an unnamed `state_only` pool request on `192.0.2.0/24`, physical
Server-PT `serverPool`/`FastEthernet0`, server and DNS `.10`, gateway `.1`,
exact singleton exclusions `.1` and `.10`, a contiguous start from `.100`
through `.151` ending no later than `.152`, and capacity one or two on the
file channel. A fresh full policy read follows each native setter. The
required grouped state reader scans the lease table once per sample, indexes
it once by address without hiding repeated rows, reads every selected client,
and requires two stable samples with unique in-policy IP/MAC/interface rows
before dependent HTTP. A client's own read or policy failure blocks only its
own HTTP, but its later readings still enter the shared identity checks: a
duplicate selected address or MAC, a row recording one selected client on
another's address, lost server/pool ownership or a changed competing client
blocks every selected client. An unreadable competing client also blocks
them, as unobserved rather than changed. The shared raw trace is stored once in the product record,
and each client row keeps its first local failure, any shared failure and its
own per-sample readings. These observations establish usable attributed
state, not `dhcpRun` causality, renewal, or table-end proof.

Two cohort grants extend this to named pools behind relays, for the exact
policies of 11 and 54 clients measured in E12 and E18 and repeated through the
registered tool. Both use one Server-PT with the native `serverPool` and the
relayed pools `BR1_DATA` and `BR2_DATA`; the scopes are listed in the
[tool reference](../tools.md). A grant matches the whole planned policy, its
relays and its client counts, and never a device display name.

For a granted cohort the product protects client acquisition. It waits until no
client is asking, configures the pools, and starts one client at a time, at
least 10 s apart. A complete census of clients, bindings, policy and lease tables
precedes the first start and follows the last one. Each reading between two
starts has a fixed size: the started and the next client, the policy, and the end
of each table. Only such a reading settles a start. If it does not show the
planned state, a complete census decides whether the run may go on, and that
start stays open. A reading counts only for the server, port, pools, windows and
capacities that were requested, and a client counts only when its address and its
binding agree. A client that holds its lease must keep the same address, hardware
address, port and pool until the end of the run.

If a relay fails after configuration, only the clients behind it are blocked.
Their DHCP mode is not written and their checks name that relay. The other
segments continue and the run is not `verified`. Any other failure stops every
service.

The generic DHCP profile, any other named pool, explicit acquisition as an
ordinary request and other builds remain UNKNOWN. Capability resolution grants
only native-bound actions and state-only checks when a scoped marker or a
matching cohort grant is present; an out-of-scope request refuses before E5. The public MCP tool has the same four inputs and no
strategy or support override.

## Qualification boundary

Support for a Packet Tracer behavior that the bundled reference only documents
is established by a **Q stage**, never by this repository's offline tests. A Q
stage runs one authorized stage per invocation from a clean, published checkout,
counts every engine operation against a hard ceiling, keeps a finalization
reserve that experiments cannot borrow, writes its record ahead of each step,
and always finalizes what it created. Its contracts live in
`domain/enterprise/models/service_qualification.py` and its operator surface in
[`docs/qa/server-services-qualification.md`](../qa/server-services-qualification.md).

A stage record is promotion evidence only when it is a LIVE record completed at
the exact SHA, build, channel and stage it was authorized for. An offline
simulation is marked as one and can never promote a capability, and a completed
stage supports its bounded sample rather than universal behavior.

Q3 composes the exact one-segment DHCP product plan through the real compiler,
applies manifest-bound endpoint bootstrap and E6 scheduling through existing
application/runtime boundaries, and keeps native table, timing and event
probes explicitly qualification-only. Its capacity-one negative control does
not prove exhaustion without a qualified completed scan. Product acquisition
claims and observers without event identity are intentionally retained/inert;
workspace restoration and later dedicated-process retirement are different
cleanup facts.

## Packet Tracer runtime boundary

The domain and compiler import no Packet Tracer bridge, MCP adapter,
`TerminalLine`, IOS renderer, or JavaScript generator. Packet Tracer service
APIs and typed client operations belong to a separate infrastructure adapter.
Their exact support is established by controlled `__MCP_E6_*` probes, bounded
convergence, and cleanup. An absent getter remains unobservable; it is not
converted into unsupported.

Packet Tracer limitations are per service. DNS or HTTP success is not revoked
by an NTP, TFTP, or HTTPS limitation. Telephony, ACL/NAT, STP tuning,
EtherChannel, first-hop redundancy, dynamic routing, IPv6 routing,
redistribution, and QoS remain outside E6.

## Packet Tracer 9.0.1.0858 baseline

The bundled IpcAPI reference and controlled live probes establish this
conservative baseline for `Server-PT`:

| Service | Apply | Direct read-back | Behavioral verification |
| --- | --- | --- | --- |
| DNS A record | supported | supported | supported by fresh PC ping plus negative control |
| HTTP content | supported | supported | supported by a fresh background HTTP client |
| HTTPS enable | supported | supported | [Opt-in client mode and fresh page](../engineering/change-briefs/server-pt-sp4-cp-scale.md) on 9.0.1.0858 over file only |
| NTP enable | supported | supported | synchronization unobservable |
| TFTP enable | supported | supported | transfer unobservable |
| TFTP file publication | unknown | unknown | unobservable |
| SMTP/POP3 enable, accounts, clients | P07 configuration scope | P07 non-secret state | UNKNOWN |
| Generic E6 SMTP send, POP3 retrieval | unknown | unknown | gated by the event fallback |
| [Public mail profiles](../reference/server-pt/public-mail.md) | scoped SMTP and Qt Receive | server and PC mailboxes | [Verified delivery and receipt](../reference/server-pt/evidence/public-mail/README.md) |
| Public mail `dhcp3` | SP-2 pool and client mode | client and server lease rows | Stable bindings before and after the exchange |
| Scoped native Server-PT DHCP `state_only` | supported within the exact policy above | full physical policy read-back | two stable attributed clients in episodes 9/10; cold dependent HTTP observed |
| Generic/named Server-PT DHCP | unknown | unknown | unknown |
| Explicit DHCP acquisition/renewal | unknown | unknown | causal and renewal proof unmeasured |

DNS uses `addARecordToNameServerDb` and `getARecordWithAddress`. The older
`addIpAddress` path updates a legacy table but did not produce a wire-operational
record in the controlled runtime, so it is not used as DNS acceptance evidence.
HTTP clients are created per expectation and released after the fresh response
window is evaluated, preventing prior content from satisfying a later check.

Packet progression is paused while Packet Tracer is in Simulation mode. A
bounded behavioral probe may temporarily select Realtime mode, but it records
and restores the previous mode during cleanup. Controlled same-subnet and
routed PC-to-Server scenarios both verified DNS resolution, HTTP by address,
and composed HTTP by hostname. Cross-segment service compilation therefore
requires the already compiled E5 L3 actions for both endpoint segments; E6
references those actions but never recompiles or reapplies them.

SP-1 extends the product route to routed static clients (see the
[SP-1 brief](../engineering/change-briefs/server-pt-sp1-routed-dns-http.md)).
E5 compiles Ethernet WAN transit and static routes along the plan's transit
paths; admission derives each selected client-to-host path (gateways, L2 legs,
forward and return route chains) and refuses before any effect when one is
incomplete. Before the first dependent request a routed readiness group reads
every router of the path fresh and admits only the dependents its tables
forward; drift after admission revokes later dependents. Each client reads its
gateway and resolver back (`HostIpProcess`, `DnsClient`) as prerequisites of
its first request and its DNS queries. SP-1 episode 2 measured this LIVE on
9.0.1.0858 for six clients over one, two and three routers.
