# SP-5 Server-PT distribution integration

Risk L. The owner authorized SP-3 integration and SP-5 on 2026-12-29.
The [assignment](../../reference/server-pt/assignments/Prompt_SP1_Routed_DNS_HTTP.md)
calls SP-5 release integration. Extend the [mail distribution
check](sp3-public-flow.md#sp-5-distribution-integration) from the accepted
SP-3 tree. A user should be able to install the wheel on Windows or Linux,
invoke both public servers and plan offline without Packet Tracer.

## Acceptance and failure boundaries

- Build one wheel from clean source. Identify it by SHA-256. Install those
  bytes locally on both systems with the locked runtime only. Each hosted
  runner builds from the same source and checks its own wheel on Python 3.11
  or 3.13. No artifact upload. Preserve the draft check, full tests,
  coverage, version and entry points. Use a new disposable environment,
  synthetic token and profile outside the checkout. Reject editable imports,
  dependency conflicts, incomplete packages and launcher failures.
- Use the MCP SDK over stdio. Check the default enterprise surface and
  Server-PT catalog. Plan and validate a topology and check the SP-1 through
  SP-4 service boundary, including refusal before transport for malformed
  input and a valid intent without a stored deployment. Compile the named
  web fixture offline and check the build and channel limits of the service
  catalog. Explicitly isolate each child profile and check for residue.
  Keep mail planning, scale and refusal without approval. Fail on
  timeouts or drift. Exercise the success and failure paths with the built
  package. Neither server needs a listener or a running simulator.
- Keep historical LIVE observations on their measured revisions. Separate
  installed features from native prerequisites. Record the supported routes,
  evidence, release checklist and recovery. Verify the rendered guide,
  full delivery suite, quality gate, types and hosted results. Request
  independent native and Claude review of the design and final change.

## Exclusions and recovery

No new LIVE authority or operations, extension redistribution, product API
or evidence changes, version bump, release, tag or Final-Muejeje work.
Keep the inherited version until the owner chooses a release. Stop on an
unexpected source, authority, mutation or test failure. Discard only the
failed temporary environment, fix the cause and repeat the affected check.
An operator can remove the isolated installation and reinstall the previous
verified wheel by digest in a fresh environment. Roll back integration with
a reviewed revert. Never rewind shared history or replay native jobs.

## Review

Native Codex recommended the installed SP-4 fixture and catalog checks.
Claude Opus 5.6 High identified SDK profile inheritance, omitted synthetic
token forwarding and ambiguity between locally shared and runner-built
wheels. The checks above cover those findings.

A second native review built four wheels the first smoke test accepted.
One lacked the deferred mail worker, one lacked the PowerShell cohort
helper, one reported a different version and one removed four project
tools from both discovery paths. Before installation compare the staged
archive with the checkout, including non-Python package files and project
metadata. Install the exact copy whose digest was recorded. Compare SDK
discovery with the reviewed enterprise inventory from merged SP-3 as well
as the capabilities resource. Reject each of the four variants offline.

The locked test environment can hide missing runtime dependency declarations.
A wheel without either runtime requirement passed there and failed to start
after installation in an empty environment. Check Python support, dependency
and extra headers, entry points and the two distribution notices before
installing. Check startup once from a bare environment as well.

### Identical input bytes across checkouts

Independent replay found that Git with automatic CRLF conversion changed
all 656 compared text files on `f37200b3`. The LF wheel was refused on the
converted checkout. Require LF in Git for packaged text and both notices,
with binary detection preserved. Test the actual checkout filter under both
settings and transfer the wheel unchanged. Keep strict byte comparison.
