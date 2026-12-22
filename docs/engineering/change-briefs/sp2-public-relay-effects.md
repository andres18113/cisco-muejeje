# SP-2 scoped relay effects

Risk L. Isolated checkout `/tmp/cisco-sp2-public-relay-effects`, branch
`feature/sp2-public-relay-effects`, starting SHA
`79b125001f20126a5d6820b351fad8861728666f`.

The public cohort policy can compare complete DHCP deployments, but E5
currently authorizes a relay through a model-wide capability. Prepare an
internal action binding so a future catalog can authorize the exact relay
pair for one matching cohort and deployment.

| Requirement | Acceptance evidence |
| --- | --- |
| Derive the complete scope with `derive_dhcp_cohort_scope` and match it to a supplied reference scope before binding either helper. | Compiled 11- and 54-client fixtures bind independently. Mismatched demand, UDP helper destinations, gateway dependencies and competing helpers refuse. |
| Bind the compiled E5/E6 identities, the exact manifest instance, Packet Tracer build and file channel, and both typed relay actions. | Changed plans, manifest identity or ports, build, channel, and partial pair selections refuse. Recompute plan hashes so changing contents while retaining a copied hash also refuses. |
| Check the binding against manifest-resolved runtime targets in the E5 preflight before any configuration dispatch. | A substituted runtime with the exact pair reaches the usual mutation and verification path. Wrong models, missing interfaces, or a foreign target refuse the entire pass with zero mutation. An explicit model-wide denial still applies. |
| Preserve existing policy for callers with no binding and keep the public catalog and handler unchanged. | Previous qualification and applicator tests retain their behavior. Both fixtures still refuse public default-catalog composition. |

The pure domain binding uses the existing cohort projection and canonical
plan digests. It binds a complete deployment manifest record, including its
runtime identities, and carries the two exact action identities and their
model and interface scopes. The applicator accepts it as an optional input
and verifies the plan, environment, selected pair and resolved targets at
its existing preflight boundary. Keep the public A10 decision and all
callers unchanged until a native-evidenced catalog has an eligible entry.
A later caller can reuse the same binding check. There is no generic
authority hook or change to the global relay capability.

Verify the focused binding and applicator regressions first, then adjacent
qualification and service tests, the offline suite, quality and docs. The
test reference scopes and runtime observations are substitutions. Native
behavior, publication, remote CI and independent acceptance are outside
this increment.

## Offline verification

- Focused binding and cohort policy tests: 34 passed. Both fixture sizes
  reached the ordinary E5 dispatch and readback path with the scoped binding.
  Both still failed composition with the default catalogs.
- Adjacent configuration, relay, private qualification and MCP surface tests:
  161 passed.
- Worktree quality gate against the inherited local `cisco/main` and MkDocs
  build passed. The docs build reported pre-existing reference link warnings.
