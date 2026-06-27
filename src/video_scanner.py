"""Scan an input directory for source videos and probe their metadata."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import ffmpeg_utils
from .logging_setup import get_logger

log = get_logger(__name__)

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv", ".wmv"}

_DEFAULT_CACHE = Path(".cache") / "scan_cache.json"


@dataclass
class SourceVideo:
    """Metadata for a single source video."""

    path: Path
    duration: float          # seconds
    width: int
    height: int
    fps: float
    has_audio: bool

    @property
    def name(self) -> str:
        return self.path.name


def _parse_fps(rate: str) -> float:
    """Parse an ffprobe frame-rate string like '30000/1001'."""
    try:
        if "/" in rate:
            num, den = rate.split("/")
            return float(num) / float(den) if float(den) else 0.0
        return float(rate)
    except (ValueError, ZeroDivisionError):
        return 0.0


def _build_source(path: Path, info: dict[str, Any]) -> SourceVideo | None:
    """Build a SourceVideo from an ffprobe info dict, or None if unusable."""
    streams = info.get("streams", [])
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video_stream is None:
        log.warning("No video stream in %s; skipping", path)
        return None
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    duration = float(info.get("format", {}).get("duration", 0.0))
    return SourceVideo(
        path=path,
        duration=duration,
        width=int(video_stream.get("width", 0)),
        height=int(video_stream.get("height", 0)),
        fps=_parse_fps(video_stream.get("avg_frame_rate", "0")),
        has_audio=has_audio,
    )


def _load_cache(cache_path: Path) -> dict:
    try:
        if cache_path.exists():
            return json.loads(cache_path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def _save_cache(cache_path: Path, data: dict) -> None:
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception as exc:
        log.warning("Could not write scan cache: %s", exc)


def scan_videos(
    input_dirs: Path | list[Path],
    cache_path: Path = _DEFAULT_CACHE,
) -> list[SourceVideo]:
    """Find and probe all videos across one or more input directories.

    Results are cached in *cache_path* (default ``.cache/scan_cache.json``).
    Files whose modification time and size are unchanged since the last run
    are read from the cache instead of re-probing with ffprobe, making
    subsequent runs much faster over large video libraries.

    Args:
        input_dirs: a single directory or a list of directories to scan
            (recursive — all subdirectories are included).
        cache_path: where to persist the probe cache between runs.

    Returns:
        List of :class:`SourceVideo`, sorted alphabetically by filename across
        all directories. Duplicate filenames from different directories are both
        included.

    Raises:
        FileNotFoundError: if any of the supplied directories does not exist.
    """
    dirs: list[Path] = [input_dirs] if isinstance(input_dirs, Path) else list(input_dirs)
    log.trace("scan_videos dirs=%s", dirs)

    candidates: list[Path] = []
    for d in dirs:
        if not d.exists():
            log.error("Input directory does not exist: %s", d)
            raise FileNotFoundError(f"Input directory does not exist: {d}")
        dir_files = sorted(
            p for p in d.rglob("*")
            if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
        )
        log.debug("Found %d candidate video file(s) in %s (recursive)", len(dir_files), d)
        candidates.extend(dir_files)

    cache = _load_cache(cache_path)
    cache_updated = False
    hits = 0

    sources: list[SourceVideo] = []
    for path in candidates:
        key = str(path)
        try:
            stat = path.stat()
            mtime, size = stat.st_mtime, stat.st_size
        except OSError:
            mtime, size = 0.0, 0

        entry = cache.get(key)
        if entry and entry.get("mtime") == mtime and entry.get("size") == size:
            info = entry["probe"]
            hits += 1
            log.trace("Cache hit: %s", path.name)
        else:
            try:
                info = ffmpeg_utils.probe(path)
            except ffmpeg_utils.FFmpegError:
                log.warning("Skipping unreadable file: %s", path)
                continue
            cache[key] = {"mtime": mtime, "size": size, "probe": info}
            cache_updated = True

        src = _build_source(path, info)
        if src is not None:
            sources.append(src)
            log.debug(
                "Scanned %s (%.1fs, %dx%d, %.2ffps, audio=%s)",
                src.name, src.duration, src.width, src.height, src.fps, src.has_audio,
            )

    if cache_updated:
        _save_cache(cache_path, cache)

    if not sources:
        log.warning("No usable videos found in %s", dirs)
    else:
        log.info(
            "Scanned %d usable video(s) from %d director(ies) (%d cached, %d probed)",
            len(sources), len(dirs), hits, len(sources) - hits,
        )
    return sources
