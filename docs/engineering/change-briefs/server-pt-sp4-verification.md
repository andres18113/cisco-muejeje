# SP-4 web and DNS verification

This high-risk evidence change starts from clean `da26c243b4bacdf44c6d9654e13612b62b3dd144`
on `feature/server-pt-sp4-https-dns` in the cisco-muejeje checkout. Publish
a reproducible account of WEB-01 through WEB-07. Keep the original work
orders, seals, reservations, feature scope and transport restrictions.
Exclude new activation, mail, certificate checks and TLS properties.

The independent handoff at `dafa3f6` covers the existing work orders
and the separate CP-SCALE qualification. Keep the frozen task table
intact. Record the final evidence and the incomplete retirement separately.

## Specs

1. Bind both registered executions to their original source, build, file
   channel, four inputs, observed deployment, default catalogs and stored
   result. Recompose the plans and verify the exact set of expectations.
2. Require the correct PC, listener, server-specific fresh marker, mode,
   first changed content and release for each web request. Verify ordered
   positive DNS and IP dependencies. Reparse the attributed PC terminal
   windows, including missing names. Exercise mismatches offline.
3. Preserve the disabled controls as separate measurements. A deadline
   cannot distinguish refusal from delay. A shared-page conflict must
   prevent configuration and service mutations. Keep the earlier crash
   controls excluded.
4. Retain the opt-in typed lookup decision and scope. Preserve old plans
   and deny unmeasured channels. Keep historical results distinct from
   current code tests and hosted CI.
5. Keep exact alias spellings and existing case-insensitive order, with a
   deterministic tie-break. Generate case variants, duplicates and
   permutations. Reproduce the original device catalog digests separately
   from the deterministic current snapshot. Do not change digest validation.
6. Rehash the five final archives, check the link from the later process
   observations to the original launcher record, and trace tasks 2b–8.
   Never infer a new execution, a clean launcher exit or a hosted result.

## Tasks

1. Specs 1–3. Check archive digests, add portable replay and inject faults.
2. Specs 3–4. Run regression and delivery checks, document scope and limits.
3. Spec 5. Correct the unstable resolution found during replay.
4. Spec 6. Account for the prior attempts and close the independent report.

## Log

The user requested SP-4 closure with an independent SP-3 investigation in
parallel. Campaign 06 already spent both allocations. Recheck the measured
service path without replaying any historical launch.

### Results by scenario

The [registered file-channel executions](server-pt-sp4-acceptance.md)
ran on Packet Tracer 9.0.1.0858 at `a3e6514` using
`pt_apply_enterprise_services`. E1 used two fixed PCs across two VLANs.
E2 used a fixed PC at HQ and one at each branch. The 36 E1 and 23 E2
service checks include 22 fresh web fetches, 14 DNS lookups and 23 other
checks. These counts exclude the six separate negative controls and do
not describe every configuration operation.

Both product records keep the state of residual changes UNKNOWN because
the entire DNS A-record table was not observed. The enclosing qualification
separately VERIFIED restoration of the disposable workspace. E1 operations
256–261 record HTTPS disablement, listener readback and then the negative
request window in that order.

| Case | Observation | Execution result |
| --- | --- | --- |
| WEB-01 | Both E1 PCs read the HTTP-only server by IP and name in HTTP mode. | VERIFIED |
| WEB-02 | Both E1 PCs read the HTTPS-only server by IP and name in HTTPS mode with HTTP off. | VERIFIED |
| WEB-03 | Both E1 PCs fetched one server's page in each confirmed mode, by IP and name. | VERIFIED |
| WEB-04 | E1 last control. HTTPS flag off, client in HTTPS mode, no marker, client released. No success credit. | Rejection INCONCLUSIVE |
| WEB-05 | Private C03 at `ec53fc1`. After HTTP alone was disabled, HTTPS returned the marker. The HTTP request returned no marker. Both clients released. | HTTPS VERIFIED, HTTP rejection INCONCLUSIVE |
| WEB-06 | Offline composition and use-case tests refuse different page contents for one server before any E5 or service mutation. | VERIFIED offline |
| WEB-07 | E1 inter-VLAN and E2 HQ and branch HTTPS checks matched the corresponding server by address and name after path checks. | VERIFIED |

