"""GPU acceleration helpers (NVIDIA NVENC/NVDEC + CUDA Whisper).

Centralizes the decision of whether to use the GPU and produces the matching
ffmpeg argument lists. Everything degrades gracefully: if a capability isn't
present, callers transparently fall back to CPU.

Detection results are cached so we only probe ffmpeg once per process.
"""
from __future__ import annotations

import functools
import subprocess

from . import ffmpeg_utils
from .config import Config
from .logging_setup import get_logger

log = get_logger(__name__)


# --- Capability detection (cached) ---------------------------------------

@functools.lru_cache(maxsize=None)
def has_encoder(name: str) -> bool:
    """Return True if ffmpeg lists the given encoder (e.g. 'h264_nvenc')."""
    try:
        ffmpeg = ffmpeg_utils._find_tool("ffmpeg")
        out = subprocess.run([ffmpeg, "-hide_banner", "-encoders"],
                             capture_output=True, text=True)
        present = name in out.stdout
        log.debug("encoder '%s' available: %s", name, present)
        return present
    except Exception as exc:  # detection must never crash the pipeline
        log.warning("encoder detection failed (%s); assuming unavailable", exc)
        return False


@functools.lru_cache(maxsize=None)
def has_hwaccel(name: str) -> bool:
    """Return True if ffmpeg lists the given hwaccel (e.g. 'cuda')."""
    try:
        ffmpeg = ffmpeg_utils._find_tool("ffmpeg")
        out = subprocess.run([ffmpeg, "-hide_banner", "-hwaccels"],
                             capture_output=True, text=True)
        present = name in out.stdout.split()
        log.debug("hwaccel '%s' available: %s", name, present)
        return present
    except Exception as exc:
        log.warning("hwaccel detection failed (%s); assuming unavailable", exc)
        return False


# --- Config-driven decisions ---------------------------------------------

def _acc(cfg: Config) -> dict:
    return cfg.raw.get("acceleration", {})


def gpu_enabled(cfg: Config) -> bool:
    return bool(_acc(cfg).get("gpu", False))


_NVENC_ALIASES = {"nvenc": "h264_nvenc", "hevc_nvenc": "hevc_nvenc", "h264_nvenc": "h264_nvenc"}


def _gpu_encoder_name(cfg: Config) -> str:
    """Resolve the configured encoder value to an ffmpeg encoder name."""
    configured = _acc(cfg).get("encoder", "nvenc")
    return _NVENC_ALIASES.get(configured, configured)


def use_nvenc(cfg: Config) -> bool:
    """Whether to encode with NVENC (GPU on, requested, and available)."""
    configured = _acc(cfg).get("encoder", "nvenc")
    if not gpu_enabled(cfg) or configured not in _NVENC_ALIASES:
        return False
    return has_encoder(_gpu_encoder_name(cfg))


def use_nvdec(cfg: Config) -> bool:
    """Whether to decode source video on the GPU (NVDEC via -hwaccel cuda)."""
    return gpu_enabled(cfg) and _acc(cfg).get("decode", True) and has_hwaccel("cuda")


# --- ffmpeg argument builders --------------------------------------------

def decode_args(cfg: Config) -> list[str]:
    """Input-decode args; prepend immediately before the source ``-i``.

    Uses plain ``-hwaccel cuda`` (no output_format) so decoded frames are
    downloaded to system memory and CPU filters (scale/pad/subtitles) still
    work unchanged — we offload decode without rewriting the filter chain.
    """
    return ["-hwaccel", "cuda"] if use_nvdec(cfg) else []


def video_encode_args(cfg: Config) -> list[str]:
    """Video codec + quality args, GPU or CPU depending on config/availability."""
    encode = cfg.encode
    pix = cfg.target.get("pixel_format", "yuv420p")
    crf = str(encode.get("crf", 28))

    if use_nvenc(cfg):
        enc = _gpu_encoder_name(cfg)
        preset = _acc(cfg).get("nvenc_preset", "p5")
        # NVENC: constant-quality VBR. -cq mirrors libx26x -crf closely enough.
        args = ["-c:v", enc, "-preset", preset, "-rc", "vbr",
                "-cq", crf, "-b:v", "0", "-pix_fmt", pix]
        if enc == "hevc_nvenc":
            args += ["-tag:v", "hvc1"]
        return args

    cpu_codec = cfg.target.get("video_codec", "libx265")
    args = ["-c:v", cpu_codec,
            "-preset", encode.get("preset", "medium"),
            "-crf", crf, "-pix_fmt", pix]
    if cpu_codec == "libx265":
        args += ["-tag:v", "hvc1"]
    return args


def whisper_params(cfg: Config) -> tuple[str, str]:
    """Resolve (device, compute_type) for faster-whisper from config.

    ``auto`` picks CUDA when GPU is enabled, else CPU. The caller is expected
    to fall back to CPU if CUDA libraries turn out to be missing at runtime.
    """
    acc = _acc(cfg)
    device = acc.get("whisper_device", "auto")
    compute = acc.get("whisper_compute", "auto")
    if device == "auto":
        device = "cuda" if gpu_enabled(cfg) else "cpu"
    if compute == "auto":
        compute = "float16" if device == "cuda" else "int8"
    log.debug("whisper device=%s compute=%s", device, compute)
    return device, compute
