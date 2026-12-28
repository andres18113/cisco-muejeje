# DHCP lease scan evidence boundary

Risk L for architecture and evidence. Base `9e5932ac501eee82f9cdc868914b9819e28ca4e0`
on `feature/server-pt-sp3-mail`. Scope is the dependency of the two SP-2
public acceptance modules on the infrastructure lease reader. Exclude
policy changes, live reads, IPC, historical records and native execution.

## Specs

1. A domain service owns the immutable reader context, facts and pure
   decoding of bounded indexed results. Keep the native script in the
   execution adapter. Remove only the two corresponding exceptions and
   require the import graph and cycle tests to pass.
2. Existing imports must resolve to the same objects used for acceptance.
   Preserve signatures, the script bytes, exact provenance, offsets,
   observed rows and refusal reasons. Compare old and new results on a
   generated matrix of synthetic contexts, rows and tails.
3. Public evidence replay must retain the original scan checks. Exercise
   repeated index exceptions, explicit nulls, field faults, altered
   ordinals, conflicting identities, untrusted contexts and nonzero
   offsets. Preserve caller inputs and the distinction between a finite
   observation and a universal claim.

## Tasks

- S1–S3. Enforce the inward boundary and characterize behavior (`a950c09d`).
- S1–S3. Move pure rules, preserve imports and verify parity (`a950c09d`).

## Log

The request concerns two reviewed dependency exceptions. Both consumers
use the context or the deterministic decoder. The only native operation
in the old module is its JavaScript source string. Keeping a single
implementation makes runtime decoding and evidence replay agree.

Removing the exceptions exposed both outward imports. The identity test
also failed before the move. The focused run then passed all 82 checks.
Compared with the base, 7,168 synthetic scans across seven contexts,
two offsets and all triples of eight entry shapes produced matching
results, including replay of scans starting at zero. The native script
and pure definitions retain their bytes. The class now reports its domain
module during introspection. Both import paths resolve to one class and
the signatures use that same type. No runtime access was required.
