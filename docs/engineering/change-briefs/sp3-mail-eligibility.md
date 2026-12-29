# SP-3C paired mail setup eligibility

Base `f7834a9587bbd82b03d12c7fc49eb69ad23d7549` on
`scratch/sp3-mail-setup-boundary`. Risk L for authorization and architecture.
Move the remaining setup and account decisions into the application layer.
Keep the CLI signatures and composition. Exclude changes to records, grants,
witnesses, tools, delivery, Windows and LIVE operations.

## Specs

1. Check the exact deployment, source pair, catalog digest, canonical
   fixture and selected public receipt before returning setup eligibility.
   Exercise successful reconstruction and refusal before or after the
   single eligible store read. Keep the two independent partial statuses.
2. Match session, deployment and account pins against the requested
   physical pair. Preserve direction, client counts, mode and routed
   restrictions. Test mismatched pins, refused dependencies and both
   directions. A setup grants no operation or replay right.
3. Compose the existing fixture builder, catalog and record read at the
   CLI. Keep application decisions independent of concrete providers.
   Exercise application ports directly, retain CLI entry points, run layer,
   grant, replay and independent witness tests, and type-check the change.

## Tasks

- Characterize the existing public writer and CLI decisions for specs 1–2, `ea8a2426`.
- Move eligibility and account binding behind application ports for specs 1–3, `ea8a2426`.
- Compare accepted and rejected cases and run affected checks for specs 1–3, `ea8a2426`.

## Log

The architecture follow-up asks whether pure mail eligibility has already
left the CLI. Paired evidence validation is in the application. The CLI
still selects eligible scopes, compares source and manifest pins, resolves
mail pairs and checks grant membership. The current public writer records
a partial run and partial service result for the silent paired setup.
Both must remain partial independently. No new acceptance path is intended.

### Decision and evidence

The silent setup has applied configuration and verified direct readback,
with behavioral evidence unknown and usability applied. The service
application's `_overall` in `apply_services.py` therefore records a partial
result without a failure code. With no higher-priority failure or uncertainty,
`overall_status` in `service_outcome_status.py` preserves that partial result
even when required client checks pass. The existing `paired_mail_setup`
checks both statuses, plus the journal, footprint and readback facts.
Eligibility only establishes a setup for a separate grant decision.

All 14 CLI characterization cases passed on the original implementation.
The independent provider test failed because the application entry point
was missing. All 15 passed after extraction. Crossing the five run statuses
with the five service statuses accepted only the original partial pair.
The four public CLI signatures and the eight prior application functions
matched the base syntax trees. The CLI still supplies the fixture builder,
catalog digest and lazy evidence read. All 456 affected tests passed,
including routed client selection, the SDK, handoff loss, replay and the
independent witness. Ruff and type checking passed on the changed modules.
This increment has no native observations or independent review.
