# SP-3D SDK and regression coverage

Risk L. Start at a9aee50. Extend offline tests and the named regression
selection only. No product change, LIVE capability, production credential,
operator authority or new transport.

## Specs

1. Exercise A8 with the official in-memory MCP client. Generate matching
   and crossed file and HTTP deployments for otherwise admissible static
   DNS and web services. Check the stored mismatch, no inventory or effects,
   and success on each matching channel. The mixed DHCP profile's A7 refusal
   and the separate DHCP mail admission controls remain independent.
2. In the existing eleven-client SDK case require both exact relay targets
   and a one-to-one match of requested leases to the observed client,
   service, fresh verification and effective pool. Check the response
   against the stored rows. Corrupt relay and lease evidence independently.
3. Check both general MCP surfaces against cdd007d using the locked SDK.
   Cover names, order, descriptions and input and output schemas with one
   canonical digest per surface, and confirm sensitivity to isolated faults.
4. Include existing offline controls for transport, physical preconditions,
   CP-SCALE persistence and printer coverage in the regression selection.
   Run the selection without real socket tests and report skips.

## Tasks

- [x] Cross admission channels and check positive and negative storage (1).
- [x] Exercise relay, lease and descriptor controls (2–3).
- [x] Extend and run the focused selection (4).

## Log

The original mixed HTTP control stops at A7. A separate two-client static
fixture reaches the transport comparison. Existing cohort handler tests
cover attributed pools but counting helpers in the SDK test does not check
their router or interface. Existing descriptor tests inspect individual
schemas and names.

The locked in-memory SDK returned 64 tools on Enterprise and 65 on the
developer investigation surface at both cdd007d and a9aee50. The reference
was measured independently at each commit in the isolated clone.

The old SDK cohort test still passed when a test double simultaneously
changed the first helper interface, a recorded pool name and a descriptor
description. The strengthened tests caught fourteen isolated changes in
returned observations. These covered a wrong interface, destination, pool,
freshness, duplicate or unplanned lease, wrong client, changed tool name, order,
description, input schema, output schema, wrong refusal step and unexpected
E5 mutation. Neither matched channel failed the two admission fault controls.

Both fingerprints also matched the reference with Python hash seeds 0
and 97. The fingerprint serializes an ordered array of name, description,
input schema and output schema tuples as compact JSON with sorted object
keys. Intentional changes require review of the descriptor difference
before changing the reference.

All 12 in-memory SDK tests passed in the isolated Linux checkout. The
argument file now selects 90 entries from 85 files present at the base.
The bridge and physical observations are simulated. The mixed profile
uses the default cohort grants.
These tests do not commission a Packet Tracer deployment.

Filtering solely by requested expectation identifiers originally missed an
extra attributed row outside the cohort. The final check also covers all
attributed rows. A synthetic twelfth lease fails, and every expected lease
must carry the claim in the returned client and persisted verification.
The 12 SDK cases and 16 additional selections passed together in 353
tests. The expanded list collects 1,962 distinct cases in this environment.
