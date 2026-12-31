"""Keep legacy exports lazy and their dependencies statically visible."""

__all__ = ("register_resources", "register_tools")


def __getattr__(name: str) -> object:
    """Load the requested export without starting an unrelated backend."""
    if name == "register_tools":
        from . import tool_registry

        return getattr(tool_registry, name)
    if name == "register_resources":
        from . import resource_registry

        return getattr(resource_registry, name)
    raise AttributeError(name)
