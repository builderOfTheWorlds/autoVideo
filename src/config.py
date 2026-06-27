"""Configuration loading and resolution for autoVideo.

Loads ``config.yaml``, applies defaults, resolves the target resolution from
the chosen orientation, and turns relative paths into absolute paths anchored
at the project root.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .logging_setup import get_logger

log = get_logger(__name__)

# Orientation presets -> (width, height)
_ORIENTATION_PRESETS = {
    "landscape": (1920, 1080),
    "vertical": (1080, 1920),
}


@dataclass
class Config:
    """Resolved, validated configuration."""

    root: Path
    raw: dict[str, Any] = field(repr=False)

    # resolved convenience fields
    input_dirs: list[Path] = field(init=False)
    stories: Path = field(init=False)
    output_dir: Path = field(init=False)
    clips_dir: Path = field(init=False)
    work_dir: Path = field(init=False)
    width: int = field(init=False)
    height: int = field(init=False)
    fps: int = field(init=False)

    def __post_init__(self) -> None:
        log.trace("Config.__post_init__ root=%s", self.root)
        paths = self.raw.get("paths", {})
        # Support list form (input_dirs) and legacy scalar form (input_dir).
        raw_dirs = paths.get("input_dirs") or [paths.get("input_dir", "input")]
        if isinstance(raw_dirs, str):
            raw_dirs = [raw_dirs]
        self.input_dirs = [self._resolve(d) for d in raw_dirs]
        # Support new "stories" key (file or dir) and legacy "stories_dir" key.
        self.stories = self._resolve(paths.get("stories") or paths.get("stories_dir", "stories"))
        self.output_dir = self._resolve(paths.get("output_dir", "output"))
        self.clips_dir = self._resolve(paths.get("clips_dir", "clips"))
        self.work_dir = self._resolve(paths.get("work_dir", "work"))

        self.width, self.height = self._resolve_resolution()
        self.fps = int(self.target.get("fps", 30))
        log.debug(
            "Resolved target=%dx%d@%dfps", self.width, self.height, self.fps
        )

    # --- section accessors (so callers read cfg.tts["engine"] etc.) ---
    @property
    def target(self) -> dict[str, Any]:
        return self.raw.get("target", {})

    @property
    def clips(self) -> dict[str, Any]:
        return self.raw.get("clips", {})

    @property
    def duration(self) -> dict[str, Any]:
        return self.raw.get("duration", {})

    @property
    def tts(self) -> dict[str, Any]:
        return self.raw.get("tts", {})

    @property
    def captions(self) -> dict[str, Any]:
        return self.raw.get("captions", {})

    @property
    def audio(self) -> dict[str, Any]:
        return self.raw.get("audio", {})

    @property
    def encode(self) -> dict[str, Any]:
        return self.raw.get("encode", {})

    @property
    def upload(self) -> dict[str, Any]:
        return self.raw.get("upload", {})

    @property
    def music(self) -> dict[str, Any]:
        return self.raw.get("music", {})

    @property
    def save_base_video(self) -> bool:
        return bool(self.raw.get("paths", {}).get("save_base_video", False))

    # --- helpers ---
    def _resolve(self, p: str) -> Path:
        path = Path(p)
        return path if path.is_absolute() else (self.root / path)

    def _resolve_resolution(self) -> tuple[int, int]:
        orientation = self.target.get("orientation", "landscape")
        if orientation in _ORIENTATION_PRESETS:
            return _ORIENTATION_PRESETS[orientation]
        if orientation == "custom":
            return int(self.target.get("width", 1920)), int(
                self.target.get("height", 1080)
            )
        log.warning("Unknown orientation '%s'; defaulting to landscape", orientation)
        return _ORIENTATION_PRESETS["landscape"]

    def ensure_dirs(self) -> None:
        """Create all working/output directories if missing."""
        for d in (self.output_dir, self.clips_dir, self.work_dir):
            d.mkdir(parents=True, exist_ok=True)
            log.debug("Ensured directory %s", d)


def load_config(config_path: str | Path | None = None) -> Config:
    """Load configuration from ``config.yaml``.

    Args:
        config_path: Path to the YAML file. Defaults to ``config.yaml`` in the
            project root (parent of the ``src`` directory).

    Returns:
        A resolved :class:`Config` instance.

    Raises:
        FileNotFoundError: if the config file does not exist.
    """
    root = Path(__file__).resolve().parents[1]
    path = Path(config_path) if config_path else (root / "config" / "config.yaml")
    log.trace("load_config path=%s", path)
    if not path.exists():
        log.error("Config file not found: %s", path)
        raise FileNotFoundError(f"Config file not found: {path}")
    with open(path, "r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    log.info("Loaded configuration from %s", path)
    return Config(root=root, raw=raw)
