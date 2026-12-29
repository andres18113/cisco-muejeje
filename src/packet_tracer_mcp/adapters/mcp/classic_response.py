"""Format the common classic configuration response for MCP clients."""

import json


def submission_message(router: str | None = None) -> str:
    """Preserve the existing IOS submission wording with an optional NAT target."""
    target = "" if router is None else f" en '{router}'"
    return f"[OK] Aplicado{target} vía bridge (configureIosDevice)."


def configuration_response(
    result: dict, label: str, bridge_ok: bool, dry_run: bool
) -> str:
    """Keep hardening, switch security and interface tuning reports consistent."""
    summary = []
    summary.append(
        f"[OK] {label} válida."
        if result["valid"]
        else f"[ERROR] {label}: {len(result['errors'])} error(es)."
    )
    if dry_run:
        summary.append("Modo dry_run — NO se envió al bridge.")
    elif result["sent"]:
        summary.append(submission_message())
    elif result["valid"] and not bridge_ok:
        summary.append(
            "[ADVERTENCIA] Bridge no conectado — payload generado pero NO enviado."
        )
    return json.dumps(
        {
            "summary": "\n".join(summary),
            "valid": result["valid"],
            "errors": result["errors"],
            "warnings": result["warnings"],
            "cli_lines": result["cli_lines"],
            "js_payload": result["js_payload"],
            "sent": result["sent"],
            "dry_run": result["dry_run"],
        },
        indent=2,
        ensure_ascii=False,
    )
