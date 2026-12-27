"""Keep legacy package exports available without loading them in the agent."""

from importlib import import_module

_EXPORTS = {
    "register_tools": ".tool_registry",
    "register_resources": ".resource_registry",
}
__all__ = tuple(_EXPORTS)


def __getattr__(name: str) -> object:
    """Resolve only the requested public export, retaining its original identity."""
    if name not in _EXPORTS:
        raise AttributeError(name)
    return getattr(import_module(_EXPORTS[name], __name__), name)
