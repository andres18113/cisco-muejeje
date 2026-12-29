"""Preserve the CP-SCALE exception names for existing application callers."""

from ..ports.cp_scale_failure import CanonicalLiveFailure, CPScaleStageFailure

__all__ = ["CPScaleStageFailure", "CanonicalLiveFailure"]
