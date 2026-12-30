# Testing

The suite runs offline. It needs no Packet Tracer and no network, and it covers
the domain, application and infrastructure layers, the MCP surface, and the
integrity of the CP-SCALE state and evidence documents.

## Choose the check

During development, run the affected files or test cases with the local
interpreter. For an offline bridge test use a temporary profile, an
ephemeral port and a synthetic `PT_MCP_BRIDGE_TOKEN`. For SP-3, the
[LIVE plan](engineering/server-pt-sp3-mission.md) links each claim to its
evidence and gives a small reproducible offline check.

## Offline panel checks

Run `python -m pytest -q tests/test_agent_panel_visible.py` in the checkout
environment. CI replays synthetic Overview samples and checks the HTML digest
against both the inline script and the packaged `Interface0.htm`. This path
needs no browser, Windows profile, desktop capture or running simulator.

For an optional fresh comparison, use Playwright 1.66.1 and its matching
Chromium in the local test environment. With those tools already installed,
the following commands run offline from the repository root.

```bash
python -m tests.agent_panel_fixtures
python tests/agent_panel_accessibility.py
```

The generator compares both kits in light and dark mode before accepting
one shared fixture. It reads visible DOM text and ordered accessibility
names from synthetic pages. It never connects to a desktop or a live bridge.
After an intentional UI change, regenerate with
`python -m tests.agent_panel_fixtures --write`, review the diff in
`tests/fixtures/agent_panel_visible.json` and repeat the checks.

`tests.agent_panel_visible.compare_visible` accepts text or ordered names.
Supply a trusted build ID, a capture time, the expected checkpoint time,
the current time and an age limit in monotonic milliseconds. Set
`after_two=True` only after independent completion of `hello` and
`topology.observe` for an empty workspace. The expected transition is
`READY_IDLE` to `READY_TWO`. A compact view hiding the build prefix leaves
the observation inconclusive. Chromium names do not establish whether a
native WebView will expose Windows UI Automation data. The visible prefix
alone cannot identify the installed package.

## CP-SCALE readback checks

Run these with Node available to exercise the isolated agent, real
mailbox format and synthetic Packet Tracer getters.

```bash
python -m pytest -q tests/test_agent_preview.py tests/test_agent_observed_types.py tests/test_agent_radio.py tests/test_agent_reconcile_evidence.py tests/test_agent_enterprise.py tests/test_agent_layer3.py tests/test_agent_parity.py
python -m tests.agent_deviceplan
```

The observation tests include equal-count rewiring, missing metadata,
one-ended antennas, duplicate port use, router address contradictions
and unassigned DHCP clients. The device probe stops before native entry.
See [the scope of a match](engineering/v5-compatibility.md#what-a-cp-scale-comparison-covers)
for the distinction between a preview, a field comparison and deployment.

## Running the delivery suite

Use the editable installation in this checkout. Run from the project root.

```bash
.venv/Scripts/python.exe -m pytest -q -n auto --dist worksteal   # Windows
.venv/bin/python -m pytest -q -n auto --dist worksteal           # Linux / macOS
```

`AGENTS.md` records why the interpreter matters and which import namespace the
production and test sides use.

## Continuous integration

`.github/workflows/tests.yml` selects these jobs.

| Event | Jobs |
| --- | --- |
| Push to a feature branch | None |
| Draft pull request | `checks` |
| Ready pull request or default manual run | `checks`, Windows on Python 3.13, Linux on Python 3.11 |
| Push to `main` | `checks` and Linux on Python 3.11 |
| Manual run with `full_matrix` | `checks` and both versions on Windows and Linux |

Each push to `main` gets its own comparison. A newer pull request run for
the same PR or a manual run for the same ref supersedes its predecessor.
Hosted CI never gates a LIVE attempt. The CP-LIVE M0 oracle needs full
history to check the source commit for its expected values.

`checks` invokes the incremental Ruff lint/format entry point and builds the
MkDocs site.
The gate has no universal remote name. Select and verify the authoritative-main
reference for the environment before invoking it.

| Context | Verified `main` reference |
| --- | --- |
| Current maintainer checkout | `cisco/main` |
| Standard clone from `CONTRIBUTING.md` | `origin/main` |
| GitHub Actions checkout | `origin/main`, created by `actions/checkout` |

Never infer the base from the current feature branch upstream. In this
maintainer checkout, run the local equivalents with its checkout interpreter.

```powershell
git rev-parse --verify "cisco/main^{commit}"
.\.venv\Scripts\python.exe scripts\quality_gate.py --base cisco/main
.\.venv\Scripts\python.exe -m mkdocs build --site-dir _site
git diff --check
```

That worktree command is provisional. Exact delivery validation runs only after
commit from a clean tree.

```powershell
.\.venv\Scripts\python.exe scripts\quality_gate.py `
  --base cisco/main --delivery-commit HEAD
```

The verification workflow uses `origin/main` because GitHub Actions creates its
own `origin`. The maintainer checkout retains its own authoritative remote.

The full quality gate covers complete new and changed Python files and prints
the resolved comparison identity. `--files` is focused feedback only.
Repository-wide legacy debt remains outside this incremental boundary. See the
[engineering standard](engineering/standards.md) for the normative policy.

## Type checks

Run `uv run --no-sync python -m mypy` after the locked sync with the
quality extra. The configured paths include all MCP adapter modules, all
application ports, the deterministic measurement readers and the installed
wheel checks, plus the selected application, domain and backend modules
listed in `pyproject.toml`. A clean result applies to that scope. See the
[type boundary](engineering/change-briefs/sp3-type-boundary.md) for how to
verify that added sources are actually checked.

## Installed wheel

Both `checks` and each test runner build a wheel with uv 0.13.15.
To reproduce the check use a clean checkout, Python 3.11 or 3.13 and a
fresh output directory.

```sh
uv build --wheel --out-dir dist
python -I scripts/check_wheel.py dist
```

The checker compares one artifact with the source tree and package
metadata. It installs the locked runtime in a disposable environment,
then installs that wheel without resolving additional dependencies.
It checks the installed package origin, version, dependency consistency,
console launchers and replies from both MCP servers over stdio. A
synthetic token and fresh profiles keep the check independent of an
operator session. The test needs no running simulator. CI builds each
wheel locally and never publishes it. Follow the [distribution
guide](reference/server-pt/distribution.md) to compare the same bytes on
multiple systems and distinguish installation checks from LIVE evidence.

## What is covered

- Topology planning, IPv4 and VLSM addressing, and DHCP pool generation.
- Plan validation with typed error codes, and the auto-fixer.
- Generators: Script Engine JavaScript and IOS CLI, including adversarial
  injection regressions.
- The Enterprise pipeline: designer, IPAM and capacity, hardware planning,
  compiler and layout, configuration, services, voice, security and control
  plane.
- Typed runtime contracts, transport containment, and evidence composition.
- Bridge security, driven against a real `PTCommandBridge` on an ephemeral port
  rather than a mocked HTTP layer: token checks, `Host` validation and body
  limits.
- The hashes and closure state of the CP-SCALE documents under
  `reference/cp-scale/`.

## What the suite cannot establish

- Anything that depends on Packet Tracer itself. Behaviour inside Packet Tracer
  is established only by governed runs, recorded under `reference/cp-scale/` and
  in the qualification records under `architecture/`.
- Webview behaviour: CORS, the `this-sm:` origin, and what the Script Engine can
  reach from inside Packet Tracer.

The unit tests do not start the MCP server. To check that the server boots with
the installed dependencies, run `python -m packet_tracer_mcp --stdio`. It should
start without errors.
