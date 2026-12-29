"""Realtime readback with explicit presence for each optional observation."""

from dataclasses import dataclass
from typing import Literal

CPScaleRealtimeField = Literal[
    "observed",
    "simulation_mode",
    "frames",
    "sim_time",
    "current_index",
    "message",
    "mode",
]
CP_SCALE_REALTIME_FIELDS: tuple[CPScaleRealtimeField, ...] = (
    "observed",
    "simulation_mode",
    "frames",
    "sim_time",
    "current_index",
    "message",
    "mode",
)


@dataclass(frozen=True)
class CPScaleRealtimeState:
    """Finite Realtime readback; ``present`` preserves observed field absence."""

    observed: bool | None = None
    simulation_mode: bool | None = None
    frames: int | None = None
    sim_time: float | int | None = None
    current_index: int | None = None
    message: str | None = None
    mode: str | None = None
    present: tuple[CPScaleRealtimeField, ...] = ()
