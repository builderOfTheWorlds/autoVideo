"""Extract clips from source videos and normalize them to the target format.

Every clip is re-encoded to identical resolution / fps / codec / audio params
so they can be concatenated without glitches. Clips are scaled to fit the
target frame and letterboxed (padded) to preserve aspect ratio.
"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from . import ffmpeg_utils, hwaccel
from .config import Config
from .deciders import ClipSpec
from .logging_setup import get_logger

log = get_logger(__name__)

# Normalized audio params shared by all clips (so concat is clean).
_AUDIO_RATE = 48000
_AUDIO_CHANNELS = 2


def _video_filter(width: int, height: int, fps: int) -> str:
    """Build a scale+pad+fps filter chain normalizing to the target frame."""
    return (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,"
        f"setsar=1,fps={fps}"
    )


def _extract_one(spec: ClipSpec, index: int, cfg: Config, has_audio: bool) -> Path:
    """Extract and normalize a single clip; return its output path."""
    out_path = cfg.clips_dir / f"clip_{index:04d}.mp4"
    thread = threading.current_thread().name
    log.trace("[%s] _extract_one clip_%04d: %s @ %.2fs", thread, index, spec.source_path.name, spec.start)
    t0 = time.perf_counter()

    vf = _video_filter(cfg.width, cfg.height, cfg.fps)

    # Fast seek: -ss before -i jumps to the nearest keyframe, then -t trims
    # to the requested length.  Up to ~1-2s positional imprecision vs accurate
    # seek (-ss after -i), which is acceptable for B-roll footage and avoids
    # decoding from the stream start on every clip.
    args = [
        "-ss", f"{spec.start:.3f}",
        *hwaccel.decode_args(cfg),
        "-i", str(spec.source_path),
        "-t", f"{spec.length:.3f}",
    ]

    if not has_audio:
        # Synthesize silent audio so every clip has a uniform audio stream.
        args += ["-f", "lavfi", "-i",
                 f"anullsrc=channel_layout=stereo:sample_rate={_AUDIO_RATE}"]

    args += [
        "-vf", vf,
        *hwaccel.video_encode_args(cfg),
        "-c:a", "aac", "-ar", str(_AUDIO_RATE), "-ac", str(_AUDIO_CHANNELS),
        "-r", str(cfg.fps),
    ]
    if not has_audio:
        # Map the synthesized silence and stop at the video length.
        args += ["-map", "0:v:0", "-map", "1:a:0", "-shortest"]

    args += [str(out_path)]
    ffmpeg_utils.run(args, desc=f"extract clip {index}")
    elapsed = time.perf_counter() - t0
    log.info(
        "[%s] clip_%04d done in %.2fs: src=%s start=%.2fs len=%.2fs",
        thread, index, elapsed, spec.source_path.name, spec.start, spec.length,
    )
    return out_path


def extract_clips(specs: list[ClipSpec], cfg: Config,
                  audio_by_path: dict[Path, bool]) -> list[Path]:
    """Extract and normalize all clips in parallel.

    Args:
        specs: ordered clip specs to extract.
        cfg: resolved configuration.
        audio_by_path: maps each source path -> whether it has an audio stream.

    Returns:
        List of normalized clip file paths, in the same order as ``specs``.
    """
    log.trace("extract_clips n=%d", len(specs))
    cfg.clips_dir.mkdir(parents=True, exist_ok=True)

    total = len(specs)
    workers = cfg.raw.get("acceleration", {}).get("extract_workers", 4)
    log.info("Starting parallel extraction: %d clip(s) with %d worker(s)", total, workers)

    paths: list[Path | None] = [None] * total
    t_batch = time.perf_counter()

    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="extractor") as pool:
        futures = {
            pool.submit(_extract_one, spec, i, cfg, audio_by_path.get(spec.source_path, False)): i
            for i, spec in enumerate(specs)
        }
        completed = 0
        for fut in as_completed(futures):
            i = futures[fut]
            completed += 1
            try:
                paths[i] = fut.result()
                log.info("Progress: %d/%d clips extracted (clip_%04d)", completed, total, i)
            except Exception as exc:
                log.error(
                    "Clip %d extraction failed [%d/%d]: src=%s error=%s",
                    i, completed, total, specs[i].source_path.name, exc,
                )
                raise

    total_elapsed = time.perf_counter() - t_batch
    log.info(
        "Extracted %d clip(s) in %.2fs (avg %.2fs/clip, %d workers) -> %s",
        total, total_elapsed,
        total_elapsed / total if total else 0,
        workers, cfg.clips_dir,
    )
    return paths  # type: ignore[return-value]
