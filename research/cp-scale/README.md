# CP-SCALE native exports and research archive

Start with [the deployment brief](../../docs/engineering/change-briefs/agent-deployment.md)
and [the full export](exports/CP-SCALE.pts). The branch extends the SP-5
first-party agent and the panel work in PRs #5 and #6. The last implementation
commit here is `461ed378`. It includes response-based scheduling for the
six-client and MLS3 profiles. The voice sample and paired traffic experiments
ran on independent branches. Their exact source deltas are archived below.

## What the exports demonstrate

These are original Packet Tracer 9.0.1.0858 On Demand script modules. A
`.pts` contains executable lab code. Each file is bound to a **completed
single-use trial**. Keep these exports for inspection and comparison.
A new deployment requires a fresh trial, a newly assembled and exported
module and separate authorization. The private controller, permissions,
working directories and saved projects are excluded. Do not replay a trial.

| Native export | Source | Scope of the historical observation |
| --- | --- | --- |
| [CP-SCALE.pts](exports/CP-SCALE.pts) | `6e9beb83` | 314 devices, 219 links, 107 distinct DHCP addresses. 0 of 69 phones registered during generation and 69 of 69 after reopening a copy. |
| [Six.pts](exports/Six.pts) | `2b0955f9` | Six clients on one AP with distinct addresses and six matching leases. An earlier overlapping run produced a duplicate address. |
| [MLS3.pts](exports/MLS3.pts) | `42d0f4c7` | Four clients behind two switches on VLAN 30, four matching leases. The switch learned each client on the AP port and Router0 on the trunk at all three observations. |
| [Voice.pts](exports/Voice.pts) | `78293e7e` | Seven registered phones in a separate lab. A separate UI check observed local signaling between 5001 and 5002. The module alone does not verify a call, audio or intersite service. |
| [Traffic.pts](exports/Traffic.pts) | `f9a4dbea` | Two predetermined rounds across six directions, 22/24 then 24/24 replies. The ARP reads could not establish the cause of the losses. |

The IoT pilots advance after two stable observations at least 500 simulated
milliseconds apart. The next request depends on association, a distinct
pool address and stable prior clients. The final router table provides a
separate check. These results leave AP selection, the full 95-client,
17-AP network and end-to-end acceptance open. No pilot awards `VERIFIED`.

[Provenance](exports/provenance.json) binds each export to its trial,
source revision, assembly, manifest and plan. The full run predates the
pilot control files. Its export and project hashes are in the brief.
The archived control IDs identify historical runs and confer no authority.

## Working with the archive

Run `sha256sum -c SHA256SUMS` from this directory. The
[searchable inventory](session-tmp/inventory.csv) lists each ZIP member,
size, archived SHA-256, original SHA-256 and any path or encoding edits.
Paths beginning with `tmp/` came from WSL, `Temp/` from Windows.
`CP-SCALE-LIVE/` and `delivery/` contain selected session outputs.
`variants/` holds deltas generated from local Git history for this handoff.

| Archive in [session-tmp](session-tmp/) | Contents |
| --- | --- |
| agent-patches.zip | Historical alternatives and intermediate patches, including radio, DHCP, voice and traffic. Some edit the same lines. |
| agent-audits.zip | Offline readers, synthetic fixtures and negative tests. |
| observations.zip | Selected JSON receipts and controls from 16 clean pilots, including the duplicate-address case. Includes simulated lab addressing. |
| session.zip | Lab notebook, earlier comparison script, quality logs, assembly hashes and the IoT source delta. The comparison script expects the complete private evidence bundle. |
| research-notes.zip | Historical investigations and assumptions. Later measurements supersede early hypotheses. |
| investigations.zip | Plan comparisons, timing probes and local experiments. |
| sp5-and-panel.zip | SP-5 release comparisons, panel checks, replay and reporting prototypes. |
| branch-deltas.zip | Seven independent source deltas with exact base and resulting tree IDs in [variants.csv](session-tmp/variants.csv). |

Treat scratch code as historical material. Inspect it before use and
extract only the needed files into a new disposable directory. Some tools
assume old paths, remove their own scratch directories or require private
inputs. The maintained package does not import any archive. Credentials,
live grants, personal home paths, raw UI captures, installers, dependency
trees, unrelated temporary files and unqualified lab journals were excluded.

### Recheck the IoT observations offline

From this directory, with Python 3 and a POSIX shell, use a new temporary
directory. The scripts read local JSON only.

```sh
scratch=$(mktemp -d)
python3 -m zipfile -e session-tmp/agent-audits.zip "$scratch"
python3 -m zipfile -e session-tmp/observations.zip "$scratch"
python3 -IB "$scratch/tmp/six-double.LItfsafg/audit_response.py" \
  "$scratch/CP-SCALE-LIVE/iot/14-respuesta" \
  --control-sha256 cb5f3116030d060621a95375c96391876410fbaf6d0c63b7c7820827f54c511b \
  --commit 2b0955f91e5ec1da0967a4803d9abbd2f7331ee3
python3 -IB "$scratch/tmp/mls-confirm.XW1ObfS9/audit_zone.py" \
  "$scratch/CP-SCALE-LIVE/iot/15-mls3" \
  --control-sha256 4c296a62419cad46bdcec39c604270ca09eded9bc1d04d8b3152762b2e16dd6f \
  --commit 42d0f4c7acf9b94a10188aa46e51b19ea3d449a1 \
  --plan-sha256 b08138e1c4ac4d69e20e355081ac0bd1312f8a1832639bc07dbbe87c2ec6b146
```

Look for `allSixCorroborated` and `allFourCorroborated`. Each reader
retains `verified: false`. The recorded comparisons rely on the native
parser for MAC identity and IP stability across samples.

### Recover a sibling source tree

Choose **one** row of `variants.csv`. Extract that patch from
`branch-deltas.zip` and use a disposable checkout of its `base_commit`.
Run `git apply --check --index <patch>`, then `git apply --index <patch>`
and compare `git write-tree` with `source_tree`. Each base is an ancestor
of this branch. The seven source commits may exist only in the original
local repository. Tree equality was checked for all seven before publication.
