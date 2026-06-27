"""Build and write a per-run manifest describing clip provenance.

Records, for a finished video, exactly which source video each segment came
from, the in/out timestamps within that source, and where the segment lands on
the final video's timeline (accounting for sequence looping and the final trim
to the narration length).

Two files are written into the run folder:
  * ``manifest.json`` — machine-readable, full detail.
  * ``manifest.txt``  — human-readable summary.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path

from .config import Config
from .deciders import ClipSpec
from .logging_setup import get_logger
from .video_scanner import SourceVideo

log = get_logger(__name__)


@dataclass
class TimelineEntry:
    """One segment placed on the final video's timeline."""

    index: int            # position in the final video (0-based)
    loop_iteration: int   # which repeat of the sequence this came from
    source_file: str      # source video filename
    source_start: float   # in-point within the source (seconds)
    source_end: float     # out-point within the source (seconds)
    output_start: float   # start time on the final timeline (seconds)
    output_end: float     # end time on the final timeline (seconds)


def build_timeline(ordered: list[ClipSpec], repeats: int,
                   total_duration: float | None) -> list[TimelineEntry]:
    """Lay the ordered (and looped) clips onto the final timeline.

    Args:
        ordered: clips in final order (one pass of the sequence).
        repeats: how many times the sequence repeats (see assembler.plan_repeats).
        total_duration: trim point of the final video; None = no trim.

    Returns:
        Timeline entries up to ``total_duration``.
    """
    log.trace("build_timeline n=%d repeats=%d", len(ordered), repeats)
    entries: list[TimelineEntry] = []
    cursor = 0.0
    idx = 0
    for loop_i in range(repeats):
        for spec in ordered:
            if total_duration is not None and cursor >= total_duration:
                return entries
            out_start = cursor
            out_end = cursor + spec.length
            if total_duration is not None:
                out_end = min(out_end, total_duration)
            entries.append(TimelineEntry(
                index=idx,
                loop_iteration=loop_i,
                source_file=spec.source_path.name,
                source_start=round(spec.start, 3),
                source_end=round(spec.end, 3),
                output_start=round(out_start, 3),
                output_end=round(out_end, 3),
            ))
            cursor = out_end
            idx += 1
    return entries


def _format_ts(seconds: float) -> str:
    """Format seconds as M:SS.s for the human-readable manifest."""
    m = int(seconds // 60)
    s = seconds % 60
    return f"{m}:{s:05.2f}"


def write_manifest(run_dir: Path, cfg: Config, *, sources: list[SourceVideo],
                   story_file: Path, narration_duration: float,
                   timeline: list[TimelineEntry], output_video: Path,
                   stem: str = "manifest") -> Path:
    """Write manifest.json and manifest.txt into the run folder.

    Args:
        run_dir: the timestamped run directory.
        cfg: resolved configuration.
        sources: scanned source videos used in the run.
        story_file: the story script that was narrated.
        narration_duration: length of the narration (seconds).
        timeline: built timeline entries.
        output_video: path to the finished video.

    Returns:
        Path to manifest.json.
    """
    log.trace("write_manifest run_dir=%s entries=%d", run_dir, len(timeline))
    final_duration = timeline[-1].output_end if timeline else 0.0

    data = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "output_video": output_video.name,
        "story_file": str(story_file),
        "settings": {
            "resolution": f"{cfg.width}x{cfg.height}",
            "fps": cfg.fps,
            "segment_decider": cfg.clips.get("segment_decider"),
            "order_decider": cfg.clips.get("order_decider"),
            "clip_length_seconds": cfg.clips.get("clip_length_seconds"),
            "clips_per_video": cfg.clips.get("clips_per_video"),
            "duration_mode": cfg.duration.get("mode"),
            "tts_engine": cfg.tts.get("engine"),
            "caption_style": cfg.captions.get("style"),
        },
        "narration_duration": round(narration_duration, 3),
        "final_duration": round(final_duration, 3),
        "source_videos": [
            {
                "file": s.name,
                "duration": round(s.duration, 3),
                "resolution": f"{s.width}x{s.height}",
                "fps": round(s.fps, 3),
                "has_audio": s.has_audio,
            }
            for s in sources
        ],
        "timeline": [asdict(e) for e in timeline],
    }

    json_path = run_dir / f"{stem}.json"
    json_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    # Human-readable companion.
    lines = [
        "autoVideo run manifest",
        "=" * 60,
        f"Generated:   {data['generated_at']}",
        f"Output:      {output_video.name}",
        f"Story:       {story_file.name}",
        f"Resolution:  {cfg.width}x{cfg.height} @ {cfg.fps}fps",
        f"Deciders:    segment={cfg.clips.get('segment_decider')}, "
        f"order={cfg.clips.get('order_decider')}",
        f"Narration:   {_format_ts(narration_duration)}",
        f"Final length:{_format_ts(final_duration)}",
        "",
        f"Source videos ({len(sources)}):",
    ]
    for s in sources:
        lines.append(f"  - {s.name}  ({_format_ts(s.duration)}, "
                     f"{s.width}x{s.height}, audio={s.has_audio})")
    lines += ["", f"Timeline ({len(timeline)} segments):",
              f"  {'#':>3}  {'out start':>9}  {'out end':>9}  "
              f"{'src in':>7}  {'src out':>7}  loop  source"]
    for e in timeline:
        lines.append(
            f"  {e.index:>3}  {_format_ts(e.output_start):>9}  "
            f"{_format_ts(e.output_end):>9}  {e.source_start:>7.2f}  "
            f"{e.source_end:>7.2f}  {e.loop_iteration:>4}  {e.source_file}"
        )
    txt_path = run_dir / f"{stem}.txt"
    txt_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    log.info("Wrote manifest (%d segments) -> %s", len(timeline), json_path.name)
    return json_path
