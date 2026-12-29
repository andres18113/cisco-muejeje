"""Check every package dependency, including imports inside functions and type guards."""

from __future__ import annotations

import ast
from functools import cache
from graphlib import TopologicalSorter
from pathlib import Path

_PACKAGE = "packet_tracer_mcp"
_ROOT = Path(__file__).resolve().parents[1] / "src" / _PACKAGE
_ORDER = (
    "shared",
    "domain",
    "measurements",
    "application",
    "infrastructure",
    "adapters",
)


def _module_names() -> dict[str, Path]:
    names = {}
    for path in sorted(_ROOT.rglob("*.py")):
        parts = path.relative_to(_ROOT).with_suffix("").parts
        names[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = path
    return names


def _targets(node: ast.AST, module: str, is_package: bool) -> list[str]:
    """Return every dotted name one import statement may load."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if not isinstance(node, ast.ImportFrom):
        return []
    base = node.module or ""
    if node.level:
        package = [_PACKAGE, *filter(None, module.split("."))]
        drop = node.level - 1 if is_package else node.level
        package = package[: len(package) - drop]
        base = ".".join([*package, *([base] if base else [])])
    return [f"{base}.{alias.name}" for alias in node.names]


@cache
def _edges() -> frozenset[tuple[str, str, bool]]:
    """Return (importer, imported, runs at import time) inside the package."""
    names = _module_names()
    found = set()
    for module, path in names.items():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        deferred = {
            id(inner)
            for outer in ast.walk(tree)
            if isinstance(outer, (ast.FunctionDef, ast.AsyncFunctionDef))
            or (isinstance(outer, ast.If) and "TYPE_CHECKING" in ast.dump(outer.test))
            for inner in ast.walk(outer)
        }
        for node in ast.walk(tree):
            # A runtime lookup would bypass the static graph, even inside a function.
            if _layer(module) in _ORDER:
                if isinstance(node, ast.ImportFrom) and node.module == "importlib":
                    assert all(a.name != "import_module" for a in node.names), module
                elif isinstance(node, ast.Attribute):
                    assert node.attr != "import_module", module
                elif isinstance(node, ast.Name):
                    assert node.id != "__import__", module
            for target in _targets(node, module, path.name == "__init__.py"):
                if not target.startswith(_PACKAGE + "."):
                    continue
                name = target.removeprefix(_PACKAGE + ".")
                while name and name not in names:
                    name = name.rpartition(".")[0]
                if name and name != module:
                    found.add((module, name, id(node) not in deferred))
    return frozenset(found)


def _layer(module: str) -> str:
    return module.split(".")[0]


def _port(module: str) -> bool:
    return module == "application.ports" or module.startswith("application.ports.")


def _forbidden(importer: str, imported: str) -> bool:
    source, target = _layer(importer), _layer(imported)
    if source not in _ORDER:
        return False  # Root entry points wire the outermost components.
    if target not in _ORDER or _ORDER.index(source) < _ORDER.index(target):
        return True
    if target == "application" and (source == "infrastructure" or _port(importer)):
        return not _port(imported)
    return False


def test_the_scan_sees_the_package():
    """An empty scan would satisfy every other test here."""
    assert ("domain.rules.cable_rules", "domain.catalog.cables", True) in _edges()
    assert {_layer(importer) for importer, _name, _eager in _edges()} >= set(_ORDER)
    folders = {
        path.parts[0]
        for source in _ROOT.rglob("*.py")
        if len((path := source.relative_to(_ROOT)).parts) > 1
    }
    assert folders == set(_ORDER)


def test_inner_layers_never_import_outward():
    """Allow infrastructure to consume explicit ports without importing workflows."""
    violations = {
        (importer, imported)
        for importer, imported, _eager in _edges()
        if _forbidden(importer, imported)
    }
    assert not violations


def test_ports_cannot_reexport_workflows_or_hide_a_backend():
    """Reject outward imports, protocol lookalikes and indirect use-case dependencies."""
    adapter = "infrastructure.persistence.archive"
    port = "application.ports.archive"
    workflow = "application.use_cases.publish"
    assert not _forbidden(adapter, port)
    assert not _forbidden(workflow, port)
    assert not _forbidden(port, "domain.models.receipt")
    assert _forbidden(workflow, adapter)
    assert _forbidden(adapter, workflow)
    assert _forbidden(adapter, "application.ports_extra")
    assert _forbidden(port, workflow)
    assert _forbidden(port, adapter)
    assert _forbidden(port, "server")


def test_modules_load_without_an_import_cycle():
    """`prepare` raises on a cycle and names its members."""
    graph: dict[str, set[str]] = {}
    for importer, imported, eager in _edges():
        if eager:
            graph.setdefault(importer, set()).add(imported)
    TopologicalSorter(graph).prepare()


def test_source_dependencies_including_deferred_and_type_only_imports_are_acyclic():
    """Moving an import into a function or type guard must not hide a cycle."""
    graph: dict[str, set[str]] = {}
    for importer, imported, _ in _edges():
        graph.setdefault(importer, set()).add(imported)
    TopologicalSorter(graph).prepare()
