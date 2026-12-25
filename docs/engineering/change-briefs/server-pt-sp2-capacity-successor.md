# SP-2 private capacity successor

Risk L. Checkout `/tmp/cisco-sp2-capacity-successor-035a6af`, branch
`feature/sp2-capacity-successor`, clean starting commit
`035a6afd44fd673dc05a4f7f965ffc197773c123`.

The historical SP-2 ledger cannot fund the maintained capacity v2 stage.
Define a separate, prospective budget for one private 36 HQ, 13 BR1 and 5 BR2
run. Keep the existing ledger, charter, profiles, archive bytes and public
product/catalogs intact. This increment is offline. E12 completed and the
successor charter is awaiting approval.

| Requirement | Acceptance evidence |
| --- | --- |
| Fixed capacity scope | Only one episode, one attempt and one `SP2-CAPACITY-PRODUCT@2` qualification on the existing exact build and file path. Reject another stage or profile, a second episode, and any resized grant. |
| Separate reserves | Fund 6,000 operations and 10,800 seconds for qualification, including its existing 131-operation/5,400-second reserve. Budget 600 seconds before and 600 seconds after the grant for local lifecycle work and 1,000 operations/600 seconds of campaign reserve. Total ceilings are 7,000 operations and 12,600 seconds. Ordinary work cannot draw protected campaign resources. |
| Reviewed parent | Require a source-pinned manifest for the sealed parent E12 archive in the fixed, ignored local evidence directory. Verify immutable bytes, original parent campaign/charter, full closed history through E12, settled mixed v2 product and terminal evidence, and verified restoration, owned retirement and empty exit census. Refuse missing, changed, unrelated, simulated, failed or partial evidence. |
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
`data/services/sp2-evidence-archive/e12/` in the governed checkout. Keep
the E11 archive, with its original manifest unchanged, in the sibling
`data/services/sp2-evidence-archive/e11/`. Both are ignored by Git. The
repository holds the verifier, summaries and hashes. The published E1–E10
artifacts remain under `docs/reference/server-pt/evidence/sp2-generalized-dhcp-relay-01/`.

| Archived path | Source and fields used |
| --- | --- |
| `store/index.json` and new campaign-local files under `store/` | Copy the final, verified cumulative commissioning index unchanged. Copy only its new `data/commissioning/<parent-campaign>/` files, removing that prefix, including the final `store/current-status.json` projection. Reuse E10/E11 blobs at their contained archive paths. Keep all historical index entries with their original digests and byte counts. |
| `index-source-map.json` | JSON object keyed by the exact native index `path`. Every value has exactly `archive_path` (POSIX path relative to the governed checkout), `sha256` (64 lowercase hex characters), and `bytes` (nonnegative integer). Keep E1–E10 locators under the published docs. Remap only the `archive_path` prefix for E11/E12 to `data/services/sp2-evidence-archive/e11/` or `data/services/sp2-evidence-archive/e12/`. Preserve every logical key, digest and byte count. |
| `store/ledger/episode-0012-*.json` | Keep the CLI opening, qualification admission/result, and closing. The opening supplies the sole attempt, campaign/charter, source SHA/tree and allocation. The qualification ledger supplies the exact ordinary grant, charged operations/time and result. Required closing fields are `kind`, `episode`, `closed_at_utc`, `unsettled_phases` (CLI), and `cleanup_state`, `qualification_exit`, `retirement_exit`, `source_sha`, `source_tree`, `exit_census_sha256` (launcher). Also require the existing `attempt_id`, `stage` and `exit_disposition` in the close when using the native minimal census. |
| `store/<attempt>/` | Keep the indexed `qualification-status.json`, `qualification-archive-admission.json`, `source-ref-qualification-record.json`, `source-ref-product-record.json`, `process-launch.json` and `process-exit.json` along with the rest of the indexed store. These bind the attempt, native measurement, settlement, source refs, owned process identity and observed retirement. |
| `record/<qualification-source-basename>`, `product/<product-source-basename>` | Copy the original two E12 external records named by the source refs. Their byte counts and digests must match the refs and index. The records supply mixed v2, exact source/build/file provenance, successful product and terminal measurements, restoration, the 11 verified client results and the product's durable outcome. |
| `lead/11-exit-census.json` | Copy the original census referenced by `exit_census_sha256`. In the native minimal form require `campaign_lock_present: false`, `error: ""`, `pending: []` and `processes: []`. The sealed process-exit and closing records bind its context. The detailed form carries the attempt, episode, stage and observation time directly. |
| `MANIFEST.sha256` | Hash the archive's complete relative file set, excluding the manifest itself. The verifier accepts that manifest only at the reviewed SHA-256. |

Build the E12 manifest in a new archive staging directory from the copied
files. Write UTF-8 rows with LF line endings, exactly two spaces between the
lowercase digest and POSIX relative path, and a final LF. This Python snippet
uses binary I/O for consistent bytes on Linux and Windows:

```python
from hashlib import sha256
from pathlib import Path

manifest = Path("MANIFEST.sha256")
paths = sorted(
    (path for path in Path(".").rglob("*") if path.is_file() and path != manifest),
    key=Path.as_posix,
)
rows = "".join(f"{sha256(path.read_bytes()).hexdigest()}  {path.as_posix()}\n" for path in paths)
manifest.write_bytes(rows.encode("utf-8"))
```

Verify the manifest and every member, then copy the prepared archives as
binary files across operating systems. Preserve the existing E11 manifest
as-is. Compare local copies and historical references against the original
sealed CLI index and the two E12 source refs. Missing or failed observations
retain their recorded state. Capture and verification grant no capability.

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
same isolated checkout. At the start of the correction, E12 was still in
recovery and the local E11 capture had been inspected in read-only mode.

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
sibling of E12 under the local archive root. The operator placed E11 there.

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

### Read-only check of the completed E12 capture

The operator supplied the sealed E12 closure for attempt
`a5848fc1a4aac5472d9867d41cee05c0` on source
`57129cbb201181756eeb72c728705f2d75233c0c`. Keep the capture and both
activation pins untouched. The operator supplied a 221-entry source map
and the exact final `current-status.json` snapshot as a detached supplement.
Require the source map to cover the entire cumulative native index,
including the projection. Match path, SHA-256 and byte count to contained
original files under E1–E12. Validate continuity against the pinned E10
index and E11 delta even if the source map and E12 seal are regenerated.
The final E12 seal includes `index-source-map.json` and the projection at
`store/current-status.json`. Use the operator's assembled local package
for read-only verification without changing the directories or selecting an
authority pin.

The native launcher recorded a minimal exit census with process, pending
mailbox and shared-lock state. Require its hash in the close and use the
indexed process-exit document for process identity and observation time.
For this minimal shape also cross-check the close's attempt, stage and exit
disposition and the process-exit document's own empty mailbox observation.
An absent timestamp in the minimal census stays absent. Preserve the
identity/timestamp checks for the full census shape. Require observed
normal retirement and order qualification completion before observed exit
and episode close. Exercise both census shapes, missing or unsafe source map
entries, and changes to inherited external evidence using offline controls.
Then verify the actual captures in place with the same verification logic
behind the fixed-path authority gate.

The assembled E12 manifest SHA-256 is
`f96d7ac0d0a98de79d0f732d4109414a135204d8cf8269f9f66a594c837a80cc`.
Its remapped source map SHA-256 is
`8ae1bce3efb67b257fa0451d351ad486572a0180616e3924d38be4381481ae68`.
Read-only verification passed against both the assembled package and the
operator's WSL copy in the ignored root. It checked all 221 native index
members and reproduced 14,549 operations and 9,284.143238 seconds of
ordinary balance, with no open episode. The close record's digest and the
recomputed balance match the CLI receipt. E11 retains 27 manifest entries,
and the assembled E12 has 31. The qualification and product digests remain
`ab13dcc709e2918439e3c00fd1680010a9eb74cbf55ea01032a91bab54bcdaf3` and
`a713ba4969a2f383f2114e52b1d30dc90f355365a0e31aee22869db91a719636`.
The successor's parent and charter authority pins remain unset.

The draft successor charter's 36 HQ, 13 BR1 and 5 BR2 clients, exact build and
file channel, one episode and attempt, campaign and stage budgets, and
normal retirement match the implemented grant. The lifecycle clock starts
at episode opening and ends at durable qualification admission for the
first 600 seconds. The second interval runs from the recorded qualification
result to episode close. The stage limit applies to both elapsed admission
to result and reported active time. The protected reserve remains outside
the ordinary grant. The successor close checks the observed owned exit and
the lifecycle limits. Review of the separately retained exit census is
still part of the private evidence review.

### Activation preparation

The maintainer branch verified the assembled local E11 and E12 originals
against all 221 references, including the published historical sources,
and ran the affected 142 tests before preparing the pins. The original
captures are kept under the ignored local archive path on the operator's
Linux and Windows checkouts. The source publishes only this summary,
hashes and the fixed work order. The work order covers the requested
private 54-client measurement as a single bounded attempt. The missing-pin
controls explicitly remove the configured pin while exercising refusal.
The prospective release still needs exact-SHA verification and a normal
native close before claiming capacity.

## Independent review correction at f65f821

Risk L. Start on clean `f65f8216da64737ddd14bf29d9985059aba25986` in
`feature/sp2-capacity-successor` in the same isolated checkout. Close
two evidence gaps before activation. Keep the two authority pins empty,
the cohort at 54, the parent archives read-only, and catalog activation
outside the private qualification and episode close.

