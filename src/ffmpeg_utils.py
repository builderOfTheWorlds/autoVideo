"""Thin wrappers around the ffmpeg / ffprobe command-line tools.

All subprocess interaction with ffmpeg lives here so the rest of the codebase
deals in Python and not shell strings.
"""
from __future__ import annotations

import functools
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from .logging_setup import get_logger

log = get_logger(__name__)


class FFmpegError(RuntimeError):
    """Raised when an ffmpeg/ffprobe invocation fails."""


@functools.lru_cache(maxsize=None)
def _find_tool(name: str) -> str:
    """Return the path to an ffmpeg tool, checking PATH then common WinGet installs."""
    found = shutil.which(name)
    if found:
        return found
    # WinGet installs under LOCALAPPDATA; walk one level to find the bin dir.
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    if local.exists():
        for candidate in local.rglob(f"{name}.exe"):
            return str(candidate)
    raise FFmpegError(
        f"{name} not found on PATH. Install with: winget install --id Gyan.FFmpeg -e"
    )


def check_tools() -> None:
    """Verify ffmpeg and ffprobe are available.

    Raises:
        FFmpegError: if either tool is missing.
    """
    for tool in ("ffmpeg", "ffprobe"):
        path = _find_tool(tool)
        log.debug("%s found at %s", tool, path)


def probe(path: str | Path) -> dict[str, Any]:
    """Return ffprobe metadata for a media file as a dict.

    Args:
        path: media file to probe.

    Returns:
        Parsed ffprobe JSON (``format`` + ``streams``).

    Raises:
        FFmpegError: if ffprobe fails.
    """
    path = Path(path)
    log.trace("probe path=%s", path)
    cmd = [
        _find_tool("ffprobe"), "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        log.error("ffprobe failed for %s: %s", path, proc.stderr.strip())
        raise FFmpegError(f"ffprobe failed for {path}: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def run(args: list[str], desc: str = "ffmpeg") -> None:
    """Run an ffmpeg command (without the leading 'ffmpeg').

    Args:
        args: ffmpeg arguments. ``-y`` is prepended automatically.
        desc: human-readable description for logs.

    Raises:
        FFmpegError: if ffmpeg exits non-zero.
    """
    cmd = [_find_tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error", *args]
    log.debug("Running %s: %s", desc, " ".join(cmd))
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    elapsed = time.perf_counter() - t0
    if proc.returncode != 0:
        log.error("%s failed after %.2fs: %s", desc, elapsed, proc.stderr.strip())
        raise FFmpegError(f"{desc} failed: {proc.stderr.strip()}")
    log.debug("%s completed in %.2fs", desc, elapsed)


def get_duration(path: str | Path) -> float:
    """Return the duration of a media file in seconds."""
    info = probe(path)
    dur = float(info.get("format", {}).get("duration", 0.0))
    log.trace("get_duration %s = %.3fs", path, dur)
    return dur


def extract_audio_segment(input_path: Path, output_path: Path,
                           start: float, end: float) -> None:
    """Extract a time slice from an audio file.

    Args:
        input_path: source audio file (WAV).
        output_path: destination file.
        start: start time in seconds.
        end: end time in seconds.
    """
    log.trace("extract_audio_segment %.3f-%.3f -> %s", start, end, output_path.name)
    run(
        ["-ss", f"{start:.6f}", "-to", f"{end:.6f}", "-i", str(input_path),
         "-c", "copy", str(output_path)],
        desc=f"extract audio segment {start:.1f}s-{end:.1f}s",
    )
