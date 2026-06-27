"""Tests for the GPU acceleration decision logic (detection is mocked)."""
from pathlib import Path

import pytest

from src import hwaccel
from src.config import Config


def _cfg(acc: dict) -> Config:
    raw = {
        "target": {"video_codec": "libx264", "pixel_format": "yuv420p"},
        "encode": {"crf": 23, "preset": "medium"},
        "acceleration": acc,
    }
    return Config(root=Path("."), raw=raw)


@pytest.fixture(autouse=True)
def _clear_caches():
    hwaccel.has_encoder.cache_clear()
    hwaccel.has_hwaccel.cache_clear()
    yield


def test_nvenc_used_when_enabled_and_available(monkeypatch):
    monkeypatch.setattr(hwaccel, "has_encoder", lambda name: True)
    cfg = _cfg({"gpu": True, "encoder": "nvenc", "nvenc_preset": "p5"})
    args = hwaccel.video_encode_args(cfg)
    assert "h264_nvenc" in args
    assert "-cq" in args and "23" in args
    assert "p5" in args


def test_cpu_used_when_gpu_disabled(monkeypatch):
    monkeypatch.setattr(hwaccel, "has_encoder", lambda name: True)
    cfg = _cfg({"gpu": False})
    args = hwaccel.video_encode_args(cfg)
    assert "libx264" in args
    assert "-crf" in args


def test_cpu_fallback_when_nvenc_unavailable(monkeypatch):
    monkeypatch.setattr(hwaccel, "has_encoder", lambda name: False)
    cfg = _cfg({"gpu": True, "encoder": "nvenc"})
    args = hwaccel.video_encode_args(cfg)
    assert "libx264" in args


def test_decode_args_present_when_cuda_available(monkeypatch):
    monkeypatch.setattr(hwaccel, "has_hwaccel", lambda name: True)
    cfg = _cfg({"gpu": True, "decode": True})
    assert hwaccel.decode_args(cfg) == ["-hwaccel", "cuda"]


def test_decode_args_empty_when_disabled(monkeypatch):
    monkeypatch.setattr(hwaccel, "has_hwaccel", lambda name: True)
    cfg = _cfg({"gpu": True, "decode": False})
    assert hwaccel.decode_args(cfg) == []


def test_whisper_auto_picks_cuda_when_gpu_on():
    cfg = _cfg({"gpu": True, "whisper_device": "auto", "whisper_compute": "auto"})
    assert hwaccel.whisper_params(cfg) == ("cuda", "float16")


def test_whisper_auto_picks_cpu_when_gpu_off():
    cfg = _cfg({"gpu": False, "whisper_device": "auto", "whisper_compute": "auto"})
    assert hwaccel.whisper_params(cfg) == ("cpu", "int8")
