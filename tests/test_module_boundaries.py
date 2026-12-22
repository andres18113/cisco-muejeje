"""Imports between the package layers point inward.

The two lists name the imports that crossed a boundary when this control was
added. A new crossing fails, and so does an entry that no longer exists, so the
lists can only shrink.
"""

from __future__ import annotations

import ast
from functools import cache
from graphlib import TopologicalSorter
from pathlib import Path

_PACKAGE = "packet_tracer_mcp"
_ROOT = Path(__file__).resolve().parents[1] / "src" / _PACKAGE
_ORDER = ("shared", "domain", "application", "infrastructure", "adapters")

#: Use cases that name a concrete backend instead of a port.
_APPLICATION_TO_INFRASTRUCTURE = {
    "application.use_cases.apply_acl": {
        "infrastructure.generator.acl_cli_generator",
    },
    "application.use_cases.apply_control_plane": {
        "infrastructure.catalog.control_plane_capabilities",
    },
    "application.use_cases.apply_enterprise_services": {
        "infrastructure.catalog.service_capabilities",
    },
    "application.use_cases.apply_hardening": {
        "infrastructure.generator.hardening_cli_generator",
    },
    "application.use_cases.apply_interface_tuning": {
        "infrastructure.generator.interface_tuning_cli_generator",
    },
    "application.use_cases.apply_nat": {
        "infrastructure.generator.nat_cli_generator",
    },
    "application.use_cases.apply_switch_security": {
        "infrastructure.generator.switch_security_cli_generator",
    },
    "application.use_cases.apply_vlan": {
        "infrastructure.generator.vlan_cli_generator",
    },
    "application.use_cases.cleanup_server_pt_commissioning": {
        "infrastructure.persistence.server_pt_commissioning_store",
    },
    "application.use_cases.compile_configuration": {
        "infrastructure.catalog.link_mode_capabilities",
    },
    "application.use_cases.compose_cp_scale_canonical": {
        "infrastructure.catalog.control_plane_capabilities",
        "infrastructure.catalog.enterprise_capabilities",
        "infrastructure.catalog.enterprise_topology",
        "infrastructure.catalog.voice_capabilities",
        "infrastructure.persistence.capability_snapshot_store",
    },
    "application.use_cases.compose_enterprise_reference": {
        "infrastructure.catalog.enterprise_capabilities",
        "infrastructure.catalog.enterprise_topology",
        "infrastructure.persistence.capability_snapshot_store",
    },
    "application.use_cases.deploy_enterprise_topology": {
        "infrastructure.catalog.measured_port_inventories",
    },
    "application.use_cases.execute_enterprise_reference": {
        "infrastructure.catalog.enterprise_capabilities",
        "infrastructure.execution.import_isolation_preflight",
        "infrastructure.persistence.capability_snapshot_store",
    },
    "application.use_cases.export_artifacts": {
        "infrastructure.execution.manual_executor",
    },
    "application.use_cases.full_build": {
        "infrastructure.generator.cli_config_generator",
        "infrastructure.generator.ptbuilder_generator",
    },
    "application.use_cases.generate_configs": {
        "infrastructure.generator.cli_config_generator",
    },
    "application.use_cases.generate_script": {
        "infrastructure.generator.ptbuilder_generator",
    },
    "application.use_cases.plan_enterprise_hardware": {
        "infrastructure.catalog.enterprise_capabilities",
        "infrastructure.persistence.capability_snapshot_store",
    },
    "application.use_cases.prequalify_server_pt": {
        "infrastructure.catalog.enterprise_capabilities",
    },
    "application.use_cases.qualify_access_port_readback": {
        "infrastructure.execution.access_port_probe",
        "infrastructure.execution.ios_terminal",
    },
    "application.use_cases.qualify_cp_scale_live": {
        "infrastructure.execution.import_isolation_preflight",
        "infrastructure.execution.simulation_time_convergence",
        "infrastructure.persistence.capability_snapshot_store",
    },
    "application.use_cases.qualify_cp_scale_offline": {
        "infrastructure.catalog.enterprise_topology",
        "infrastructure.catalog.link_mode_capabilities",
    },
    "application.use_cases.qualify_dhcp_pool_command": {
        "infrastructure.execution.ios_terminal",
    },
    "application.use_cases.qualify_port_inventories": {
        "infrastructure.catalog.measured_port_inventories",
    },
    "application.use_cases.qualify_security_replay": {
        "infrastructure.execution.ios_terminal",
        "infrastructure.execution.security_ios",
    },
    "application.use_cases.qualify_voice_replay": {
        "infrastructure.execution.access_port_probe",
        "infrastructure.execution.ios_terminal",
    },
    "application.use_cases.reconcile_canonical_stage": {
        "infrastructure.catalog.modules",
    },
    "application.use_cases.seal_server_pt_acceptance": {
        "infrastructure.persistence.deployment_manifest_store",
        "infrastructure.persistence.server_pt_commissioning_store",
    },
    "application.use_cases.setup_server_pt_commissioning": {
        "infrastructure.catalog.enterprise_capabilities",
        "infrastructure.catalog.measured_port_inventories",
        "infrastructure.persistence.deployment_manifest_store",
        "infrastructure.persistence.server_pt_commissioning_store",
    },
    "application.use_cases.sp2_public_acceptance": {
        "infrastructure.execution.dhcp_lease_reader",
    },
    "application.use_cases.sp2_public_dhcp_evidence": {
        "infrastructure.execution.dhcp_lease_reader",
    },
}