| Requirement | Verification |
| --- | --- |
| A verified row must prove its own check | Join the durable checks to their client and service. Use native observed HTTP owner, URL, marker and correlated content trace, the observed DNS address and hostname, typed gateway and resolver values, and distinct exact lease readings with at least two stable samples. Derive expected values from the maintained fixture and qualification run. Keep DNS subject binding through the check association when the persisted DNS observation contains no device field. Reproduce false positives with altered rows, check a simulated control, and verify the actual E12 bytes in place. |
| A private successor close completes only with coherent evidence | Require a zero qualification exit and sealed status, matching indexed admission/result and external references; an indexed, normal owned exit with a successful matching retirement and empty observed mailbox; and the existing clean exit census bound by path and SHA-256. Preserve the exact verified census bytes and the indexed exit citation in the write-once close. Reproduce successful old closes with failed qualification exit, missing census and unreadable mailbox. Verify a complete offline control and reject incoherent indexed status, exit and census variants. |
| Timing and charges survive invalid evidence and delay | Retain the opening-to-admission and qualification-result-to-close intervals. Qualifying evidence, the ready exit and checksum-verified census must reach the close inside those bounds. Record invalid evidence or exceeded bounds as stopped with real ledger charge. Keep retirement and retry of safe observation available under existing ownership controls. Verify expiry on both sides and retained charge for unsettled work. |

The launcher passes `exit_census_sha256` and the exact checkout-relative
POSIX `exit_census_path` of
`data/services/sp2-governed/<attempt>/exit-census.json` to the existing
`--episode-closing` document. The private capacity census uses the four
existing absence fields `campaign_lock_present`, `error`, `pending` and
`processes` plus `attempt_id`, `source_sha` and the launcher's observed
`observed_at_utc` normalized to UTC (`Z` or `+00:00`). The verifier requires the attempt and
source from the opening and orders the census between the archived exit
observation and close. A digest-valid census for another attempt or outside
that window still stops the close. The store derives the process-exit
locator from the admitted attempt. The CLI checks one contained read, then
embeds its exact UTF-8 text in the indexed close. The legacy E12 parent
keeps its existing minimal census and seal. Reproduce failures before code
changes, then run the focused and affected tests, read-only E12 proof and
the clean local quality gate.

The independent failure cases reproduced against the prior verifier and close.
The amended close verifies the qualification admission seal and both indexed
source references, joins the exit to the indexed retirement status and the
successful claim release, and records a fresh mailbox observation. The
closure clock is taken after these checks. A missing result keeps its full
grant charge. A damaged predecessor index still refuses mutation and leaves
the existing reservation in place. The owned retirement route retains its
existing authority and effect checks even when the episode closes stopped.

The focused suites passed 69 tests. The actual E12 archive and all 221 native
index members passed in place. Altering only the actual product observations
in memory reproduced refusals for a foreign HTTP owner, absent trace marker,
wrong DNS answer and zero stable samples. The stored E11 and E12 manifests
and activation pins stayed unchanged.

## E13 stop and Windows observation correction

Risk L. Maintainer checkout, branch
`feature/server-pt-goal-foundations`, clean starting SHA
`af8ef0c7b04ff2fe32b69a01b2919d3d91a9aa29`. E13 stopped during topology
creation, after 80 counted operations and before any DHCP measurements.
The local Windows CIM command began returning HRESULT `0x80070534`. The
retirement command refused when it could no longer confirm the owned process
command line. The operator closed the disposable document without saving.

| Requirement | Verification |
| --- | --- |
| Observe the exact local process on the installed Windows PowerShell | Use its classic WMI process query for the same PID, parent, image, build and command line. Compare the fresh readings to the E13 launch while available and exercise the actual query after closure. |
| Preserve fail-closed observation | Stderr, a provider error, a missing row for a present PID, malformed evidence or a bad time refuses. An empty successful census remains distinguishable. Convert WMI DMTF creation timestamps to UTC ticks through the Windows management API. |
| Preserve previous evidence | Retain the failed qualification, attempted retirement and operator exit observations independently. Leave the E13 authorization, identity and original records unchanged. Require a new prospective attempt to measure DHCP-03. |

The correction affects the shared Windows process readers for admission,
continuity and retirement. Existing comparison, ownership, effect, budget
and transport rules apply. Focused checks cover the two query paths, a
reported error despite exit zero, empty complete inventory, the timestamp
conversion and retirement identity. Native effects await independent review,
the next exact delivery verification and bounded authority.

### E13 archived result

