# Contributing

Read [AGENTS.md](AGENTS.md) and the [engineering standard](docs/engineering/standards.md)
in your checkout. Describe the result and the check that will demonstrate it.
Use the risk table to decide where to record the design.

## Set up a dedicated checkout

```bash
git clone https://github.com/andres18113/cisco-muejeje.git
cd cisco-muejeje
uv sync --locked --all-extras
```

The sync manages this checkout's `.venv`. See the [installation instructions](README.md#installation-and-running)
for alternatives. Run commands from the repository root.

## Verify the change

Start with the affected checks in [Testing](docs/testing.md). For a
documentation change, for example, stage new pages before checking privacy.

```bash
.venv/bin/python -m pytest -q tests/test_docs_style.py tests/test_documentation_privacy.py
.venv/bin/python -m mkdocs build --site-dir _site
git diff --check HEAD
```

On Windows use `.venv/Scripts/python.exe`. Before delivery, run the applicable
suite and build checks. Verify the base and run the gate on the clean commit.
The clone above creates `origin`.

```bash
git rev-parse --verify 'origin/main^{commit}' &&
.venv/bin/python scripts/quality_gate.py --base origin/main --delivery-commit HEAD
```

Explain why the change is needed in an English commit with a conventional
prefix such as `fix:` or `docs:`. Report vulnerabilities through the
[private disclosure process](SECURITY.md).
