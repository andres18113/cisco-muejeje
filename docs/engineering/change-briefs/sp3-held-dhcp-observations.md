# SP-3 held DHCP observations

Risk L for evidence. Base `bd0a16ba9bf2d296342848a03bf5d9b1792c7825`.
Index the sanitized E29-35 and E9-38 observations and their separate
follow-up orders. Preserve all older extracts. Exclude private records,
product changes, native actions, replay, release authority and promotion.

## Specs

1. Keep the original source, transport, reviews, operation results and
   reservations distinct for both attempts. Pin the public extracts by
   digest and check the reported outcomes independently of that digest.
2. Preserve the E29 physical retirement and E9 absence observations at
   their recorded scope. Generate altered claims of success, repeated
   operations and E9 restoration. Each must fail the semantic checks.

## Tasks

- S1–S2. Exercise the evidence boundaries with offline controls (`6e3a68e`).
- S1–S2. Add two extracts and link each from its existing index (`6e3a68e`).

## Log

The request supplied one sanitized account of the two held attempts.
It is the sole source for the new extracts. Local checks can verify
their consistency. They cannot reconstruct private records or qualify
a service. The original attempt and launch markers remain in place.

The first 17 mutations exposed missing checks on the claims. Five more
exposed gaps in the nested outcomes. All 25 observation checks passed
with the rules in place. The focused run passed 46 tests including
those 25. MkDocs built both indexes and preserved the JSON bytes.
The earlier index text is unchanged.
