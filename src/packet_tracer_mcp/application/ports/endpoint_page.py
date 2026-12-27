"""Bounded, unique target pairs shared by the endpoint observation port."""

import re

PAGE_SIZE = 128


def _label(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and len(value) <= 128
        and not re.search(r"[\x00-\x1f\x7f\ud800-\udfff]", value)
        and len(value.encode("utf-16-le")) <= 256
    )


def valid_targets(targets: object, limit: int) -> bool:
    """Require unique, explicit device-port pairs across the entire request."""
    if type(targets) is not list or not 1 <= len(targets) <= limit:
        return False
    seen = set()
    for row in targets:
        if type(row) is not dict or row.keys() != {"name", "port"}:
            return False
        key = row["name"], row["port"]
        if not all(_label(v) for v in key) or key in seen:
            return False
        seen.add(key)
    return True