**Supported scope.** On the measured build over `file`, the opt-in
`verify_by_name` path is SUPPORTED for the measured fixed PC-PT to Server-PT
layouts. Each client must confirm its mode and owner and receive fresh
content containing the marker for that deployment host. The observed
listener state, server-specific marker and address or resolved name identify
the planned server. The selected URL is an input. No certificate, TLS,
peer authentication or encryption property was measured. A true start
result alone never verifies receipt. The [WEB-05 follow-up](server-pt-web-05.md)
documents guarded page operations and the disabled-listener incident.

**DNS decision.** Keep `nslookup` as an opt-in typed reader. It exposes the
resolver, returned address and explicit missing-name response independently
of reachability. Nine positive answers matched exactly and five missing
names were explicit. The older ping behavior remains available on legacy
plans. There is no automatic fallback. The names require both a positive
answer and an IP fetch from the same PC. The [transport contract](../../architecture/enterprise-services.md#one-deployment-and-fixed-transports)
excludes SP-4 checks over the HTTP bridge. No new capability was granted.

### Reproduction

Run these checks from the checkout with its own Python environment.

```sh
.venv/bin/python -m pytest -q tests/test_sp4_web_evidence.py tests/test_device_alias_order.py
.venv/bin/python -m pytest -q tests/test_sp4_product.py tests/test_sp4_registered.py tests/test_service_https_content.py tests/test_web_listener_isolation.py
```

[Product E1](../../reference/server-pt/evidence/sp4-web/e1-product.json) and
[product E2](../../reference/server-pt/evidence/sp4-web/e2-product.json)
are byte-for-byte copies verified against the original manifests. The
[E1 context](../../reference/server-pt/evidence/sp4-web/e1-context.json)
and [E2 context](../../reference/server-pt/evidence/sp4-web/e2-context.json)
are separately pinned selections from the qualification records, including
the complete manifest lines, four inputs, deployment, listener and control
observations. Full records with machine paths and process identity remain
local. The manifests bind the original records. Verifying a selection
against its source requires those local records. The
[C03 extract](../../reference/server-pt/evidence/sp3-controls/c03.json)
is the same sealed observation used by SP-3.

The replay reconstructs each plan with default catalogs, validates the
product record, reinterprets the actual PC terminal windows and checks the
PC, server marker, mode, freshness, release and dependency links. The
result list follows plan order. Each missing-name command's terminal
baseline contains the prior positive responses. Named request ordering
is enforced in the use case and tested by failing prerequisites.

The first replay exposed process-dependent ordering of aliases that fold
to the same spelling. Exact duplicates are still removed. The original
spelling now breaks ties. E1 used lower case first for PC and Server.
Its replay reconstructs those two historical ties on a copy, validates the
original digest and independently pins today's digest. E2 matches directly.
No runtime evidence check permits alternate digests.

These checks cover the current code offline. The sealed executions predate
the transport guard, page access guards and alias correction. They cannot
establish a new LIVE result for a later commit. The [CP-SCALE regression](server-pt-sp4-cp-scale.md)
is a separate campaign. Hosted verification remains UNKNOWN.

### Independent SP-4 handoff

The [original task table](server-pt-sp4-https-dns.md#tasks) records the
plan at authorization. The following results supersede its pending entries
without changing the source of any authorization.

| Task | Evidence and limits |
| --- | --- |
| 2b | Probe 04 at `e33724b` recorded the DNS controls and HTTPS by address after three earlier stops. |
| 3–5 | `50d44a3` implemented the opt-in readers, shared binding and pre-effect checks. `a3e6514` handled the native retry observed in campaign 05. The later file-only guard starts at `f86f8d3`. |
| 6 | Offline compatibility, generated faults and local and routed cohorts of 2, 20 and 200 PCs. The sealed record replay and alias-order correction are at `fd6e48a` and `dafa3f6`. |
| 7 | Campaign 06 at `a3e65140d769088911d509a7808249f8748f772d` VERIFIED 59 service checks and recorded six separate controls. See the scenario limits above. |
| 8 | The independent [CP-SCALE regression](server-pt-sp4-cp-scale.md) and its cleanup were VERIFIED. Launcher retirement within the guard FAILED. Hosted test results remain UNKNOWN. |

**Recorded durations in minutes.** The file-channel probe used 0.36 for
setup, 2.05 for qualification and restoration, and 0.83 for retirement.
E1 used 0.41, 2.54 and 0.87. E2 used 0.47, 3.85 and 0.91 respectively.

CP01, CP02 and CP03 stopped. CP01 required a separate guarded recovery.
CP04 used authenticated HTTP in a separate disposable lab at
`07135c832224e24d20fb9b1382705497d52a3261`, tree
`d4a7f6716b310e7f24d9245c48b3665b39bb68ba`. Its eight stages covered
279 endpoints, 314 devices and 219 links. All 69 phones registered.
The CLI exited zero. Two workspace checks confirmed restoration and
Realtime was restored. Configuration evidence remained incomplete.
Calls and wireless association remain UNKNOWN. This regression cannot
qualify the SP-4 web or DNS checks on HTTP.

The launcher sent one close request and answered one owned save prompt.
Its grace window expired. The original record remains unchanged. The
processes were last seen at 21:17:22 UTC on 25 December 2026. Later
observations confirmed absence at 21:18:38 and 21:18:43 UTC without
intervention. Exit time and the reason for the delay remain UNKNOWN.
Setup used 0.30 minutes, qualification 63.72, cleanup 0.65, result writing
and CLI exit 0.06, retirement through the guard 1.23 and follow-up 1.35.
The independently rounded total was 67.30 minutes.

**Archive verification.** All 273 listed local files matched their
digests and the member sets were exact. The supplement binds the CP04
manifest and original closing record by digest. These local manifests
under `data/services/sp4-evidence-archive/` preserve machine-specific
material outside the published tree.

| Archive directory | Members | SHA-256 of MANIFEST.sha256 |
| --- | ---: | --- |
| Probe `253662c54e795a33517ccf0995f82e5b` | 65 | `98779633a490a651708acc819f9be0d500a0b9cf5bff8b232a49e8d74e7d3965` |
| E1 `014e18da66e1e98c9376228695493828` | 68 | `d0f81c4fb07186f871e049b5a22dadf1cac5aa7c00678c02990f14e3eb506279` |
| E2 `8be0be2533b28f2a63a71f5756e21617` | 89 | `3ab45243546a778a6cb433d2cdc4f54899690ecf0838509f839380b01dbcae55` |
| CP04 `5dc4c82558e69f16d25314a38cf19297` | 45 | `c2c8328c7671186610e08133bbcbc43c5bc8a10b25fc9c5477ba0245600660e8` |
| Late exit `5dc4c82558e69f16d25314a38cf19297-late-exit` | 6 | `34f2ec274e30827b2968e06e2b49a1b73da219d9fd30673638cb322d0144e06b` |

Claude's pre-run CP04 review covered the files, tests and controls
statically. It did not verify the exact Git diff from `560196a`.
The lead checked the Windows
shards and idle preflight separately. Windows required a short extended
temporary path for nine modules. One symlink case ran only on Linux.
[Hosted run 51849613583](https://github.com/andres18113/cisco-muejeje/actions/runs/51849613583)
on `07135c8` was blocked by billing before tests started. No new launch
or hosted run was allocated for this report. The measured scope stands
independently of SP-3. Merge is a separate decision.
