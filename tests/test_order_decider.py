"""Tests for the order decider strategies."""
from pathlib import Path

import pytest

from src.deciders.clip_spec import ClipSpec
from src.deciders.order_decider import order_clips


def _clips() -> list[ClipSpec]:
    # Deliberately out of order.
    return [
        ClipSpec(Path("input/b.mp4"), 1, 10.0, 5),
        ClipSpec(Path("input/a.mp4"), 0, 8.0, 5),
        ClipSpec(Path("input/b.mp4"), 1, 2.0, 5),
        ClipSpec(Path("input/a.mp4"), 0, 1.0, 5),
    ]


def test_source_alpha_groups_by_source_then_start():
    ordered = order_clips(_clips(), strategy="source_alpha")
    keys = [(c.source_index, c.start) for c in ordered]
    assert keys == [(0, 1.0), (0, 8.0), (1, 2.0), (1, 10.0)]


def test_interleave_alternates_sources():
    ordered = order_clips(_clips(), strategy="interleave")
    # First two clips should come from different sources.
    assert ordered[0].source_index != ordered[1].source_index


def test_order_preserves_clip_count():
    clips = _clips()
    for strategy in ("source_alpha", "random", "interleave"):
        assert len(order_clips(clips, strategy=strategy)) == len(clips)


def test_unknown_strategy_raises():
    with pytest.raises(ValueError):
        order_clips(_clips(), strategy="bogus")


def test_manifest_not_implemented():
    with pytest.raises(NotImplementedError):
        order_clips(_clips(), strategy="manifest")
