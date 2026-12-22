# Testing

The suite runs offline. It needs no Packet Tracer and no network, and it covers
the domain, application and infrastructure layers, the MCP surface, and the
integrity of the CP-SCALE state and evidence documents.

## Running the suite

Run pytest from the repository root with the checkout-local interpreter. That
interpreter is what makes the production namespace resolve inside the checkout:

```bash
.venv/Scripts/python.exe -m pytest -q -n auto --dist worksteal   # Windows
.venv/bin/python -m pytest -q -n auto --dist worksteal           # Linux / macOS
```

`AGENTS.md` records why the interpreter matters and which import namespace the
production and test sides use.

## Continuous integration

`.github/workflows/tests.yml` spends hosted minutes only where they add
evidence:

| Event | Jobs |
| --- | --- |
| Push to a feature branch, or a draft pull request | `checks` for a pull request; nothing for a push |
| Pull request ready for review | `checks`, Windows on Python 3.13, Linux on Python 3.11 |
| Push to `main` | `checks` |
| Manual run with `full_matrix` | `checks` and Windows and Linux on both versions |

A newer commit cancels the older run. No LIVE attempt waits for this workflow.
The checkout is full depth on purpose: the CP-LIVE M0 oracle verifies the provenance of its
expected values against the commit object it characterised, and a shallow
checkout does not contain that commit.

`checks` invokes the incremental Ruff lint/format entry point and builds the
MkDocs site.
The gate has no universal remote name. Select and verify the authoritative-main
reference for the environment before invoking it:

| Context | Verified `main` reference |
| --- | --- |
| Current maintainer checkout | `cisco/main` |
| Standard clone from `CONTRIBUTING.md` | `origin/main` |
| GitHub Actions checkout | `origin/main`, created by `actions/checkout` |

Never infer the base from the current feature branch upstream. In this
maintainer checkout, run the local equivalents with its checkout interpreter:

```powershell
git rev-parse --verify "cisco/main^{commit}"
.\.venv\Scripts\python.exe scripts\quality_gate.py --base cisco/main
.\.venv\Scripts\python.exe -m mkdocs build --site-dir _site
git diff --check
```

That worktree command is provisional. Exact delivery validation runs only after
commit from a clean tree:

```powershell
.\.venv\Scripts\python.exe scripts\quality_gate.py `
  --base cisco/main --delivery-commit HEAD
```

The verification workflow uses `origin/main` because GitHub Actions creates its
own `origin`; this does not redefine the maintainer checkout's authoritative
remote.

The full quality gate covers complete new and changed Python files and prints
the resolved comparison identity. `--files` is focused feedback only.
Repository-wide legacy debt remains outside this incremental boundary; see the
[engineering standard](engineering/standards.md) for the normative policy.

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
