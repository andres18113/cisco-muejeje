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
| `store/index.json` and its indexed campaign-local files under `store/` | Copy the final, verified commissioning index and its `data/commissioning/<parent-campaign>/` files, removing that prefix from the archive paths. Keep the complete ledger through E12, including E11. The verifier checks all campaign-local indexed bytes and their inventory. Historical external record references stay in the index. |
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

Compare the copied store bytes against the original sealed CLI index and the
two E12 source refs. An absent, failed or contradictory artifact stays absent,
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
