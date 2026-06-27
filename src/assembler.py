"""Concatenate normalized clips into a single base video.

Because all clips share identical codecs/params (see clip_extractor), we use
ffmpeg's fast concat demuxer (stream copy, no re-encode). When the duration
policy is narration-driven, the clip sequence is repeated enough times to
cover the narration; the final trim to exact length happens in the encoder.
"""
from __future__ import annotations

import math
import time
from pathlib import Path

from . import ffmpeg_utils
from .config import Config
from .logging_setup import get_logger

log = get_logger(__name__)


def plan_repeats(num_clips: int, clip_length: float,
                 target_duration: float | None) -> int:
    """How many times the clip sequence repeats to cover the target duration.

    Args:
        num_clips: number of clips in one pass of the sequence.
        clip_length: length of each clip in seconds.
        target_duration: duration to cover; None means a single pass.

    Returns:
        Repeat count (>= 1).
    """
    per_loop = clip_length * num_clips
    if not target_duration or per_loop <= 0:
        return 1
    return max(1, math.ceil(target_duration / per_loop))


def _write_concat_list(clip_paths: list[Path], repeats: int, list_path: Path) -> None:
    """Write an ffmpeg concat demuxer list file repeating the sequence."""
    log.trace("_write_concat_list repeats=%d -> %s", repeats, list_path)
    lines = []
    for _ in range(repeats):
        for p in clip_paths:
            # concat demuxer requires forward slashes / escaped quotes.
            safe = str(p.resolve()).replace("\\", "/").replace("'", "'\\''")
            lines.append(f"file '{safe}'")
    list_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def assemble(clip_paths: list[Path], cfg: Config,
             target_duration: float | None = None) -> Path:
    """Concatenate clips into a single base video.

    Args:
        clip_paths: ordered, normalized clip files.
        cfg: resolved configuration.
        target_duration: if set (narration-driven mode), the sequence is
            looped to be at least this long.

    Returns:
        Path to the assembled base video (video only matters; audio is
        replaced later by the mixer).

    Raises:
        ValueError: if there are no clips to assemble.
    """
    log.trace("assemble n=%d target_duration=%s", len(clip_paths), target_duration)
    if not clip_paths:
        raise ValueError("No clips to assemble.")

    cfg.work_dir.mkdir(parents=True, exist_ok=True)
    clip_length = float(cfg.clips.get("clip_length_seconds", 6))

    repeats = plan_repeats(len(clip_paths), clip_length, target_duration)
    if repeats > 1:
        log.debug(
            "Looping sequence %d time(s): per_loop=%.1fs target=%.1fs",
            repeats, clip_length * len(clip_paths), target_duration,
        )

    list_path = cfg.work_dir / "concat_list.txt"
    _write_concat_list(clip_paths, repeats, list_path)

    out_path = cfg.work_dir / "base_video.mp4"
    t0 = time.perf_counter()
    ffmpeg_utils.run(
        ["-f", "concat", "-safe", "0", "-i", str(list_path),
         "-c", "copy", str(out_path)],
        desc="assemble base video",
    )
    elapsed = time.perf_counter() - t0
    log.info(
        "Assembled base video (%d clips x%d) in %.2fs -> %s",
        len(clip_paths), repeats, elapsed, out_path.name,
    )
    return out_path
