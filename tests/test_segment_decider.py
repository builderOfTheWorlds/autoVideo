"""Tests for the segment decider strategies."""
from pathlib import Path

import pytest

from src.deciders.segment_decider import select_segments
from src.video_scanner import SourceVideo


def _video(name: str, duration: float) -> SourceVideo:
    return SourceVideo(Path(f"input/{name}"), duration, 1920, 1080, 30.0, True)


def test_uniform_returns_requested_clip_count():
    videos = [_video("a.mp4", 60.0), _video("b.mp4", 60.0)]
    specs = select_segments(videos, strategy="uniform", clips_per_video=3,
                            clip_length=5, edge_padding=2.0)
    assert len(specs) == 6  # 2 videos x 3 clips


def test_uniform_clips_within_bounds():
    videos = [_video("a.mp4", 30.0)]
    specs = select_segments(videos, strategy="uniform", clips_per_video=2,
                            clip_length=6, edge_padding=2.0)
    for s in specs:
        assert s.start >= 0
        assert s.end <= 30.0


def test_short_video_is_skipped():
    # 4s video cannot hold a 6s clip.
    videos = [_video("tiny.mp4", 4.0)]
    specs = select_segments(videos, strategy="uniform", clips_per_video=1,
                            clip_length=6, edge_padding=2.0)
    assert specs == []


@pytest.mark.parametrize("strategy", ["scene", "motion", "manifest"])
def test_unimplemented_strategies_raise(strategy):
    videos = [_video("a.mp4", 60.0)]
    with pytest.raises(NotImplementedError):
        select_segments(videos, strategy=strategy, clips_per_video=1,
                        clip_length=5, edge_padding=2.0)


def test_unknown_strategy_raises_value_error():
    with pytest.raises(ValueError):
        select_segments([_video("a.mp4", 60.0)], strategy="bogus",
                        clips_per_video=1, clip_length=5, edge_padding=2.0)
