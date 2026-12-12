# SP-2 private capacity successor

Risk L. Checkout `/tmp/cisco-sp2-capacity-successor-035a6af`, branch
`feature/sp2-capacity-successor`, clean starting commit
`035a6afd44fd673dc05a4f7f965ffc197773c123`.

The historical SP-2 ledger cannot fund the maintained capacity v2 stage.
Define a separate, prospective budget for one private 36 HQ, 13 BR1 and 5 BR2
run. Keep the existing ledger, charter, profiles, archive bytes and public
product/catalogs intact. This increment is offline. Neither E12's completion
nor an approved successor charter is on record.

| Requirement | Acceptance evidence |
| --- | --- |
| Fixed capacity scope | Only one episode, one attempt and one `SP2-CAPACITY-PRODUCT@2` qualification on the existing exact build and file path. Reject another stage or profile, a second episode, and any resized grant. |
| Separate reserves | Fund 6,000 operations and 10,800 seconds for qualification, including its existing 131-operation/5,400-second reserve. Budget 600 seconds before and 600 seconds after the grant for local lifecycle work and 1,000 operations/600 seconds of campaign reserve. Total ceilings are 7,000 operations and 12,600 seconds. Ordinary work cannot draw protected campaign resources. |
| Reviewed parent | Require a source-pinned manifest for the sealed parent E12 archive in the established SP-2 archive layout. Verify immutable bytes, original parent campaign/charter, full closed history through E12, settled mixed v2 product and terminal evidence, and verified restoration, owned retirement and empty exit census. Refuse missing, changed, unrelated, simulated, failed or partial evidence. |
| No premature authority | A reviewed source change must pin the real E12 manifest and approved successor charter. No CLI, environment, episode plan or test fixture supplies production pins. Refuse before opening an episode, recording launch or granting qualification while the pins are missing. The original campaign still accounts for E12. |

Reuse the campaign open/settle/close controls, capability-independent
qualification budget, and shared mailbox lock. Bind the successor opening
and qualification to the parent seal. Preserve measured charges, including
failures and unsettled grants, in their own campaign ledger. Retire and close
through the existing owned lifecycle controls. The default service and device
catalogs and registered public handler are outside this change.

Add focused checks for parent artifact identity, evidence semantics, budget,
profile and single-use behavior, then exercise refusal and grant composition
at the CLI/ledger boundaries with substituted offline artifacts. Run the
affected campaign, qualification, capacity and archive suites and the clean
delivery gate. Native and public acceptance levels are outside this increment.

## Parent capture and reviewed activation

E12 remains an episode of `SERVER-PT-SP2-GENERALIZED-DHCP-RELAY-01`.
Preparation only identifies the records to retain. After the maintained CLI
settles qualification, records owned retirement, and closes the episode,
freeze the following existing bytes under
`docs/reference/server-pt/evidence/sp2-generalized-dhcp-relay-01/e12/`.

| Archived path | Source and fields used |
| --- | --- |
| `store/index.json` and new campaign-local files under `store/` | Copy the final, verified cumulative commissioning index unchanged. Copy only its new `data/commissioning/<parent-campaign>/` files, removing that prefix, and the final current-status projection if indexed. Reuse the E10/E11 files at the contained paths from their pinned archives. Keep all historical entries in the index with their original digests and byte counts. |
| `store/ledger/episode-0012-*.json` | Keep the CLI opening, qualification admission/result, and closing. The opening supplies the sole attempt, campaign/charter, source SHA/tree and allocation. The qualification ledger supplies the exact ordinary grant, charged operations/time and result. Required closing fields are `kind`, `episode`, `closed_at_utc`, `unsettled_phases` (CLI), and `cleanup_state`, `qualification_exit`, `retirement_exit`, `source_sha`, `source_tree`, `exit_census_sha256` (launcher). No extra close outcome, stage, or record path is needed. |
| `store/<attempt>/` | Keep the indexed `qualification-status.json`, `qualification-archive-admission.json`, `source-ref-qualification-record.json`, `source-ref-product-record.json`, `process-launch.json` and `process-exit.json` along with the rest of the indexed store. These bind the attempt, native measurement, settlement, source refs, owned process identity and observed retirement. |
| `record/<qualification-source-basename>`, `product/<product-source-basename>` | Copy the original two E12 external records named by the source refs. Their byte counts and digests must match the refs and index. The records supply mixed v2, exact source/build/file provenance, successful product and terminal measurements, restoration, the 11 verified client results and the product's durable outcome. |
| `lead/11-exit-census.json` | Copy the original census referenced by `exit_census_sha256`. It identifies the attempt, episode, stage and observation time, shows an empty process and mailbox census with no process error, and observes the shared lock absent after retirement. |
| `MANIFEST.sha256` | Hash the archive's complete relative file set, excluding the manifest itself. The verifier accepts that manifest only at the reviewed SHA-256. |

Build the manifest in a new archive staging directory from the copied files.
Use binary reads, POSIX relative paths, and lowercase SHA-256. For example,
run this offline from the staging directory with its interpreter:

```bash
python3 - <<'PY' > MANIFEST.sha256
from hashlib import sha256
from pathlib import Path

for path in sorted(Path(".").rglob("*")):
    if path.is_file() and path != Path("MANIFEST.sha256"):
        print(sha256(path.read_bytes()).hexdigest(), path.as_posix(), sep="  ")
PY
sha256sum --check MANIFEST.sha256
sha256sum MANIFEST.sha256
```

