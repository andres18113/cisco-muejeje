# WEB-05 incident follow-up

The two web controls ran at `a82e9d0`. The listener guard was delivered at
`7bc81bb` and integrated at `ec53fc1`. This high-risk follow-up covers
server page access, transport identity and preservation of the original
SP-4 authority. It grants no new capability or permission to replay.

## Specs

1. Access a server page only with a current boolean true from its own
   listener, including on a post-read. Prove the other listener can remain
   off. Never infer a rejection from a timeout.
2. Keep both the observed deployment fingerprint and the fixed transport
   binding. Refuse contradictions before retaining E5, resolving credentials
   or applying actions. Preserve independent file and HTTP paths.
3. Preserve the exact work order for SERVER-PT-SP4-04 and its spent
   reservation. Run both probe authority tests on each delivery.

## Tasks

- WEB-05. Check the selected handle and operation on the generated scripts.
  Exercise compiled page, address, name and release steps with both flag
  arrangements. Retain ambiguous outcomes.
- CH-01. Refuse contradictory channel selections at A8. Exercise both
  directions, mixed demands and an attempted switch on the same deployment.
- AUTH-01. Keep incident updates outside the hash-bound SP-4 work order.

## Log

Two controls lost contact around HTTP disablement. Windows reported the
same native access violation. The exact API remains unknown. Neither
attempt reached the HTTP-off client request. Do not replay their scripts.
A subsequent private file-channel control at `ec53fc1` confirmed HTTPS
with HTTP off, using flags and clients only after the toggle. The HTTP-off
request stayed inconclusive. Twelve offline listener cases caught a
deliberately swapped process mapping.

Both inconsistent injected selections reproduced before correction.
The shared checks are in `54d1ce4` and `6a9decd`. The full suite also
detected notes appended to the pinned charter. The prior focused suite
had omitted `test_sp4_authority.py`. Restore the exact original bytes
from `f86f8d3` and preserve the digest in `sp4_measurement.py`. The
[transport design](../../architecture/enterprise-services.md#one-deployment-and-fixed-transports)
keeps separate channel restrictions in force.
