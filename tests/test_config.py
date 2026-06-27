"""Tests for config loading and resolution."""
import textwrap
from pathlib import Path

import pytest

from src.config import load_config


def _write_config(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "config.yaml"
    p.write_text(textwrap.dedent(body), encoding="utf-8")
    return p


def test_landscape_resolution(tmp_path):
    cfg = load_config(_write_config(tmp_path, """
        target:
          orientation: landscape
          fps: 30
    """))
    assert (cfg.width, cfg.height) == (1920, 1080)
    assert cfg.fps == 30


def test_vertical_resolution(tmp_path):
    cfg = load_config(_write_config(tmp_path, """
        target:
          orientation: vertical
    """))
    assert (cfg.width, cfg.height) == (1080, 1920)


def test_custom_resolution(tmp_path):
    cfg = load_config(_write_config(tmp_path, """
        target:
          orientation: custom
          width: 1280
          height: 720
    """))
    assert (cfg.width, cfg.height) == (1280, 720)


def test_missing_file_raises():
    with pytest.raises(FileNotFoundError):
        load_config("definitely_not_here.yaml")
