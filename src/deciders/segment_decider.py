"""Decide WHERE to cut clips within each source video.

Strategies are registered in ``_STRATEGIES``. The POC ships ``uniform`` and
``random``; ``scene`` / ``motion`` / ``manifest`` are stubs to fill in later.
"""
from __future__ import annotations

import random
from typing import Callable

from ..logging_setup import get_logger
from ..video_scanner import SourceVideo
from .clip_spec import ClipSpec

log = get_logger(__name__)

# A strategy: (videos, clips_per_video, clip_length, edge_padding) -> [ClipSpec]
Strategy = Callable[[list[SourceVideo], int, float, float], list[ClipSpec]]


def _usable_window(video: SourceVideo, clip_length: float, edge_padding: float
                   ) -> tuple[float, float] | None:
    """Return (earliest_start, latest_start) for a clip, or None if too short."""
    earliest = edge_padding
    latest = video.duration - edge_padding - clip_length
    if latest < earliest:
        # Not enough room with padding — fall back to no padding.
        latest = video.duration - clip_length
        earliest = 0.0
    if latest < earliest:
        log.warning(
            "%s (%.1fs) too short for a %.1fs clip; skipping",
            video.name, video.duration, clip_length,
        )
        return None
    return earliest, latest


def _uniform(videos: list[SourceVideo], clips_per_video: int,
             clip_length: float, edge_padding: float) -> list[ClipSpec]:
    """Evenly spaced clips across each video's timeline."""
    log.trace("_uniform clips_per_video=%d clip_length=%.1f", clips_per_video, clip_length)
    specs: list[ClipSpec] = []
    for idx, video in enumerate(videos):
        window = _usable_window(video, clip_length, edge_padding)
        if window is None:
            continue
        earliest, latest = window
        span = latest - earliest
        for i in range(clips_per_video):
            # Spread N clips evenly across [earliest, latest].
            frac = (i + 0.5) / clips_per_video if clips_per_video > 1 else 0.0
            start = earliest + span * frac
            specs.append(ClipSpec(video.path, idx, round(start, 3), clip_length))
            log.debug("uniform clip: %s @ %.2fs (+%.1fs)", video.name, start, clip_length)
    return specs


def _random(videos: list[SourceVideo], clips_per_video: int,
            clip_length: float, edge_padding: float) -> list[ClipSpec]:
    """Random start positions within each video's usable window."""
    log.trace("_random clips_per_video=%d", clips_per_video)
    specs: list[ClipSpec] = []
    for idx, video in enumerate(videos):
        window = _usable_window(video, clip_length, edge_padding)
        if window is None:
            continue
        earliest, latest = window
        for _ in range(clips_per_video):
            start = random.uniform(earliest, latest)
            specs.append(ClipSpec(video.path, idx, round(start, 3), clip_length))
            log.debug("random clip: %s @ %.2fs", video.name, start)
    return specs


def _not_implemented(name: str) -> Strategy:
    def _stub(*_args, **_kwargs) -> list[ClipSpec]:
        raise NotImplementedError(
            f"segment_decider '{name}' is not implemented yet. "
            "Use 'uniform' or 'random'."
        )
    return _stub


_STRATEGIES: dict[str, Strategy] = {
    "uniform": _uniform,
    "random": _random,
    "scene": _not_implemented("scene"),
    "motion": _not_implemented("motion"),
    "manifest": _not_implemented("manifest"),
}


def select_segments(videos: list[SourceVideo], *, strategy: str,
                    clips_per_video: int, clip_length: float,
                    edge_padding: float) -> list[ClipSpec]:
    """Pick clip windows from the source videos using the named strategy.

    Args:
        videos: scanned source videos.
        strategy: one of ``_STRATEGIES`` keys.
        clips_per_video: how many clips to take from each video.
        clip_length: length of each clip in seconds.
        edge_padding: seconds to skip at the start/end of each video.

    Returns:
        List of :class:`ClipSpec`.

    Raises:
        ValueError: if the strategy name is unknown.
    """
    log.trace("select_segments strategy=%s", strategy)
    if strategy not in _STRATEGIES:
        raise ValueError(
            f"Unknown segment_decider '{strategy}'. "
            f"Options: {sorted(_STRATEGIES)}"
        )
    specs = _STRATEGIES[strategy](videos, clips_per_video, clip_length, edge_padding)
    log.info("Selected %d clip(s) using '%s' strategy", len(specs), strategy)
    return specs
