"""Shared data type describing a planned clip extraction."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass
class ClipSpec:
    """A single planned clip: a time window within a source video."""

    source_path: Path
    source_index: int   # alphabetical index of the source video
    start: float        # start time in seconds within the source
    length: float       # clip length in seconds

    @property
    def end(self) -> float:
        return self.start + self.length