E13 used build `9.0.1.0858`, channel `file`, and the simultaneous 36/13/5
fixture. All six jobs passed on the executed source.
[Exact-source CI](https://github.com/andres18113/cisco-muejeje/actions/runs/49011534859)

Qualification exited 1 and the ledger recorded the stopped qualification at
80 operations. The retirement CLI exited 2 before sending a close request.
After the operator closed the owned disposable document, two fresh native
observations found no Packet Tracer processes, pending mailbox files or
campaign lock. The old episode still has its original opening and failed
result. The closure observation establishes a free laboratory for a new
attempt while E13's workspace restoration and native capacity stay unproven.

| Local original or seal | SHA-256 |
| --- | --- |
| E13 archived manifest, 45 files | `a92ad4be999248fd4d6cf26247663c45c35145c43bfeff527b0df1a49737567e` |
| Qualification record | `9c0b9c987f9caf411b588cff9e284bd6bca7bc93f839747c9736cc951bb64a02` |
| Retirement refusal | `fcebe9518c3cc63f8dc8cebc568212bf2181a3b0af783ecdd0992a761c25880e` |
| Operator exit census | `86c1cd860c367e482e541f464c6a56df0407de334e8e709c134d5b4f54ce2b7e` |
| WMI identity diagnostic | `46c799310217ba81e5064a65129462030d73e41c8679c9100d6108af04f72efe` |

The actual Windows PowerShell diagnostic verified the WMI path and command
line for the live E13 process and corroborated process creation time with
the kernel. The second diagnostic tested the maintained DMTF conversion
with its own PowerShell process. The read-only checks left the disposable
lab, archive and Windows process configuration untouched.

## Prospective capacity run after E13

Risk L. Continue on `feature/server-pt-goal-foundations` from clean
`2609e5347163c6a5d5fc0ae39fc1bed52a51c84a`. Give the causal correction a
new campaign identity and attempt derived from its charter and both sealed
predecessor records. Reuse the maintained capacity fixture, budget,
qualification, and owned graceful-close checks for the new identity.
Leave the E13 opening, failed qualification and refusal immutable.

| Requirement | Acceptance evidence |
| --- | --- |
| Independent prospective ownership | Validate E12 and E13 local seals and exact charter before reserving one new episode. Cross-using E13's campaign, attempt, charter or ledger refuses. |
| Same protected native contract | Reuse the same 36/13/5 stage and allowances, source and activation constraints, normal-only retirement, lifecycle bounds and final product evidence. Missing parent evidence and wrong grant, profile, source or scope refuse before transport. |
| Demonstrate the correction on the native host | Prove the fixed process query in the actual launcher with the controlled fixture. Retain all observations and hashes privately. Publish the bounded report and code. |

The offline protected-path probe completed both fixture sizes with 11 and 54
simulated starts. It counted 631 and 1,961 operations, respectively. The
capacity probe used 259 setup, 1,542 product, 28 terminal and 130 cleanup
operations. Weighting its calls by the observed E12 wall time for the same
phase and call type projects about 3,659 ordinary seconds before any added
native latency. The 6,000-operation and 10,800-second grant retains 131
protected operations and 5,400 protected seconds. The probe informs the
allocation. E14 must establish the actual cost and result.

### Independent launch review

Risk L. The implementation observed at
`314b5dc4f8327f1ab56c604cf0acc527e02267f7` needs two corrections before a
native start. Two clean checkouts share the mailbox lock, but a lifecycle
claim by itself does not permanently reserve a launch. The Windows census
also discarded any stdout before its last line.

| Requirement | Acceptance evidence |
| --- | --- |
| Reserve exactly one launch across checkouts | While holding the existing lifecycle lock, reserve a permanent launch marker before attempting to start Packet Tracer. The marker is separate from qualification so the same owned attempt can continue into qualification. A second owner, an old qualification reservation or an unverified lock refuses. Release of the working lock keeps the launch reservation. |
| Reject contradictory census output | Interpret the entire trimmed stdout as one census. Verify that two documents cannot be classified as empty even if the last document is an empty list. |

The maintained launcher retains the reservation observation before creating
the process. The change leaves the stage and campaign budgets intact.
Verify the affected coordination and census cases, the exact native
boundary and candidate, and independent review before permitting effects.

A native read-only timing check exercised the complete WMI, process
incarnation and mailbox observation path on its own Python process. Across
15 samples the median was 0.689 seconds and the maximum was 0.774 seconds.
The SHA-256 is
`84a2226c0fe41c62a75bc254d1dd05369fe54b0b974b037f07432f09903cad69`.
This checks local observation latency before opening the lab. DHCP timing
is measured during the governed run.

### Experimental LIVE verification and hosted CI

Risk L. The clean starting source is
`e20699f8ad75489040325519e9c2736aaa68587f`. The capacity launcher previously
waited for all six hosted CI jobs before opening the native lab. The
operator authorized starting experimental LIVE from a clean, locally
verified candidate while hosted CI runs independently.

The recovery charter and launcher require the exact commit and tree,
successful local checks covering the changed behavior, independent review
of the launcher and native controls, and fresh Windows readiness. The
capacity fixture, protected budgets, parent seals, process ownership and
retirement evidence retain their existing authority. Hosted CI remains
delivery evidence and the delivery-purpose source rules continue to apply.

Verify the charter pin, native source matching and the affected authority
and qualification tests. Exercise the launch preflight with local evidence
and a pending hosted run, and with mismatched or failed local evidence.

## E14 stop and the continuity window

Risk L. Maintainer checkout, branch
`feature/server-pt-goal-foundations`, clean starting SHA
`a72ad3678e3ba44f0f7b6eb53c1e28af2c975a01`. E14 (attempt
`3115fff3d79f39501a213d4191b679dc`) created the 54-client topology, then
stopped after 763 operations with no DHCP mode action and no service check.
Restoration, owned retirement and the empty exit census were observed. The
sealed local archive holds 23 originals under manifest SHA-256
`6d387eca0d719ed0cc6d9bf4c34b35177162cf58c1397428b070787867e1c0a1`.

VLAN 10 at HQ spans four switches. A continuity round reads them in turn and
had one fixed 30-second window. The round spent 17 calls and 30,179 ms, and
the window closed inside the fourth reading. The other three readings were
authoritative. The record says `DEADLINE`, with that reading unexecuted and
marked late. Nothing was observed about its forwarding. E11 and E12 have one
HQ access switch and never needed this observation. Routed episodes had the
same defect in SP-1 and already size their window per router.

| Requirement | Acceptance evidence |
| --- | --- |
| A round over every switch of a component fits its window | An invocation that acquires DHCP leases gets 30 seconds per switch of the component, before the leases and before the service requests. The gate's total wait and the time reserved for other groups use the same function. The real observer and gate, at E14's measured cost per call, reproduce three readings and a cut under the fixed window and admit the path under the new one. |
| Late or unknown still blocks | A round that cannot finish in the larger window refuses with `DEADLINE`. A fully read path that does not forward refuses after repeated rounds. |
| Frozen HTTP authority is unchanged | Invocations without DHCP leases keep the fixed window. The scalable HTTP cost model and the C31 pin of 7,849 operations and 2,792 seconds keep their values and tests. |

A static HTTP request across a component of this size keeps the fixed window
and can meet the same limit. Changing it changes the pinned C31 cost, so it
needs its own decision.

The server's static readback listed gateway and DNS as unobservable in E14.
E12 recorded the same two fields as unobservable and its product verified, so
they did not cause this stop.

The stage grant is unchanged. The worst added wait for one HQ component is
90 seconds per episode, against 5,400 ordinary seconds and a projection of
about 3,659. A new native measurement needs a new prospective authority: E14
consumed the single attempt of `SERVER-PT-SP2-CAPACITY-RECOVERY-01`.

### Prepared second recovery

Risk L. `SERVER-PT-SP2-CAPACITY-RECOVERY-02` repeats the same stage, fixture,
budget and normal-only retirement under a new identity.

| Requirement | Acceptance evidence |
| --- | --- |
| E14 is a verified predecessor | A read-only verifier checks the pinned manifest, exact inventory and hashes, then the stopped result, proven restoration, normal exit, empty census and their order. The actual E12, E13 and E14 archives pass in place. Synthetic resealed contradictions refuse. |
| Attempts stay separate | The attempt derives from the campaign, its charter, E12 and E14. No two capacity campaigns share an attempt for one charter digest. |
| Activation follows approval | The operator approved the scope and limits. The reviewed commit pins the charter's SHA-256. Without that digest the campaign derives no attempt and opening refuses. |

### Independent review before launch

An independent read-only review of `a72ad36..7693394` found two defects.

| Finding | Correction and evidence |
| --- | --- |
| The routed window can stop the run as continuity did. E12 settled three routers in its second round at 87,582 of 90,000 ms, and one later round took 56,782 ms. | Invocations that acquire DHCP leases get two 30-second windows per router, in the episode, the total wait and the time reserved for other groups. Two rounds at 56.8 seconds admit under that sizing and refuse under the fixed one. A route that appears after the larger window still refuses. |
| The registered verifier collected a forwarding obligation for each started relayed segment and never compared it. | Every obligation must be met. A record with starts and a missing recovery-forwarding row refuses. |

The review estimated about 4,200 seconds for the run against 5,160
effective ordinary seconds. That margin is smaller than the earlier
projection. The stage grant is unchanged.

### E15 stop and the `enable` transition

The second recovery ran once from commit
`209ee68b6d881b3da35265e1949e956b36dc4d3c`, tree
`4eb36e423cd222ac6178df21cf6fd22890acdd98`, attempt
`b6e44628cd209c19034d82d8e808804b`. It stopped with
`sp2_mixed_product_not_verified` after 879 operations. Restoration was
proven, the owned process closed normally and the exit census was empty. The
run says nothing about capacity: 49 clients were set to DHCP mode, the DHCP
service was never enabled, and all 49 ended on link-local addresses.
The sealed local archive has manifest SHA-256
`baa5ccec592e178900fc34bf471ffe4403a0fa0899a1df78d8af679192d01473`.

| Observation | Evidence |
| --- | --- |
| Both forwarding corrections held | All eight pre-lease groups were admitted. The four-switch round took 39,444 ms, longer than the former 30-second window. The routed groups took 35,919 of 120,000 ms and 52,232 of 180,000 ms. |
| One relay readback decided the run | The BR2 relay row is `executed=False`. Its five DHCP clients were dependency-blocked, and services refused on the missing foundation. |
| The router never left user EXEC | Call 366 entered `enable` and was accepted. Calls 367 to 372 polled the prompt for the complete eight-second wait, and no `show` followed. In E14 the same position needed one poll. This is inferred from the call sequence, because the record discarded the executor's reason. Why Packet Tracer lost the entry is unknown. |

| Requirement | Acceptance |
| --- | --- |
| One lost `enable` does not decide a registered read | The transition enters `enable` at most three times. It is idempotent and precedes any dispatch. One and two lost entries verify the relay; both fail without the correction. |
| Refusals and bounds stay closed | A router that never becomes privileged refuses with no query dispatched. A refused entry is not repeated, and the query call ceiling still ends the transition. |
| The next negative names its step | The relay record adds a `stage` from a closed list. Terminal text and foreign device names stay out of it. |

This changes no window, stage budget or grant. The attempt is spent. Another
one needs a new charter approved by the operator.

### Third recovery

Risk L. The operator approved one more attempt on 2026-12-21 with the same
fixture, limits and normal-close rule, naming product commit
`180b84586219ab002bed54e789d50f90cc8377e8`. A spent campaign derives no
second attempt, so `SERVER-PT-SP2-CAPACITY-RECOVERY-03` needs its own pinned
charter and therefore a later commit.

| Requirement | Acceptance |
| --- | --- |
| The executing commit measures the approved product | Its source difference from `180b845` is limited to campaign registration and stopped-parent verification. Planning, generation, configuration, readiness, terminal, recovery and evidence modules are identical. |
| E15 precedes the attempt | The parent verifier reads E15's own archive and campaign. E14's seal in its place, an altered member or another campaign's ledger refuses. |
| Earlier campaigns keep their identity | The E14 and E15 attempt identifiers still derive to their recorded values. |

### E16 stop and the console opening

The third recovery ran once from commit
`15049d03aaeb3863d06d3958c9c71639a6f6e898`, tree
`fe4a6551c179fadcb1b3b1205e29939eae0a39a8`, attempt
`3640f68d05cd25e59069db6a56dc6782`, run `2026-12-22T02-59-58Z-5f844b24`. It
stopped with `sp2_mixed_product_not_verified` after 895 operations.
Restoration was proven, the owned process closed normally and the exit census
was empty. The sealed local archive has manifest SHA-256
`b804302be8f509370385c2ce39d06b002ad80508fbefd90373a18b5862d132e8`.

| Observation | Evidence |
| --- | --- |
| The first failed step is the BR2 relay readback again | Its record names `stage=session_not_ready`. All eight pre-lease groups were admitted. |
| The console never opened | The call order was labelled by running the production code against the simulator. After `no` answered the setup dialog, Return was entered at call 363, and calls 364 to 368 saw no EXEC prompt. In E15 the same console opened and then ignored `enable`. |
| The relay readback alone had no second try | Route, interface and trunk readbacks poll to convergence. The BR1 switch showed the same Return screen moments later and opened at once. |
| No client leased | 49 clients were set to DHCP mode and ended on link-local addresses. Five BR2 clients were blocked. DHCP, DNS and HTTP services never started. |

Why Packet Tracer ignores an entry on this console is unknown. The brief and
charter for this recovery said that E15 took no DHCP mode action. That was
wrong: it took 49. The charter's bytes stay as executed.

| Requirement | Acceptance |
| --- | --- |
| No single ignored console entry decides a relay read | An expired opening is repeated at most three times, and a relay read that was never sent once. A stale, incomplete or foreign capture is never repeated. An ignored `no`, Return or `enable`, alone or together, verifies the relay. |
| The console is answered only for what it shows | The later text in the transcript decides between the dialog and the Return screen, so `no` is never entered as a command. |
| Refusals stay closed | A console that never opens refuses with nothing dispatched. An attributed wrong helper fails on its first reading. |

No window, stage budget or grant changes. Another attempt needs a new charter
approved by the operator.

### Fourth recovery

Risk L. `SERVER-PT-SP2-CAPACITY-RECOVERY-04` has its own pinned charter, with
the fixture, limits and normal-close rule of the third recovery and E16 as its
predecessor. It registers an attempt and grants none: the operator must approve
the exact executing commit. A router-only probe was considered and dropped. It
would need a campaign of its own and exercise the same console openings that
this run records before any lease.

| Requirement | Acceptance |
| --- | --- |
| E16 precedes the attempt | The verifier reads E16's own archive and campaign, and refuses an earlier seal in its place. |
| Earlier campaigns keep their identity | The recorded attempt identifiers still derive to the same values. |

### E17 stop and the dropped entry

The fourth recovery ran once from commit
`54d7577a703a099d92b290765d3ab6338556ff4d`, tree
`f5c13be4b160fce35aa076b0f47623144a50f703`, attempt
`4337b37f8cabce761a863b218e9f5964`, run `2026-12-22T13-15-07Z-0d06e8e9`. It
stopped with `sp2_mixed_product_not_verified` after 890 operations.
Restoration was proven, the owned process closed normally and the exit census
was empty. The sealed local archive has manifest SHA-256
`1d72b45992ff0524a8ee952bc37a9934b2a3998296fbff922898b524af73611a`.

| Observation | Evidence |
| --- | --- |
| The first failed step is the BR2 relay readback, one entry later | `no`, Return and `enable` each worked at once. The `show` was sent and its reading is `executed=True`, `complete=True`, `identity=not_observed`, with one page and no pager. |
| The text read back was not the answer | The real output fills more than one page, and the attribution script found the command on no console. |
| E15, E16 and E17 are one fault | The same console dropped one entry in each run: `enable`, Return, `show`. The earlier corrections each covered one entry. |
| No client leased | 49 clients were set to DHCP mode and ended on link-local addresses. Five BR2 clients were blocked. |

The text itself is not in the record. A log line that redraws the prompt fits
every recorded field and reproduces the same record in the simulator. Why
Packet Tracer drops the entry is unknown.

| Requirement | Acceptance |
| --- | --- |
| An idle prompt without the command is not an answer | The shared executor waits for the command. A command that only appears late is read without being sent again. |
| No dropped entry decides a read | A test drops each of the six entries of the read, once and twice, silently and with a log line. A new entry fails that test until it is covered. |
| Repeats stay bounded and read-only | A registered query that never appeared is sent at most three times. A pager key is repeated only while the transcript is unchanged. |
| Refusals stay closed | A console that drops everything refuses with `stage=command_not_seen`. Foreign, stale and incomplete captures stay final. |

### Fifth recovery

Risk L. `SERVER-PT-SP2-CAPACITY-RECOVERY-05` has its own pinned charter, with
the fixture, limits and normal-close rule of the fourth recovery and E17 as its
predecessor. It registers an attempt and grants none: the operator must approve
the exact executing commit. The parent and identity requirements of the fourth
recovery apply unchanged.

### Independent review of the fifth recovery

Codex reviewed `7693394..71598e2` before any launch and reported eight
findings. Each was checked against the code and corrected:

- A late first answer could stand in for a second dispatch that was still
  printing. The attributed transcript must now end the answer itself, and two
  echoes of the query in one window are refused.
- A dropped `show` followed by a blank redraw is recognized as unseen.
- The relay runtime no longer repeats the executor's read. One relay read
  sends at most three queries inside one call and time budget.
- A repeated pager key is delivered only if the same bridge call still sees the
  unchanged transcript, and a page that arrives after the deadline is refused.
- `enable` is repeated only at an unchanged user EXEC prompt.
- RECOVERY-05 requires its commit to be published, as its charter says.
- The dropped-entry sweep checks the final session mode, and separate tests
  cover a log line at the pager.

An unfinished relay page capture now repeats the bounded query. The charter was
amended to say so and pinned again. It had never been opened or launched.

A second review, limited to `93ba85c`, reproduced four more defects, now
corrected with a failing test for each:

- A lost pager key followed by a log line and a redrawn prompt passed as the
  last page, which could hide a second helper address. A window that keeps the
  pager and adds only logs and prompts is not progress.
- One lost Ctrl+C at a held pager ended the read. The key is repeated inside the
  same budget, only over the unchanged transcript.
- A repeated `enable` checks the user prompt in the script that enters it.
- Only a line that is an echo of the query counts as a second dispatch, so a
  description quoting the command is accepted.

A third review of `e0cdacb` found two variants of those defects. The pager rule
now uses the measured Packet Tracer behavior: `--More--` is erased when the
pager moves, so a window that still starts with it and adds only logs and
prompts is a lost key, on the same line or after buffer rollover. Each repeated
Ctrl+C is guarded by a new reading of a pager that is still held.

A fourth review of `2556f06` found three more variants. Instead of adding
examples, `test_no_noise_over_a_held_pager_hides_the_next_page` sweeps the
155 sequences of up to three noises (log line, same-row log, blank line, partial
marker redraw, prompt), whole and rolled. None hides a different helper, and all
recover when the pages agree. Progress now needs a row that is not a log, a
prompt or a piece of the marker, and a cancellation that lands late is accepted.

A fifth review of `209ff10` showed the same noise before the first page key. The
sweep now covers three moments: before the first reading, between that reading
and its attribution, and after a lost key. A first page held under a redrawn
prompt fails its capture, is cancelled and is read again within the three sends.

A sixth review of `8d8f7aa` used the padded native marker and a redraw right
before the first key to join leftover text with the next page's first row. A
continuation page with such a row is now refused and read again. The sweep adds
that moment and the native marker: 155 sequences in each of 16 settings, run
with matching and with conflicting pages.

A seventh review of `f9b4fec` hid a second helper behind a one-character marker
remnant and behind a prompt that `getPrompt()` did not report. The root cause was
the parser, which skipped a helper row it could not anchor. It now refuses any
answer whose helper mentions are not all read, so garbled text can make a relay
unobservable but cannot verify it. This last correction was not reviewed again.

### E18 result and registered acceptance inputs

E18, the one attempt of `SERVER-PT-SP2-CAPACITY-RECOVERY-05`, ran at
`9e5f233492b01243b89658a3c4b44e04df48f1eb` (tree
`b522f12a5fda3604b115ad522e288c32505ed31f`) and completed. All 54 clients
(36 HQ, 13 BR1, 5 BR2) hold a lease attributed to their own pool and passed
gateway, DNS, the DNS negative control, HTTP by IP and HTTP by hostname. Their
addresses and MACs are unique and equal the server's three pool tables. The run
used 2,221 operations and 4,334 s. Restoration, normal exit and an empty final
census were proven. The sealed manifest is
`4b4eea88964c5290604d54a6c46b3792cd70e8429d3566fa473487eca34ad697`.

This is the private capacity milestone, not public acceptance. One pass does not
show that Packet Tracer stops losing console entries. For the registered work
order:

- `sp2_accepted_capacity` verifies the sealed run: identity, grant, durable
  product checks, exact client and pool-table agreement, an unchanged lease
  between the last two observations, owned exit and close. Synthetic archives
  test the acceptance and each refusal.
- The default catalog has a second grant, limited to the exact measured
  54-client policy and citing that seal.
- `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-01` names E18 as its capacity parent. It
  previously named E14, which stopped. The campaign has never been opened.

Both registered episodes remain unverified until separately authorized LIVE runs.

### E19 stop on the registered path

E19, the one episode 1 attempt of `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-01`, ran
at `60d4a0d2c5eff42333821fab65ac173167cfb116` and stopped before any
configuration write, after 183 operations and 276 s. The DHCP relay baseline of
`BR1-EDGE-RTR-01:GigabitEthernet0/2` and `BR2-EDGE-RTR-01:GigabitEthernet0/1`
returned `relay_helper_unreadable` and the handler refused with
`e5_contradiction`. No client reached DHCP acquisition. Restoration, normal exit
and an empty final census were proven. The sealed manifest is
`1d784544a728f88f1fe865697ef8120eb23cd4784d4fa57aff7328cd0d104e02`.

What the record proves:

- Both reads were executed, fresh, complete and attributed to their router.
- In the final census both ports were `unassigned` and administratively down.
  All three routers answered completely, so lost console input does not explain
  the stop.
- `sp2_mixed_final_inventory_incomplete` followed from the refusal: no client had
  an address and the two named pools did not exist.

Not proven: that an unaddressed port prints `Internet protocol processing
disabled` and no helper row. The console text was not kept. The parser rule below
rests on that documented IOS form, so a different native answer still refuses.

Only the registered path has a relay binding, so no private run made this read.
Comparing both paths found every check that only the registered one runs:

| Registered-only check | State before this change |
| --- | --- |
| Grant match, relay binding, complete projection, default catalogs | Passed natively in E19 |
| Relay baseline before the first write | Failed in E19 |
| Durable record check, `sp2_public_record_findings` | Never reached natively. Rejects the sealed E12 and E18 products |
| Default service polling interval, 0.25 s instead of 8 s | No effect on success: all 130 sealed HTTP fetches succeeded on their first inspection. Bounded by the same 8 s window |

The third row was a second defect. The check required pool names in alphabetical
order. Packet Tracer listed `serverPool`, `BR2_DATA`, `BR1_DATA`, the creation
order, in both sealed runs. The simulator sorted its pools, so no test failed.
The next registered run would have served every client and then been rejected.

| Spec | Requirement | Acceptance check |
| --- | --- | --- |
| R1 | A port shows no helper only when one whole section of the exact interface holds its state row and the disabled statement alone. Log lines and the closing prompt may stand beside it. | Parser cases for cut, altered, repeated, mixed and foreign answers; the registered handler passes with unaddressed ports |
| R2 | The read after configuration accepts exactly the expected helper. A helper hidden before addressing stops the run before any service effect. | Handler test with a hidden helper; continuation-row test |
| R3 | An unreadable helper answer keeps at most about 700 characters: only statements that `show ip interface` is known to print, up to their first unknown word. All other text is replaced by its length. | Durable record test; credentials with, without and after a keyword never appear |
| R4 | Pool listings must name each pool once, in any order. | Workflow test with missing, repeated and foreign pools; both sealed products pass a local replay |
| R5 | A new campaign, `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-02`, has its own charter, ledger and attempts. The first keeps its records and accounting, and no command can open it. | Registered authority tests |

R2 also closed a gap: the read after configuration ignored a second helper on a
continuation row and reported `verified`. Baseline and readback now share one
strict reader.

A hidden helper is found only after E5 has written. IOS offers no attributed read
of it before addressing that this project has qualified, and the owned fixture is
disposable. The run then fails and withholds the clients behind that router.

Both registered profiles remain unverified. No LIVE run is authorized.

### Independent review of the registered correction

A read-only Codex review of `f9b4fec..9fc8585` reported eight defects. Each was
confirmed by a test that failed before its fix.

| Spec | Requirement | Acceptance check |
| --- | --- | --- |
| R6 | A row is a possible further helper only when it holds a number and every word in it can be left over from the pager marker. A plural helper list with one address was cut when it ends the answer or ends at the pager. Statements, log messages with or without a timestamp, and prompts never make an answer unreadable. | `test_sp2_relay_answer_corpus.py`: 765 valid answers read, 846 damaged ones refused |
| R7 | An interface state is one console row, and an answer holds one section, counting damaged headers. A cut header cannot take the state or helper of another interface. This also corrects the shared `show ip interface` and `show interfaces` readers. | Cut headers before and after the section |
| R8 | A helper row beside any `Internet protocol` statement about processing is unreadable. | Baseline and readback cases |
| R9 | In every frame, each lease row of every pool belongs to one planned client of that pool, inside its range, once. The stable samples of a client equal its verified lease; an earlier sample, or a scan of another group, may show an earlier address. | Repeated, foreign, misplaced and relabelled rows refuse; clients that settle at different samples pass; all 390 rows of the sealed E12 and E18 products pass |
| R10 | The capacity parent proves the exact planned pools, one whole raw scan for each, final leases equal to the verified ones, the exact server, ports, masks, grant and attempt, and an empty mailbox after exit and at close. | Contradictory archives refuse; the sealed E18 archive passes |

R3 was replaced: a list of credential keywords missed SNMPv3 values and any value
wrapped onto the next row.

The trunk evidence keeps the raw `show interfaces trunk` text by its own contract.
It was not changed.

A second review of `9fc8585..e00da08` found close variants of these defects and one
false refusal: R9 first applied the longest stability window of a group to every
client, so a valid run whose clients settled at different samples would have been
refused after its only attempt. Checking the opposite risk also showed that the R7
section count read the IOS 15 word `IPv4` as an interface. All were reproduced
before their fix. The specs above state the corrected rules.

A third, narrow review and a comparison with the previous code showed that R6
still refused valid answers with an unknown statement or a timestamped log. R6 now
refuses only evidence of damage. Of the 765 valid answers, `9fc8585` read 723 and
the corrected reader reads all. The rows follow the documented IOS form: no native
capture of a complete answer exists, so the LIVE result remains unproven. R9 gave
the verdict of the previous code in 156 variations of the sealed traces.

### E20 stop on one unreadable reply

E20, the one episode 1 attempt of `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-02`, ran
at `8d4cbc8c3eb477c433c69b88a9e904e6f4d62f2e` and does not qualify. Both relay
reads before and after configuration, 11 of 11 leases, all gateway and resolver
reads, 10 of 11 DNS checks and 21 HTTP checks passed natively. The DNS check
`svc/verify-dns/3537840d77625a44` of `HQ-DEFAULT-PC-02` was `malformed` with
`not_a_json_object`, which blocked two later checks of the same client.
Restoration, normal exit and an empty final census were proven. The run used 767
operations and 1,844 s. The sealed manifest is
`0b7c0c929d72264d33706e111cc210e87611e1425ad1bf59c95e20ae71eed730`.

What the record and the code prove:

- The reply was the one that types `ping`, not a read-only query. Repeating it
  would repeat an effect, so no retry was added.
- That script ends only in a serialized object or in `PT_ERROR:`. The text was
  damaged between Packet Tracer writing it and this project reading it.
- Packet Tracer writes a reply under its final name. The reader opened it as soon
  as the name existed and deleted it afterwards. Measured offline on Windows with
  an equivalent writer and no pause between polls, the old reader accepted 114
  empty replies in 20,000, and 73 to 99 in 300 when the writer took 2 ms. The
  corrected one accepted none in 3,300.
- A replay of the durable record check on the E20 product, with the three checks
  of that client completed from another client, reports no other finding.

Not proven: that this race is what E20 met. Its text was not kept. The correction
also assumes that Packet Tracer opens the reply without sharing deletion, as Qt
and the C runtime do. If it does not, S2 will describe the next bad reply.

The per-operation process check took 1,319 of the 1,844 s: two PowerShell
launches before each of 767 operations. The handle-bound reader of the cold HTTP
path already gives the same answer from the operating system in milliseconds.

| Spec | Requirement | Acceptance check |
| --- | --- | --- |
| S1 | A mailbox reply is returned only after its writer has closed it. Every finished reply, an empty one included, is returned unchanged. A fire-and-forget reply that is still open stays owned. | `test_file_bridge_unfinished_reply.py`; native Windows measurement |
| S2 | A reply that is not a JSON object records its length, its outer braces and where parsing stopped, and none of its text. | `test_a_malformed_reply_records_its_shape_and_none_of_its_text` |
| S3 | The per-operation process check may use held handles and a fresh process table while they confirm the paired process. Anything they do not confirm is decided by a full reading. No process state gets a different verdict than a full reading gives, and the mailbox is listed every time. | `test_continuous_lifecycle_reader.py` compares both readers on each state |
| S4 | A new campaign, `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-03`, has its own charter, ledger and attempts. The two stopped ones keep their records and accounting, and no command can open them. | Registered authority tests |

### E21 passed and E22 stopped

Both ran at `5bf121811f72f6e51a1a66fff24cfc4bbd3c67cc` under
`SERVER-PT-SP2-REGISTERED-ACCEPTANCE-03`. Restoration, normal exit and an empty
final census were proven for each.

| Run | Profile | Result | Operations | Qualification | Process check | Sealed manifest |
| --- | --- | --- | ---: | ---: | ---: | --- |
| E21 | 11 clients | Every required check verified | 774 | 348 s | 18 s | `2a2064e60ff0a97d0f6e67e69f97bc424a1a668211b5155cc9b4094b14797d9d` |
| E22 | 54 clients | Stopped before the first client start | 1,217 | 524 s | 13 s | `16363f54f90bbf599b0ed8bbcc8d24177d6544fe6067490359f3a4c897d082bb` |

E22 configured everything and read both relays. Its first DHCP census refused with
`pool_unscanned:serverPool:backend_scan_refused`, so no client was started. The
final census shows why: the `serverPool` table held 36 rows in which
`10.80.1.23`, `10.80.1.34` and `10.80.1.44` were each leased to two clients, and
three HQ clients had no address. The refusal was correct. Packet Tracer itself
gave one address to two clients.

The faster process check (S3) changed when this can happen. In every sealed run:

| Run | Clients | Configuration start to service start | Clients started by the product |
| --- | ---: | ---: | ---: |
| E12 | 11 | 425 s | 11 |
| E20 | 11 | 470 s | 11 |
| E18 | 54 | 790 s | 54 |
| E21 | 11 | 152 s | 0 |
| E22 | 54 | 236 s | 0 |

In the slow runs the clients had fallen back to a link-local address before the
pools existed, and the product then started them one at a time. In the fast ones
they were still asking, and all requested an address when the pools appeared. This
is a consistent association in five runs, not a controlled experiment. The order
that worked was never a requirement; the slow check produced it by accident. E21
is valid, but its clients took the same unordered path as E22 and were not
started by the product.

Specs for the next change:

| Spec | Requirement | Acceptance check |
| --- | --- | --- |
| S5 | No server DHCP effect is sent while a selected client is still asking for an address. The product waits, with read-only checks and a finite bound, until none is asking: each one reports link-local, already has an address, or is not in DHCP mode. It then starts the link-local clients one at a time. A client that never settles stops the run before the first service effect. | Simulator with fast configuration: concurrent requests produce repeated addresses without the wait and none with it; the E12, E18 and E20 order is unchanged |
| S6 | A refused lease scan records the specific reason and the conflicting rows in the durable record, not only `backend_scan_refused`. | Replay of the E22 scan names the repeated addresses |
| S7 | A new campaign, `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-04`, has its own charter, prefix, ledger and allowance. Campaign -03 stays registered with its full charge and cannot be opened. | Authority tests for the four campaigns |

The 11-client registered profile is verified in E21. The 54-client registered
profile is unverified, so SP-2 is not complete.

#### Settled clients before the pools

S5, S6 and S7 are implemented. E23, below, is their first native run.

- **Wait.** Before the first service effect the product reads only the clients,
  every 10 s, for at most 300 s. An unread client counts as asking. The record
  keeps the time waited and the state counts. The fallback time to link-local has
  no native measurement. The sealed slow runs only bound it, below the 425 s to
  790 s between configuration and service start, so 300 s is an assumption that
  the next 11-client run measures.
- **Why link-local is safe.** In the sealed E18 record all 54 clients were
  link-local at the first census, and each product start then added exactly one
  lease. A link-local client did not ask again by itself.
- **Old and new order.** With clients still asking, the simulator repeats
  addresses in the previous order and stops as E22 did. With the wait it verifies
  every client. With clients that already settled, the only difference is one
  more client read.
- **Changed simulators.** Two shared harnesses left a waiting client without an
  address for ever. They now fall back to link-local, as E18 recorded. Their
  assertions about the outcome did not change. The endless request is now the
  refusal case.
- **Refused scan.** On the sealed E22 table the new record names
  `duplicate_or_conflicting_lease_identity` and the six rows that share
  `10.80.1.23`, `10.80.1.34` and `10.80.1.44`.

### E23 stop and one start at a time

E23 ran 11 clients at `867a86e996e8ebb6e4de479337696db9a993695d` under campaign
-04. It used 913 operations and 499 s. Restoration, normal exit and an empty final
census were proven. Sealed manifest
`a0b32dc5bfac75d421ea20283ed5cee8f3e5351b6e79f7a2844c4603f3d142e9`.

The settling wait worked: all 11 clients were link-local after 70 s. All 11 were
started and held correct leases, gateways and DNS servers. `BR1-DEFAULT-PC-02` and
`BR2-DEFAULT-PC-02` then got no answer to HTTP by IP or to DNS, in separate phases.
The other nine clients passed every check.

| Run | Shortest time between two starts | Clients without an answer |
| --- | ---: | --- |
| E12, 11 clients | 8.8 s | None |
| E18, 54 clients | 8.8 s | None |
| E20, 11 clients | 8.7 s | None (one unreadable reply) |
| E21, 11 clients | No product starts | None |
| E23, 11 clients | 1.3 s | The middle client of each branch |

The start loop never waited for the previous exchange to end. The affected clients
are the only ones whose relay served a start just before and just after theirs.
E20 used the same addresses and order and passed. This supports overlapping starts
as the cause and does not prove it: E23 kept neither the DNS text nor any ARP table.

| Spec | Requirement | Acceptance check |
| --- | --- | --- |
| S8 | One client start is outstanding at a time. Each census after a start is at least 10 s after it. The next client starts only when the last one holds its lease, or is link-local again with no lease row after 6 censuses. While an exchange stays open, no other client starts. | Tests for an immediate, a slow, a failed and an endless exchange |
| S9 | A client with a lease and no answer is explained by the record: the unfinished DNS text is kept, and when the product is not verified the terminal keeps each router's raw ARP table. No verdict depends on that table. | A stopped run keeps the ARP rows; a passing run sends no extra read |
| S10 | Campaign -05 has its own charter, prefix, ledger and allowance. Campaign -04 stays registered with its full charge and cannot be opened. | Authority tests for the five campaigns |

Codex reviewed the diff once, read-only. It found no way for starts to overlap
under S8. Two findings were corrected: text that is not an address no longer counts
as settled, and a census that cannot be spaced from a start now reads nothing. Two
were kept as limits: the 300 s settling bound counts pauses and not reads, and a
lease scan refused during the first passive window is not recorded when a later
census is clean. For 54 clients the pauses alone can reach 3,660 s of the 5,400 s
ordinary budget. A run in which many clients fail can therefore exhaust the budget,
and it then stops without another start.

### E24 and E25: both registered profiles passed

Both ran at `8d7f0907bb97ea598680948e631501d6d73f4743` under
`SERVER-PT-SP2-REGISTERED-ACCEPTANCE-05`, through the registered handler with the
default catalogs. Restoration, normal exit and an empty final census were proven
for each.

| Run | Profile | Checks verified | Operations | Qualification | Sealed manifest |
| --- | --- | ---: | ---: | ---: | --- |
| E24 | 11 clients | 93 of 93 | 895 | 548 s | `5f060b91858879507d17206e02a8770f058d9b97cd7c4a255f61d51debc6855a` |
| E25 | 54 clients | 437 of 437 | 2,371 | 1,566 s | `a77a5efe6f72dd561c858e250e7cc21ef6c11c3d40f6686b828eacd7dacd4603` |

Every client was link-local before the pools existed and was started by the
product. Each one held its lease at the first census after its start, and the 54
addresses are distinct. No two starts were closer than 11.7 s.

| Phase | E24 | E25 |
| --- | ---: | ---: |
| Configuration | 151 s | 197 s |
| Wait for settled clients | 76 s | 54 s |
| Paced client starts | 138 s | 688 s |
| Service checks | 127 s | 465 s |

The largest part of E25 is the pacing, about 12.7 s for each client. It is kept on
purpose: 8.7 s worked and 1.3 s did not, and nothing between them was measured.

What the two runs establish, and what they do not:

- The time to reach link-local is now observed. Pauses of 70 s, 70 s and 50 s
  were enough in E23, E24 and E25, so the 300 s bound held with margin.
- E23 failed with starts 1.3 s apart, and E24 and E25 passed with paced starts.
  This agrees with overlapping starts as the cause of the E23 stop. The mechanism
  inside Packet Tracer was not observed.
- The scope is the two measured cohorts on build `9.0.1.0858` over the `file`
  channel. Other demand, addressing, builds and channels are not qualified.

S5 to S10 are met. Both registered SP-2 profiles are verified. Delivery is pending:
hosted CI on the delivery commit and an independent audit.

## Corrections after the independent audit

Risk L. Base `41ad399e94ad2d87426060eecd8f917f9a48ecfe`, clean, on
`feature/server-pt-goal-foundations`. The audit accepted the E24 and E25 evidence
and failed the delivery code on five findings, B1 to B5. This section holds their
specs. The four public inputs, the grants, the catalogs, the sealed archives and
the closed campaigns do not change.

### Specs

| Spec | Requirement | Accepted | Refused |
| --- | --- | --- | --- |
| S11 (B1) | A lease reply proves something only about the server, port, process, pools, windows and capacities that were requested. | The planned server and port, both found, no error, each requested pool once, its requested window and its planned capacity. Every E12 and E18 census reply. | Another server or port, a missing device or process, an error, a pool that was not requested, a missing or repeated pool, a shorter or longer window, a capacity that is missing or differs from the plan. |
| S12 (B2) | Recovery compares the observed policy with the server and port bound to its target. The private qualification still requires its own fixture server and `FastEthernet0`. | Any deployed server name, when the target and the observation agree. | A policy from a server or port that is not the target. For the qualification, any name but its fixture. |
| S13 (B3) | A registered episode opens, and its grant is admitted, only with one verification record for the exact source SHA and tree, in which `linux_affected`, `windows_affected` and `quality_gate` are present and every listed check has exit 0 and a SHA-256 log digest. | The openings of E19 to E25. Extra descriptive fields. For other campaigns, any non-empty `tests_run`, as before. | An empty list, plain names, two records, another SHA or tree, a missing check, a non-zero or non-integer exit, a missing or malformed digest. |
| S14 (B5) | A refusal after the plan is known keeps one row for each selected client and service with the refusal code. Before that, or when the plan exceeds the reporting budget, the record says that the clients are not listed, and why. | Refusals at A8, A9, A10 and A11. | A refused record with no client rows and no reason. |
| S15 (B4) | Recovery reads the complete cohort before the first start and after the last one. Between two starts it reads a fixed amount for each start. Anything that this short read does not confirm is decided by a complete census before another start. | See below. | See below. |
| S16 (S6) | A lease scan refused in the first passive window, or a short read that was not confirmed, stays in the durable record when a later census is clean. A clean later census still allows the run to continue. | Refused, then clean: recorded, and recovery continues. | Refused at the end of the window: stops, as before. |
| S17 | Campaign `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-06` has its own charter, prefix, ledger and allowance. Campaign -05 passed, stays registered with its full charge and cannot be opened. | Authority tests for the six campaigns | A second attempt of -05 |

S1 to S10 stay in force.

### Design of S15

Measured before the design, in the sealed native censuses. E12 holds 12 complete
censuses and E18 holds 55, so 65 starts are observed. In each of them exactly one
row was added, at the end of one table. No earlier row changed, and no client other
than the started one changed. Reading past the end gave the same error at every
index. This is an observation on build `9.0.1.0858`, not a documented rule, so the
short read checks it each time instead of assuming it.

The short read between two starts takes:

- the started client and the next one: mode, MAC, port, address and binding;
- the complete server policy: enabled state, every pool and every exclusion;
- from each pool, the last known row and the indices after it: two, or three for
  the pool of the started client.

It confirms only this state: the policy is the planned one, each last known row is
the same, no pool has a new row except one for the started client, that row has its
pinned MAC, its port and an address that no known row has, and the next client is
still link-local with the MAC of the last complete census and without a lease. The
same classifier that judges a complete census judges the two clients.

| Contradiction after a start | Detected |
| --- | --- |
| Server disabled, or a pool or exclusion changed | Next short read |
| A lease for any other client, in any pool | Next short read, because the table is longer |
| A lease removed or moved | Next short read, because the last row or the length differs |
| One address or MAC leased twice | Next short read, against every known row |
| The started or the next client changed identity | Next short read |
| An earlier row changed in place, or an earlier client changed identity without a lease change | Final complete census, before any dependent check |

The last line is the only delay against the previous design. It can allow further
starts, each with its own evidence, and never a verified result: recovery returns
only after a complete census that follows the last start.

S8 is unchanged: one start outstanding, at least 10 s before the next reading, at
most 6 readings for an exchange, and no start after an unknown result. When the
sixth reading leaves the exchange open, a complete census still checks the cohort,
but it cannot settle that start. For N clients
that all need a start, the reads are 2 complete censuses and N - 1 short ones when
each exchange ends at its first reading. The private capacity profile keeps complete
censuses, because its campaign is closed and its evidence format holds them.

### Tasks

| Task | Specs | State |
| --- | --- | --- |
| Lease reply and server subject | S11, S12 | Done |
| Verification evidence at opening and grant | S13 | Done |
| Client rows on refusals | S14 | Done |
| Short reads and kept refusals | S15, S16 | Done, observed in E26 and E27 |
| Public documents and docstring describe the granted cohorts | Audit section 6 | Done |
| Campaign -06 | S17 | Done: E26 and E27 passed |

### Offline evidence

The previous code, `41ad399`, was run on the same cases.

| Spec | Previous code | Corrected code |
| --- | --- | --- |
| S11 | 16 of 18 changed replies started a client | None does; the two that were already refused still are |
| S12 | Two of three server names were refused | Each name is accepted when the target and the observation agree |
| S14 | No refused record kept a client row or a reason | Every refused record keeps one or the other |
| S15 | N + 1 complete censuses for N starts | 2 complete censuses and N - 1 short reads, for 11 and for 54 clients |

- **Sealed readings.** All 67 complete censuses of E12 and E18 give the same
  verdict in both versions. Cut down to a short read, the 63 starts that another
  start follows are each confirmed with the verdict of their complete census. The
  openings of E19 to E25 are accepted. E24 and E25 kept no raw recovery reading. Their
  final readings did not ask for the exclusions, which is the only cause that the
  new rules report. With the planned exclusions filled in, every client is accepted
  with its lease.
- **Work for 54 starts.** Client rows read fall from 2,970 to 214. Lease indices
  fall from 3,300 to at most 650. The number of dispatches and the pacing do not
  change, so a run is not expected to be noticeably faster.
- **Contradictions.** A substituted server produced each line of the table above.
  Seven deliberate faults in the new rules each made at least one test fail.
- **Native check.** The short read uses the same `getLeaseAt` call, fields and end
  rule as the complete scan, and starts at a later index. It first ran on Packet
  Tracer in E26.

### Narrow Codex repeat

One review of `41ad399..f1ae4bf`, limited to B1 to B5, reported 13 cases. Each
correction began with a failing test.

| Case | Decision |
| --- | --- |
| A confirmed lease disappears and starts continue | Corrected: the lease must stay in the table |
| One MAC in two pools passes a complete census | Corrected: both kinds of reading use one uniqueness rule |
| The private acquisition profile accepts a lease reply about another server | Corrected: it uses the same S11 request |
| A recovered client is missing from the final census | Corrected: that client is blocked, also after an early stop |
| A settlement that could not be recorded leaves its client as recovered | Corrected: no client is reported as recovered |
| An uppercase digest is refused | Corrected: accepted |
| A malformed SHA, tree or numeric digest passes | Corrected: refused |
| A refusal with no selected client gives no reason | Corrected: the reason is recorded |
| An absent pool in the passive window leaves no record | Corrected: recorded |
| A short read without a client binding leaves no record | Corrected: recorded, and a complete census decides |
| A seventh reading settles an exchange | Corrected: the sixth reading decides |
| A client missing from the first census does not stop the others | Kept: it is blocked alone, as in the previous code. It is no evidence about the others |
| A waiting client changes its MAC, and the census that follows misses another client | Kept: that census decides the new identity, and the final census must show every recovered client |

The review ended with these corrections; it was not repeated.

### E26 and E27: both profiles passed on the corrected code

Campaign `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-06` ran on 2026-12-24 at commit
`4b939ef260bff5f239fa354e4059de1c9375b5eb`, tree
`4e6c6e7d24931fe60c4f760e8ec0396ceafe181f`, on build `9.0.1.0858` over the `file`
channel. Each episode had one attempt.

| Episode | Clients | Service checks verified | Complete censuses | Short reads | Operations | Sealed manifest |
| --- | --- | --- | --- | --- | --- | --- |
| E26 | 11 | 93 of 93 | 2 | 10 | 886 | `3ab929a51897ea98f4b5fc228113e3e9ff18898133a2e416e420b28d1447d9c0` |
| E27 | 54 | 437 of 437 | 2 | 53 | 2,369 | `84ee79a08505bb8d999505bd7c902a403ca725554a7d71576c86e0cfef75ab55` |

- Every client held its lease at the first reading after its start. No short read
  needed a complete census to decide, so that fallback has only offline evidence.
- Both workspaces were restored and both Packet Tracer processes closed normally.
- The counts are service checks. In each run the configuration stage as a whole was
  `PARTIAL`, as in E24 and E25: the gateway and DNS of the server's static address
  cannot be read back (one check), and the checks outside the authorized scope were
  skipped (7 in E26, 10 in E27).

| Phase | E26 | E27 |
| --- | --- | --- |
| Configuration | 153 s | 197 s |
| Evidence and settling before the first start | 86 s | 71 s |
| Client recovery | 139 s | 658 s |
| Service checks and release | 129 s | 453 s |
| Whole episode, with launch and close | 10 min 53 s | 27 min 4 s |

Recovery took 688 s in E25 and 658 s in E27. The 10 s after each start, 540 s for 54
clients, are the largest part and are required by S8. The short read reduces the
work on the server and not that wait.

Before these runs one Windows test failed: it expected all seven sealed openings, and
the Windows checkout holds part of the archive. Commit `4b939ef` corrected the test,
and every check was repeated on that commit: Linux 9,821 passed and 23 skipped,
Windows 2,419 passed and 12 skipped. The Windows scripts exclude three tests by name;
pytest printed two of them as deselected.

Known and left as it was: one contradictory relay stops every service, and the
mailbox reader assumes that a rename makes a reply complete.

## Corrections after the final adversarial review

On 2026-12-24 an independent review of `d316147` accepted the E26 and E27 evidence and
returned FAIL for the code, with eight blocking findings (F1 to F8), one major (F9) and
one minor (F10). The earlier corrections fixed the reported examples and missed other
forms of the same faults. These specs therefore define the whole class first: what a
reading may decide, what a confirmed lease is, and what a refusal must keep.

### Specs

| ID | Requirement | Accepted | Refused or recorded |
| --- | --- | --- | --- |
| S18 (F1, N1) | Only a paced reading can settle a client start, and one start has at most 6. The lease that this reading shows is the confirmed one. The complete census that follows an unconfirmed short reading judges the whole cohort, and can stop the run, but never settles that start and never supplies its lease. | A start settles in the first paced reading that shows it without doubt, also when only the next client was in doubt and the census agrees. | Any doubt about the started client or the shared state leaves the start open for the next paced reading. A census that shows another lease than the paced reading stops the run. |
| S19 (F2, N2) | A confirmed lease is its address, MAC, port and pool. Every later complete census must show the same one, and so must every sample of the stable lease check of the services, joined to its row. | The same lease. A client whose lease recovery did not confirm stays outside this rule. | A lost row, also in one sample only, another address, MAC or port, or two clients that exchanged addresses. |
| S20 (F3, N4) | A reading of a client is one observation only when its address and its binding were both read and agree. A complete census applies this to every client, a short reading to the started and the next client. | All 3,102 client readings of E12 and E18, where both agree. A client still asking, when both show it. | A disagreement or a missing part is recorded, and the start stays open. |
| S21 (F4, N4, N5) | The record of a refused, unconfirmed or replaced reading holds the whole reading as it was received: every client, binding, policy and table entry that was read, and the cause of each part that was not. Nothing selects which values are kept. A summary names the refused tables and the rows that differ from the last known table. | A clean reading adds nothing. | A cause without the reading behind it. |
| S22 (F5, N6) | An error during a reading, or while it is judged, keeps in the same form every part that was read before it. | An error before anything was read records only its type. | Any part that was read and is missing from the record. |
| S23 (F6) | Each selected client and service pair of a refused run carries the refusal code, also when the plan has no check for the pair. A pair without checks in a run that was not refused says so. | One row for each pair | A pair with no check, no limitation and no code |
| S24 (F7, N3, N7) | After configuration, a failed relay blocks only the clients that depend on it. Their checks are `dependency_blocked` with that relay as the cause, whatever fails later, their DHCP mode is never written and they are never started. The other segments continue, and the run is not `verified`. | A failed relay, when every failed row belongs to a relay, every other effect is known and no dependent client was changed. | Any other failed row, or a dependent client that was already changed, stops every service, as before. An action whose outcome is unknown stops every service, with or without a failed relay. A conflicting or unreadable helper that is found before the first write still refuses the run with no effect. |
| S25 (F8) | A finished mailbox reply is returned with its exact text, line endings included. | LF, CRLF, CR and mixtures of them | A changed character |
| S26 (F9, N8) | Maintained documents hold no local account or computer name, and a test reads all of them. Sealed evidence, documents pinned by hash and past commits stay as they are, because their hashes prove the runs. | Generic paths such as `%USERPROFILE%` | A maintained document with an account path |
| S27 | Campaign `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-07` repeats both profiles. Campaign -06 passed, keeps its full charge and cannot be opened. | Authority tests for the seven campaigns | A second attempt of -06 |

The review of `9621748` returned FAIL with six blocking (N1 to N6) and two major
findings (N7, N8). Most were new forms of the same faults, so the specs above were
rewritten and not only the code: S21 and S22 no longer let the code choose what to
keep, S18 and S19 compare leases instead of states, and S24 names unknown effects.

S18 replaces the last sentence that the design of S15 added to S8. S24 fulfils SP2-03:
"Required shared-path failures block their dependents without contaminating independent
segments". E12, E18 and E24 to E27 must be accepted as before.

S23 adds the code to the pair. When a run stops after its first effect, each planned
check keeps the cause `not_executed`, as before.

### Tasks

| Task | Specs | State |
| --- | --- | --- |
| One judgement of a reading, confirmed leases, kept evidence | S18 to S22 | Implemented; LIVE repetition pending |
| Refusal code on every pair | S23 | Implemented |
| Relay containment | S24 | Implemented; LIVE repetition pending |
| Exact mailbox replies | S25 | Implemented |
| Local names in maintained files | S26 | Implemented |
| Campaign -07 | S27 | Implemented; LIVE repetition pending |

### Log

- The new recovery tests ran on both versions of the code. On `d316147`, 62 of the
  first 72 cases failed; the other 10 describe behaviour that had to stay. All pass on
  the corrected code.
- Packet Tracer shows a client that is still asking as `0.0.0.0` with mask `0.0.0.0`,
  in the address and in the binding (71 sealed readings, E14 to E22). Six older tests
  changed only the address. They now change both, as the native readers do.
- An address can arrive between the read of the address and the read of the binding.
  The product records that reading, takes one complete census and settles the start at
  the next paced reading. This costs one census and 10 s, and it did not occur in the
  sealed runs.
- The sealed lease checks of E12, E18 and E24 to E27 (195 clients) all pass the address
  check of S19.
- A failed relay is contained only when all four conditions hold: every failed row is a
  relay, nothing failed in the preflight, every DHCP mode behind it was blocked and not
  written, and a selected client remains elsewhere. The offline test of the 11-client
  campus blocks one branch and verifies the other two segments. No LIVE run exercises
  this path, because both profiles configure correct relays.
- The review of `9621748` found N1 to N8. Each of its inputs is now a test, with
  variants. On `9621748`, 50 cases of the recovery tests and all 5 new cases of the
  registered handler failed; all pass on the corrected code. A few expectations about
  the form of the record changed after that count.
- The complete reading replaces the code that selected the clients and the policy to
  keep. The largest sealed reading, of 54 clients, takes 61 KB, and only a doubtful
  reading is kept.
- In the stable lease check a value that differs is a contradiction, and a value that
  was not read leaves the check unknown. All 390 sealed samples of the passed runs
  (E12, E18, E24 to E27: 195 clients, two samples each) are joined as `exact`, and no
  sealed run has an action with an unknown outcome.
- Decision: a last client that stays unsettled after six readings starts no other
  client and is not blocked by recovery. The stable lease check of the services decides
  its result, as before, with its hardware address pinned.
- Kept as it is: `docs/reference/final-muejeje/Final-Muejeje.md` names an account, and
  its hash is pinned in five files. S26 leaves pinned documents unchanged.

## Completion under the bounded method

The [post-mortem](../postmortems/sp2-reviews-2026-12-24.md) found that the reviews had
no limit and that each correction answered one example. This section bounds what is
left. Base: `dfd5076`. Risk L. It changes no rule of S1 to S27.

**Outcome.** The registered handler configures and verifies DHCP, DNS and HTTP for the
two measured policies (11 and 54 clients) on build `9.0.1.0858`. When it cannot, it
stops before an effect that depends on the failure, and its record says why.

### Fault model

Only these faults count for this delivery.

| Fault | Source |
| --- | --- |
| A client is slow to get its address, or never gets one | E14 to E23 |
| A client shows link-local or `0.0.0.0` while it asks | Sealed readings of E14 to E22 |
| Two clients hold one address, or a table row belongs to another device | E22 |
| A reply is missing, cut, repeated or unreadable | E20 |
| A bridge call ends without an answer, so its effect is not known | Bridge timeout contract |
| A relay has another helper, or its helper cannot be read | Relay reader episodes before E19 |
| A lease changes or disappears after it was confirmed | Stated: DHCP leases expire and can move |
| A window of Packet Tracer appears or changes while the save prompt is open | E28 |

Out of scope: a person who edits the laboratory during a run, a changed Packet Tracer
build, a modified local record or tool, other channels, and larger or different
policies.

A review finding blocks only when a reproduced input inside this table breaks S1 to S31.

### Specs

| ID | Requirement | Acceptance |
| --- | --- | --- |
| S28 | Recovery keeps its rules for generated faults, slow clients and changed leases. | `tests/test_dhcp_recovery_invariants.py`, 400 cases |
| S29 | The registered handler keeps its rules for generated relay, configuration, start and lease faults: a run with a fault is never `verified`, nothing starts after an unknown or failed action, a failed relay reaches only its own clients and is their cause, every selected pair is in the record, every client that is not verified names a cause, and every reading of the clients before the first effect is in the record. | `tests/test_dhcp_run_invariants.py`, 400 cases |
| S30 | Another window never costs the answer to the save prompt or the reason of a refusal. Within one retirement command, a refusal caused by another window, before any click, is read again, at most three times, with every check. A click, an error or any other refusal is not repeated by that command. Each reading stays in the record. An episode sends at most one close: a later command sends no close, answers no prompt and forces nothing, and records the process and its windows. It may retire the program only when every earlier command proves that it sent no close. An interrupted command proves nothing, and neither does a history that cannot be read. | All 27 sequences of three readings, with three answers each, and `tests/test_second_retirement_command.py`: eight first commands that may have closed, in seven window states, with two later commands each; two first commands that sent nothing; and an unreadable history |
| S31 | Campaign `SERVER-PT-SP2-REGISTERED-ACCEPTANCE-08` repeats both profiles after the review. Campaign -07 stopped, keeps its charge and cannot be opened. | Authority tests for the eight campaigns |

### Tasks

| Task | Specs | State |
| --- | --- | --- |
| Generated rules for recovery and for the handler | S28, S29 | Implemented |
| Save prompt | S30 | Implemented. E29 and E30 answered it at the first reading, so the repetition has only offline evidence |
| One close for each episode | S30 | Implemented after E30, offline evidence only |
| Campaign -08 | S31 | Passed: E29 and E30 |
| One bounded review | S1 to S31 | FAIL on `acc15ad`. R1 and R2 are closed by the rules. R3 was closed wrongly, and a second review found it open |
| Second review, of the corrections | S1 to S31 | FAIL on `3f619f6`: R1 and R2 correct, R3 open. Closed by removing the feature |

### Log

- The operator asked for a post-mortem instead of another correction, allowed a new
  method, and then approved this plan: record the exit of E28, extend the generated
  rules, one bounded review, and both episodes once.
- E28 (episode 1 of campaign -07, 11 clients, `dfd5076`) verified 93 of 93 service
  checks and restored the laboratory. Its retirement refused with `window_set_changed`.
  Packet Tracer was absent when it was read again, and nobody observed its exit. The
  maintained command closed the episode as `stopped`, with `retirement_unverified` and
  `exit_census_unverified`. Sealed manifest
  `ca603f51a9334a1aad796e2540d6b675e3ee27d7089d9907dbf029ab2b1752ca`. Episode 2 was
  not opened.
- The record of E28 cannot name the window that changed, so S30 does not depend on it.
  Every other sealed run that kept a save prompt answered it at the first reading.
- The rules of S29 found the defects N2, N3 and N7 on `9621748` without their examples,
  and broke in all 20 blocks on `9621748` and `d316147`. No case breaks them now.
- A first form of one rule of S29 asked each blocked check for its own cause. The
  contract does not: a DNS or HTTP check that the client's own lease blocks is
  explained by the lease check of the same client. The rule asks each client instead.
- The bounded review of `acc15ad` returned FAIL with three blocking findings, inside the
  fault model:
  - R1 (S21, S22): when the wait before the first effect was interrupted, only the last
    reading was kept. The record now holds every reading of that wait. In the sealed
    runs it takes 6 to 8 readings of the clients.
  - R2 (S24, S29): when that wait failed after a relay had failed, the clients behind
    the relay lost its cause. The withheld clients now belong to the run, so every
    ending uses them.
  - R3 (S30): a second retirement command may answer a prompt after a refusal of the
    first. The code is unchanged: this is the earlier behaviour, it has its own test,
    and it only follows a record that proves that nothing was clicked. The text of S30
    was too broad and now says so. This corrects a requirement and not the code.
- The generator of S29 had two gaps, which hid R1 and R2: it had no faults in that wait,
  and it skipped the relay rule on every refused run. With both closed it breaks in all
  20 blocks on `acc15ad` and in none now. By the method, this replaces another review.
  No reviewer has seen these corrections.
- Kept as limits of the generator of S28, found by the review with other seeds: its
  oracle treats an address that only one of two readers shows as confirmed, it counts a
  value that the reader never delivered, and it searches the record as a whole and not
  each reading.

### E29 and E30: both profiles passed after the review

Both runs used the exact commit `66ad78bf268db560faf111afeabd50a1e98cc2e0`, tree
`471c8c7ac14eda19a43aaeeed8504e029b14c9fd`, build `9.0.1.0858`, the `file` channel and
the registered handler with the default catalogs, one attempt each. The local checks on
that commit passed before them: Linux 10,169 passed and 23 skipped, Windows 2,995 passed
and 17 skipped with 3 tests excluded by name, the delivery gate, MkDocs and the
namespace inventory.

| | E29, 11 clients | E30, 54 clients |
| --- | --- | --- |
| Service checks verified | 93 of 93 | 437 of 437 |
| Client starts settled at the first reading | 11 of 11 | 54 of 54 |
| Whole attempt | 11 min 0 s | 27 min 39 s |
| Configuration | 2 min 31 s | 3 min 28 s |
| Wait until no client asks | 1 min 16 s | 54 s |
| Client starts, then service checks | 4 min 39 s | 19 min 11 s, 11 min 3 s of it for the starts |
| Save prompt, exit and closing | Answered at once, `exited`, `completed` | Answered at once, `exited`, `completed` |
| Sealed manifest | `f6d77d17706c3629dbaade4835e8dd38d779b87c487cd8409752a9b9ed02d374` | `d1736f855badaa4363a140f5020a0c23d6caf468e46da4064ea478d58411324c` |

As in the earlier runs, the configuration stage as a whole is `partial`: some values
cannot be read back, and checks outside the authorized scope are skipped. No doubtful
reading, failed relay or changed window occurred, so those paths have only offline
evidence.

The attempt times include the start and the stop of the launcher. The sealed records
measure the episode alone: 10 min 47 s and 27 min 26 s.

### Second review: a later command no longer closes or answers

The operator approved a review of the corrections `acc15ad..3f619f6`. It returned FAIL
with one blocking finding, confirmed the corrections of R1 and R2, and verified the 175
sealed files and the reported counts.

- **R3 was open.** After the first command had sent a close, the prompt could disappear
  while Packet Tracer stayed open. A second command then took the document for a new one,
  sent another close and answered "No" again, even after an answer that was sent or whose
  result was not known. The earlier command was consulted only when the windows were
  refused.
- **The entry for R3 above is wrong.** It says that a second command only follows a
  record that proves that nothing was clicked. That was tested with the prompt still
  visible, and with no other window state. The behaviour dates from `c76ab02`.
- **Decision.** This is the second finding in this component, so the feature is removed
  and not extended. On this computer no second command ever answered a prompt: only one
  episode ran a second command, and Packet Tracer had already closed. If the program is
  still open after a close, a person closes it.
- The new test fails on `3f619f6` in 49 of its 61 cases. In 20 of them that version sends
  a second close or a second answer; the others lack the reason. It also covers two cases
  that the review did not name: a first command that was interrupted, and a third command
  after a second one that sent nothing.
- A command that is killed keeps the shared lock, so a later one is refused before it
  reads the process.
- Limits: a command whose record cannot be written leaves no proof of its close, and an
  interruption is recorded only for the campaigns that hold the shared lock.
- E29 and E30 are not repeated. One command retired each of them, and a first command
  still reads, closes, answers and waits in the same order. It now also reads the earlier
  commands of its episode, which are none. No reviewer has seen this correction.
