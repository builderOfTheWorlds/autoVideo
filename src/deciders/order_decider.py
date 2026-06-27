"""Decide the ORDER clips appear in the final video.

POC default is ``source_alpha`` (group by source file, alphabetical). Other
strategies are pluggable.
"""
from __future__ import annotations

import random
from typing import Callable

from ..logging_setup import get_logger
from .clip_spec import ClipSpec

log = get_logger(__name__)

OrderStrategy = Callable[[list[ClipSpec]], list[ClipSpec]]


def _source_alpha(clips: list[ClipSpec]) -> list[ClipSpec]:
    """Group clips by source file (alphabetical), then by start time."""
    log.trace("_source_alpha n=%d", len(clips))
    return sorted(clips, key=lambda c: (c.source_index, c.start))


def _random(clips: list[ClipSpec]) -> list[ClipSpec]:
    """Shuffle all clips randomly."""
    log.trace("_random n=%d", len(clips))
    out = list(clips)
    random.shuffle(out)
    return out


def _interleave(clips: list[ClipSpec]) -> list[ClipSpec]:
    """Round-robin across sources: src0c0, src1c0, src2c0, src0c1, ..."""
    log.trace("_interleave n=%d", len(clips))
    by_source: dict[int, list[ClipSpec]] = {}
    for c in sorted(clips, key=lambda c: (c.source_index, c.start)):
        by_source.setdefault(c.source_index, []).append(c)
    out: list[ClipSpec] = []
    buckets = list(by_source.values())
    i = 0
    while any(i < len(b) for b in buckets):
        for b in buckets:
            if i < len(b):
                out.append(b[i])
        i += 1
    return out


def _manifest(_clips: list[ClipSpec]) -> list[ClipSpec]:
    raise NotImplementedError(
        "order_decider 'manifest' is not implemented yet. "
        "Use 'source_alpha', 'random', or 'interleave'."
    )


_STRATEGIES: dict[str, OrderStrategy] = {
    "source_alpha": _source_alpha,
    "random": _random,
    "interleave": _interleave,
    "manifest": _manifest,
}


def order_clips(clips: list[ClipSpec], *, strategy: str) -> list[ClipSpec]:
    """Order clips using the named strategy.

    Args:
        clips: clips to order.
        strategy: one of ``_STRATEGIES`` keys.

    Returns:
        Ordered list of clips.

    Raises:
        ValueError: if the strategy name is unknown.
    """
    log.trace("order_clips strategy=%s", strategy)
    if strategy not in _STRATEGIES:
        raise ValueError(
            f"Unknown order_decider '{strategy}'. Options: {sorted(_STRATEGIES)}"
        )
    ordered = _STRATEGIES[strategy](clips)
    log.info("Ordered %d clip(s) using '%s' strategy", len(ordered), strategy)
    return ordered
