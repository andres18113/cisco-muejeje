"""Topology templates, owned by the domain and re-exported here for backends."""

from ...domain.catalog.templates import (
    TEMPLATES,
    TemplateSpec,
    get_template,
    list_templates,
)

__all__ = [
    "TEMPLATES",
    "TemplateSpec",
    "get_template",
    "list_templates",
]