#: Backends that depend on application code other than its ports.
_INFRASTRUCTURE_TO_USE_CASES = {
    "infrastructure.catalog.cp_scale_qualification_policy": {
        "application.cp_scale_live.contracts",
    },
    "infrastructure.catalog.server_pt_commissioning_evidence": {
        "application.use_cases.prequalify_server_pt",
    },
    "infrastructure.diagnostics.cp_scale_live": {
        "application.cp_scale_live.contracts",
    },
    "infrastructure.execution.call_observability_provider": {
        "application.cp_scale_live.contracts",
        "application.cp_scale_live.errors",
    },
    "infrastructure.execution.cp_scale_live_backend": {
        "application.cp_scale_live.checkpoint",
        "application.cp_scale_live.errors",
        "application.use_cases.capability_discovery",
        "application.use_cases.compose_cp_scale_canonical",
        "application.use_cases.qualify_cp_scale_live",
    },
    "infrastructure.execution.cp_scale_live_preflight": {
        "application.cp_scale_live.admission",
        "application.cp_scale_live.contracts",
    },
    "infrastructure.execution.cp_scale_live_session": {
        "application.cp_scale_live.run_contracts",
        "application.cp_scale_live.session",
        "application.use_cases.deploy_enterprise_topology",
    },
    "infrastructure.execution.live_environment_preflight": {
        "application.cp_scale_live.process_identity",
    },
    "infrastructure.execution.probe_runtime": {
        "application.use_cases.capability_discovery",
    },
    "infrastructure.execution.serial_orientation_runtime": {
        "application.use_cases.observe_serial_orientation",
    },
    "infrastructure.observation.cp_scale_live": {
        "application.cp_scale_live.contracts",
        "application.cp_scale_live.forwarding_stage",
        "application.use_cases.compose_cp_scale_canonical",
        "application.use_cases.observe_serial_orientation",
    },
    "infrastructure.observation.cp_scale_live_run": {
        "application.cp_scale_live.contracts",
        "application.cp_scale_live.run_contracts",
        "application.cp_scale_live.voice_stage",
        "application.use_cases.compose_cp_scale_canonical",
    },
    "infrastructure.persistence.cp_scale_live": {
        "application.cp_scale_live.run_contracts",
        "application.use_cases.qualify_cp_scale_live",
    },
    "infrastructure.persistence.cp_scale_run_evidence": {
        "application.cp_scale_live",
        "application.cp_scale_live.run_contracts",
    },
    "infrastructure.persistence.cp_scale_stage_evidence": {
        "application.cp_scale_live.contracts",
        "application.use_cases.compose_cp_scale_canonical",
    },
    "infrastructure.persistence.server_pt_commissioning_store": {
        "application.use_cases.prepare_server_pt_commissioning",
        "application.use_cases.prequalify_server_pt",
        "application.use_cases.server_pt_phase_grant",
    },
    "infrastructure.persistence.sp2_capacity_history": {
        "application.use_cases.server_pt_campaign",
    },
    "infrastructure.persistence.sp2_capacity_parent": {
        "application.use_cases.server_pt_campaign",
        "application.use_cases.server_pt_campaign_ledger",
        "application.use_cases.server_pt_process_evidence",
        "application.use_cases.sp2_capacity_successor",
    },
    "infrastructure.persistence.sp2_capacity_stopped_parent": {
        "application.use_cases.sp2_capacity_successor",
    },
}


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


def _crossings(source: str, target: str, *, ports: bool = True) -> dict:
    found: dict[str, set[str]] = {}
    for importer, imported, _eager in _edges():
        if _layer(importer) != source or _layer(imported) != target:
            continue
        if ports or not imported.startswith("application.ports"):
            found.setdefault(importer, set()).add(imported)
    return found


def test_the_scan_sees_the_package():
    """An empty scan would satisfy every other test here."""
    assert ("domain.rules.cable_rules", "domain.catalog.cables", True) in _edges()
    assert {_layer(importer) for importer, _name, _eager in _edges()} >= set(_ORDER)


def test_inner_layers_never_import_outward():
    """The domain and shared code know no backend, use case or MCP boundary."""
    outward = {
        (importer, imported)
        for importer, imported, _eager in _edges()
        if _layer(importer) in _ORDER
        and _layer(imported) in _ORDER
        and _ORDER.index(_layer(imported)) > _ORDER.index(_layer(importer))
    }
    known = {
        (importer, imported)
        for importer, targets in _APPLICATION_TO_INFRASTRUCTURE.items()
        for imported in targets
    }
    assert outward - known == set()


def test_the_known_exceptions_only_shrink():
    """A new crossing needs a port; a removed one leaves its list."""
    assert _crossings("application", "infrastructure") == _APPLICATION_TO_INFRASTRUCTURE
    assert (
        _crossings("infrastructure", "application", ports=False)
        == _INFRASTRUCTURE_TO_USE_CASES
    )


def test_modules_load_without_an_import_cycle():
    """`prepare` raises on a cycle and names its members."""
    graph: dict[str, set[str]] = {}
    for importer, imported, eager in _edges():
        if eager:
            graph.setdefault(importer, set()).add(imported)
    TopologicalSorter(graph).prepare()
