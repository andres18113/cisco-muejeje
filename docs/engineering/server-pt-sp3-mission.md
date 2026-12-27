# SP-3 continuation prompt

Copy the block into a new Codex session in the maintainer checkout.
The [operational handoff](server-pt-sp3-operational-handoff.md) contains the
evidence, qualification matrix and local prerequisites.

```text
Complete Server-PT email in andres18113/cisco-muejeje on feature/server-pt-sp3-mail.
Work from the current branch tip. Verify that 1e9def6 is an ancestor.
Read AGENTS.md and docs/engineering/standards.md from this checkout first,
then docs/engineering/server-pt-sp3-operational-handoff.md. Check the latest
checkpoint and evidence before repeating work.

The operator must be able to configure one Server-PT and N clients, authorize
individual messages and verify exact receipt on each intended PC through
Muejeje. Qualify pt_apply_enterprise_services, pt_request_mail and the read-only
pt_mail_status with the official MCP client, default catalogs and real Packet
Tracer. Keep the public contract small and compatible.

Start with SP-3C.1. Trace run 27's state_only PARTIAL to its deciding inputs.
Compare persisted requirements with independent readback. Test the cause
before fixing any defect. Preserve valid uncertainty and historical results.
Check the setup authority that currently requires both statuses to be partial.

Run 27 verified native A1 receipt through a private diagnostic. Reuse its
measured sequence and independent PC mailbox checks. Prove fresh, exact
sender, recipient, subject, body and multiplicity per operation. Keep setup,
SMTP dispatch, server delivery, POP3 retrieval, client receipt, authentication
and cleanup separate. Qualify the remaining SP-3C.2–C.5 and SP-3D cases in
the handoff, including multi-user recovery, routed networks and scale.

In parallel, implement the architecture and delivery work in
docs/engineering/change-briefs/sp3-architecture.md. Split large modules by
responsibility, remove outward dependencies, fail closed before effects and
prove public compatibility. Verify locked builds, main-branch pytest, type
checks, coverage and release readiness. Keep extension qualification separate.

I authorize implementation, fixes, recovery, branch publication and as many
reviewed, bounded LIVE experiments as needed in owned labs. Proceed without
asking me to operate the desktop or approve each run. Preserve real grants,
credential isolation and durable reservations. Never retry an uncertain send
or retrieval. Never repeat an ambiguous Save or close.

Both forms of delegation are mandatory. Assign independent work to native
Codex subagents. Use Claude Opus 5.6 High or Xhigh through Agents Muejeje
for adversarial review before LIVE and on the corrected final candidate.
Record assignments, findings and fixes. If either is unavailable, continue
independent work and report the missing review. Keep one writer per checkout
and one LIVE supervisor.

Continue through verification and publication. At milestones record the SHA,
evidence, unresolved effects and next action. If blocked, finish independent
work and identify the exact missing dependency or decision. Report in Spanish
with the PARTIAL diagnosis, supported tools, scenario results, reproducible
steps, review and CI evidence, limitations and branch SHA. Use READY_FOR_REVIEW
only when the handoff's delivery criteria hold. Leave acceptance, tags, releases,
merge and SP-5 to me.
```
