# SP-3A public mail configuration

Risk L. Base `b5a54d494001a5196940faab6490b591478339ae` on
`feature/server-pt-sp3-mail`, clean in `cisco-muejeje`. Configure one
Server-PT and N PC-PT clients through `pt_apply_enterprise_services`.
Exclude credential validation, dispatch, delivery, receipt, listeners,
SDK and UI access. Each needs separate evidence.

## Specs

1. Compile a paired SMTP and POP3 `state_only` request for one server.
   Preserve paired `configure_only`. Reject mixed state-only and effectful
   requests and message pairs in configuration mode. Check generated plans,
   dependencies, and runtime commands for zero sends, fetches and listeners.
   Keep the existing effectful path unavailable with the public catalog.
2. Bind configuration to the measured build 9.0.1.0858, Server-PT,
   PC-PT and authenticated HTTP. Replay the P07 setup observations.
   Deny file, mismatched build and wrong endpoints before secret access
   or effects. Retain the file scope of DHCP, nslookup and SP-4.
3. Check enabled SMTP and POP3, exact domain, each individual account,
   each PC's addressing, user, name, mail address and both server addresses.
   Exercise missing, mismatched and incomplete readings. A successful setter
   cannot verify state. Credential validity stays UNKNOWN.
4. Use distinct ephemeral secrets via references. Test resolution failure,
   redaction, absence of values in intents, logs, files and evidence. Keep
   all identities and outcomes in sanitized evidence. No retries on ambiguity.
5. Exercise A1 with two PCs in one VLAN, A2 with six across VLANs, A3 with
   nine spread over headquarters and two branches. Validate topology and
   addressing offline. Run the public tool on a dedicated blank lab on
   Windows after checks and adversarial review. Require independent state
   readback, restoration of the baseline and owned process exit for each.
   Keep observations separate from capability claims and test prior phases.

## Tasks

- T1 (1–3) compile, scope and test the public configuration path, pending.
- T2 (3–5) generate fixtures, test credentials and rehearse reset, pending.
- T3 (1–5) review and measure A1–A3 on the exact candidate, pending.

## Log

The operator requested automatic public mail configuration before SP-3B.
P07 recorded setup and readback for two users via authenticated HTTP.
It provides no evidence for routed scale or public invocation. A mixed
mail intent could otherwise inherit the default ring, and a file channel
could expose credentials. Check both at the public boundary. Keep original
records immutable.

Run SP3A-A1-01, SP3A-A2-01 and SP3A-A3-01 serially, one fresh owned lab
each, at most 1800 seconds each including 300 seconds reserved for cleanup.
Start only on an idle host with an empty workspace. On any ambiguity stop
the workload, record the phase, restore only known owned resources, check
the baseline twice and retire only the owned process without saving.
An unknown owner, cleanup or process exit blocks the next start.

### Offline design checks

A1 has two PCs in the server VLAN. A2 has three PCs in each of two
VLANs, with three sharing the server VLAN. A3 has three PCs at each
site and the server at HQ. Check both directions between each branch
and the server. No branch-to-branch route is required by this workload.
The A2 trial exposed a gateway with UNKNOWN routing support. Use the
existing Layer 3 selection rule for this pair on a multi-VLAN edge.

The previous compiler rejected the four positive state-only cohorts.
The boundary refused both configuration modes. Added generated input
orders, canonical service identity collisions, missing and aliased secret
references, mismatched catalog provenance, file, wrong bridge identity,
client drift and mixed modes. The Node replay checks all three cohorts.
The registered tool also covers combined DNS and HTTP on a simulated
bridge. The final result can contain incomplete service usability even
when all direct checks agree. Retain that limit. Never count it as
protocol verification.
