"""Tests for the manifest timeline builder."""
from pathlib import Path

from src.assembler import plan_repeats
from src.deciders.clip_spec import ClipSpec
from src.manifest import build_timeline


def _specs() -> list[ClipSpec]:
    return [
        ClipSpec(Path("input/a.mp4"), 0, 2.0, 5.0),
        ClipSpec(Path("input/b.mp4"), 1, 3.0, 5.0),
    ]


def test_timeline_single_pass_no_trim():
    timeline = build_timeline(_specs(), repeats=1, total_duration=None)
    assert len(timeline) == 2
    assert timeline[0].output_start == 0.0
    assert timeline[0].output_end == 5.0
    assert timeline[1].output_start == 5.0
    assert timeline[1].output_end == 10.0


def test_timeline_records_source_in_out():
    timeline = build_timeline(_specs(), repeats=1, total_duration=None)
    assert timeline[0].source_file == "a.mp4"
    assert timeline[0].source_start == 2.0
    assert timeline[0].source_end == 7.0


def test_timeline_loops_and_trims_to_duration():
    # Two 5s clips = 10s per loop. Narration 23s -> needs 3 loops (30s), trim 23s.
    specs = _specs()
    repeats = plan_repeats(len(specs), clip_length=5.0, target_duration=23.0)
    assert repeats == 3
    timeline = build_timeline(specs, repeats=repeats, total_duration=23.0)
    # Last segment is trimmed exactly at 23s.
    assert timeline[-1].output_end == 23.0
    # Nothing starts at/after the trim point.
    assert all(e.output_start < 23.0 for e in timeline)
    # loop_iteration increments across repeats.
    assert timeline[-1].loop_iteration == 2


def test_timeline_indexes_are_sequential():
    specs = _specs()
    timeline = build_timeline(specs, repeats=2, total_duration=None)
    assert [e.index for e in timeline] == [0, 1, 2, 3]
