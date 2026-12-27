# E9 HTTP diagnostic controls

Risk L for evidence, base `a9aee50`. This is an offline experiment with
the local Node engine. No transport opens. No product, profile, runtime,
catalog, permission, stored result or channel restriction changes.

## Specs

1. The ordinary two-PC E9 intent with HTTP transport remains refused before
   E5. Assert the typed refusal and zero transport calls.
2. Observe the generated endpoint, native server and bounded reader scripts
   with fresh receivers on a separate synthetic engine. Compare raw index
   and field exceptions, repeated rows, nulls and reader provenance. Never
   attribute FILE evidence to HTTP.
3. Distinguish a per-client read from the grouped reader used by the
   applicator. Exercise both. A positive symptom, a decoded null tail and
   a reader qualified for this channel are three independent facts.

## Tasks

- Characterize the closed entry and the read paths. Specs 1–3, pending commit.
- Run adjacent product and reader tests. Specs 1–3, pending commit.

## Log

The request was to assess a private same-channel alternative before any
mail work. The first comparison expected a direct runtime lease read to
reject uncertain tails. Four cases contradicted it. The direct call uses
`native_dhcp_usable_state`, which joins an individual positive row. The
applicator binds the cohort at runtime. Its `native_dhcp_group_state`
rejects the unqualified exception, a field failure and repeated rows.
Two returned nulls can satisfy that grouped reader without establishing
HTTP reader provenance. The public product still refuses the transport.

These tests exercise the generated scripts on synthetic state solely to
characterize these boundaries. Direct component calls do not constitute
a product invocation, an authorization path, a LIVE driver or a result
eligible for promotion. No hosted or Windows execution is involved.

The six controls and 74 neighboring tests passed on Linux using the
checkout's own interpreter. Run `.venv/bin/python -m pytest -q
tests/test_sp3_e9_http_diagnostic.py tests/test_dhcp_lease_reader_context.py
tests/test_native_dhcp_product_contract.py` with Node installed.
