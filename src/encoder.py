"""Final encode: burn captions onto the base video, attach the mixed audio,
trim to the narration length, and output a web-friendly MP4.
"""
from __future__ import annotations

import time
from pathlib import Path

from . import ffmpeg_utils, hwaccel
from .config import Config
from .logging_setup import get_logger

log = get_logger(__name__)


def _escape_subtitle_path(path: Path) -> str:
    """Escape a path for use inside ffmpeg's ass/subtitles filter on Windows.

    ffmpeg filtergraphs treat ``\\`` and ``:`` specially, so a raw Windows
    path like ``C:\\dir\\f.ass`` must become ``C\\:/dir/f.ass``.
    """
    s = str(path.resolve()).replace("\\", "/").replace(":", "\\:")
    return f"ass='{s}'"


def encode_final(base_video: Path, mixed_audio: Path, captions: Path | None,
                 cfg: Config, duration: float | None, out_name: str,
                 out_dir: Path | None = None) -> Path:
    """Render the final video file.

    Args:
        base_video: assembled (looped) base video — video stream source.
        mixed_audio: final mixed audio track.
        captions: optional .ass file to burn in.
        cfg: resolved configuration.
        duration: trim output to this length (seconds); None = keep full.
        out_name: output filename (without directory).
        out_dir: directory to write into; defaults to cfg.output_dir.

    Returns:
        Path to the finished MP4.
    """
    log.trace("encode_final out=%s duration=%s captions=%s",
              out_name, duration, captions is not None)
    target_dir = out_dir or cfg.output_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    out_path = target_dir / out_name
    encode = cfg.encode

    # GPU decode (NVDEC) of the base video, then GPU/CPU encode.
    args = [*hwaccel.decode_args(cfg), "-i", str(base_video), "-i", str(mixed_audio)]

    # Map base video stream + mixed audio stream.
    args += ["-map", "0:v:0", "-map", "1:a:0"]

    if captions is not None:
        args += ["-vf", _escape_subtitle_path(captions)]

    args += [
        *hwaccel.video_encode_args(cfg),
        "-c:a", encode.get("audio_codec", "aac"),
        "-b:a", encode.get("audio_bitrate", "192k"),
    ]

    if duration:
        args += ["-t", f"{duration:.3f}"]
    if encode.get("faststart", True):
        args += ["-movflags", "+faststart"]

    args += [str(out_path)]
    t0 = time.perf_counter()
    ffmpeg_utils.run(args, desc="final encode")
    elapsed = time.perf_counter() - t0
    log.info("Encoded final video in %.2fs -> %s", elapsed, out_path)
    return out_path
