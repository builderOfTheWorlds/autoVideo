"""Upload the finished video. POC is local-only; cloud targets are stubs.

When ``upload.enabled`` is false (the POC default) this just reports the local
path. YouTube / TikTok backends are scaffolded for a later phase.
"""
from __future__ import annotations

from pathlib import Path

from .config import Config
from .logging_setup import get_logger

log = get_logger(__name__)


def _youtube(_video: Path, _cfg: Config) -> None:
    raise NotImplementedError(
        "YouTube upload not implemented yet. Needs YouTube Data API v3 + OAuth."
    )


def _tiktok(_video: Path, _cfg: Config) -> None:
    raise NotImplementedError(
        "TikTok upload not implemented yet. Needs TikTok Content Posting API."
    )


_TARGETS = {"youtube": _youtube, "tiktok": _tiktok}


def upload(video: Path, cfg: Config) -> None:
    """Upload (or, for POC, simply finalize) the produced video.

    Args:
        video: the finished video file.
        cfg: resolved configuration.
    """
    up = cfg.upload
    if not up.get("enabled", False):
        log.info("Upload disabled (local-only). Video saved at: %s", video)
        return

    target = up.get("target", "local")
    if target == "local":
        log.info("Upload target 'local'. Video saved at: %s", video)
        return
    if target not in _TARGETS:
        raise ValueError(f"Unknown upload target '{target}'. Options: local|youtube|tiktok")
    log.info("Uploading %s to %s", video.name, target)
    _TARGETS[target](video, cfg)
