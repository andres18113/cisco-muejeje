"""Expose the same offline module catalog on either MCP surface."""

import json

from ...domain.catalog.modules import ALL_MODULES


def pt_list_modules(
    router_model: str = "",
    category: str = "",
) -> str:
    """
    Lista módulos de expansión disponibles del catálogo PT.

    Sin filtros devuelve TODOS los módulos. Útil para descubrir nombres
    exactos. El catálogo no garantiza que la instalación esté habilitada.

    Parámetros:
    - router_model: si se especifica (ej: "2911", "ISR4321"), filtra a
      módulos compatibles con ese router. Incluye módulos genéricos
      (sin lista compatible_with) y los que listan ese modelo.
    - category: filtra por categoría (ej: "router_hwic", "router_nm",
      "router_nim", "router_wic"). Vacío = todas.

    Devuelve JSON con: name, description, category, ports_added,
    compatible_with.
    """
    rm = (router_model or "").strip()
    cat = (category or "").strip().lower()

    items = []
    for mod in ALL_MODULES.values():
        if cat and mod.category.lower() != cat:
            continue
        if rm and mod.compatible_with and rm not in mod.compatible_with:
            continue
        items.append(
            {
                "name": mod.name,
                "description": mod.description,
                "category": mod.category,
                "module_type": mod.module_type,
                "ports_added": list(mod.ports_added),
                "compatible_with": list(mod.compatible_with)
                if mod.compatible_with
                else "any",
            }
        )

    items.sort(key=lambda x: (x["category"], x["name"]))
    return json.dumps(
        {
            "count": len(items),
            "filter": {"router_model": rm or None, "category": cat or None},
            "modules": items,
        },
        indent=2,
        ensure_ascii=False,
    )