Compare local copies and historical references against the original sealed CLI
index and the two E12 source refs. An absent, failed or contradictory artifact stays absent,
failed or contradictory. Copying and hashing preserve facts and grant no
capability.

The reviewed activation commit sets `PARENT_MANIFEST_SHA256` in
`application/use_cases/sp2_capacity_successor.py` and the approved charter
SHA-256 on `SP2_CAPACITY_SUCCESSOR_CAMPAIGN` in
`application/use_cases/server_pt_campaign.py`. Both remain unset in this
increment. `attempt_id_for` derives the single attempt from those two pins and
the successor campaign ID. The shared mailbox's existing write-once attempt
reservation applies even across checkouts of that same authority. The plan
declares the profile's fixture names in their maintained order and one derived
attempt. The stage authorization ID is the successor authorization prefix
followed by that attempt ID. The successor charter must cover the fixed scope
and lifecycle bounds. Its process retirement policy is graceful-only in this
increment.

## Offline verification

The focused successor, sealed-parent and existing campaign authority suites
passed 74 tests. The positive archive is a temporary synthetic control with
the unchanged historical ledger prefix. It is not the E12 authority pin.
MkDocs built with the two existing unresolved CP-SCALE handoff links.

## Review correction at 369a785

Risk L. Starting from clean `369a7855569c769a2c073508283a8952e7748b1e` in the
same isolated checkout. E12 is in recovery with no terminal result. The local real E11 archive for this **SP-2 campaign** has been inspected in
read-only mode. Its reviewed placement beside E10 remains pending. E12 has no
seal to pin. No default capability, historical
bytes, LIVE execution, or publication belongs to this increment.

| Finding | Correction and regression evidence |
| --- | --- |
| Capacity can enter through the parent campaign | Share one campaign/stage predicate between CLI pre-grant admission and application authority. Capacity belongs only to the successor. Exercise the old alias with the reviewed charter and a fresh store and refuse before store/runtime binding. Other SP-2 profiles use their current rules. |
| A resealed snapshot can rewrite or omit history | Pin the existing E10 archive and require a reviewed E11 archive pin before E12 authority. Validate each sealed index as a cumulative successor of its predecessor. Inherit unchanged files by the same contained store path and digest/size from the pinned predecessor, and stage only new files and the updated status/index. Preserve ledger entries and closure/settlement across the chain. Test missing and altered prior results, unsafe paths and ancestry with real E10 bytes and synthetic E11/E12 inputs. |
| Positive summary can disagree with durable product | Join each selected client's required checks to the durable service and verification rows by expectation/service identity. Compare all reported verification kinds and the DHCP attribution against the durable lease and canonical authority. Check server-side DHCP results as well. Exercise missing, failed, mismatched and duplicate durable observations with positive qualification summaries. |
| An overrun can close as success | Observe pre-qualification and post-qualification wall intervals from ledger timestamps, expose their limits and findings, and write a stopped close with observed charged use for exceeded or unproven bounds. Keep owned launch evidence and safe retirement available after delay. Exercise exact boundaries, a late post-qualification closure and a late start with no grant. |

The parent archive remains read-only. Keep `store/index.json` as the original
cumulative CLI index. E10 supplies the original cumulative index. E11 supplies a sealed delta
without its own index. Derive its store locators from the sealed file paths and
the two external source references. E12 inherits both sets by the exact path,
SHA-256 and byte count. In a capture staging directory keep those indexed
entries and omit their duplicate blobs. Copy the current-status projection
and the cumulative E12 index as they were sealed by the CLI. Historical external references in
the CLI index remain bound to their original digests. The E12 source refs
still bind its own external product and qualification records. Capture and
checking record bytes grant no capability.

Run focused RED/green tests, then the affected qualification, campaign and
capacity suites and the clean delivery gate. Native evidence and public
acceptance remain outside scope.

The E11 local capture at `/tmp/sp2-e11-sealed-evidence` verified all 27
manifest entries. Its manifest SHA-256 is
`0d77f8a9ab2d9ee376125a00d4fb4eb3f231fdff2a23648f8e2aae3a8b492f1e`.
The maintained reader resolves the combined E10/E11 index from the actual
archives in read-only verification. The E11 qualification result stays
`stopped`. Its retirement refusal and later observed absence remain evidence
of separate facts. The reviewed archive destination is the fixed `e11/`
sibling of E10 and E12. Nothing was copied into that destination here.

The successor persists the two 600-second lifecycle limits at episode open
and elapsed pre-qualification seconds at admission. Closing reports elapsed
pre-qualification, qualification and post-qualification time and the
durable qualification outcome. The ledger still charges actual elapsed
episode time after a late close. A stopped close is written and returns
exit 1. The owned-retirement path stays available after elapsed limits or a
stopped close, under its existing source, process and claim checks.

Five targeted regressions failed before the correction, covering the legacy
CLI and application authority, a dropped historical result, missing durable
checks, and a late close. The final focused suites passed 42 tests, including
the actual mixed product's simulated durable record. The read-only check of
real E10 and local E11 resolved 168 reusable E10 store blobs and reproduced
15,306 operations and 10,756.949988 seconds of ordinary balance after E11.
