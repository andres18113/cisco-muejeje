"""Shared CP-SCALE evidence representation and single-dispatch archive contract."""

from __future__ import annotations

import json
from dataclasses import fields, is_dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel


class CPScaleEvidenceArchive(BaseModel):
    """Receipt for one complete canonical artifact."""

    run_identity: str
    phase: str
    path: Path
    sha256: str


class CPScaleArchiveStore(Protocol):
    """Exclusive storage for one canonical evidence file."""

    def write_once(self, target: Path, payload: bytes) -> int:
        """Create the target exclusively and return the synchronized byte count.

        Raise on failure. Never retry, replace or remove a reserved path, even
        if the contents are incomplete or the outcome of a write is unknown.
        """
        ...


def cp_scale_evidence_json(value: object) -> str:
    """Preserve CP-SCALE's historical JSON representation without a line terminator."""
    return json.dumps(_jsonable(value), indent=2, sort_keys=True, ensure_ascii=False)


def _jsonable(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    if is_dataclass(value):
        return {
            item.name: _jsonable(getattr(value, item.name)) for item in fields(value)
        }
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value
