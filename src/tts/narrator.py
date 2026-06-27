"""Text-to-speech narration with a pluggable, local-first backend.

Each backend implements ``_BackendFn`` (text, out_wav, cfg) -> None and writes
a WAV file. The default is Piper (local, free). Cloud backends are optional.

Word-level timing is intentionally NOT produced here — caption timing is
derived later from the rendered audio (see ``captions.py``), which keeps this
module engine-agnostic.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .. import ffmpeg_utils
from ..logging_setup import get_logger

log = get_logger(__name__)

_BackendFn = Callable[[str, Path, dict[str, Any]], None]


@dataclass
class Narration:
    """Result of synthesizing narration audio."""

    audio_path: Path
    duration: float  # seconds


# --- Backends -------------------------------------------------------------

def _piper(text: str, out_wav: Path, tts_cfg: dict[str, Any]) -> None:
    """Synthesize with Piper (local). Requires the `piper` CLI + a voice model.

    Config keys: ``model`` (path to .onnx voice). Download voices from
    https://huggingface.co/rhasspy/piper-voices .
    """
    log.trace("_piper -> %s", out_wav)
    # Prefer piper from the same venv as this Python, fall back to PATH.
    venv_piper = Path(sys.executable).parent / "piper.exe"
    piper_exe = str(venv_piper) if venv_piper.exists() else shutil.which("piper")
    if piper_exe is None:
        raise RuntimeError(
            "piper CLI not found. Install with `pip install piper-tts` and "
            "download a voice model, then set tts.model in config.yaml."
        )
    model = tts_cfg.get("model")
    if not model or not Path(model).exists():
        raise RuntimeError(
            "Piper voice model not found. Set tts.model to a .onnx voice file. "
            "Voices: https://huggingface.co/rhasspy/piper-voices"
        )
    # stdout goes to DEVNULL — piper writes audio to --output_file, not stdout,
    # but it does print progress lines there; capturing them causes a Windows
    # pipe deadlock when the buffer fills and piper is still running.
    proc = subprocess.run(
        [piper_exe, "--model", str(model), "--output_file", str(out_wav)],
        input=text,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        timeout=300,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"piper failed (exit {proc.returncode}): {proc.stderr.strip()}")


_OPENAI_VOICES = {"alloy", "echo", "fable", "onyx", "nova", "shimmer"}
_OPENAI_TTS_MODELS = {"tts-1", "tts-1-hd"}


def _openai(text: str, out_wav: Path, tts_cfg: dict[str, Any]) -> None:
    """Synthesize with OpenAI TTS (cloud). Requires OPENAI_API_KEY or tts.api_key.

    Config keys:
        voice: alloy (default) | echo | fable | onyx | nova | shimmer
        tts_model: tts-1 (default, lower latency) | tts-1-hd (higher quality)
    """
    log.trace("_openai -> %s", out_wav)
    try:
        from openai import OpenAI  # type: ignore
    except ImportError as exc:
        raise RuntimeError("openai package not installed (`pip install openai`).") from exc
    key = tts_cfg.get("api_key") or os.environ.get("OPENAI_API_KEY")
    if not key:
        raise RuntimeError("OpenAI API key missing (tts.api_key or OPENAI_API_KEY).")
    client = OpenAI(api_key=key)

    voice = tts_cfg.get("voice") or "alloy"
    if voice not in _OPENAI_VOICES:
        raise ValueError(
            f"Unknown OpenAI voice '{voice}'. Options: {sorted(_OPENAI_VOICES)}"
        )

    tts_model = tts_cfg.get("tts_model") or "tts-1"
    if tts_model not in _OPENAI_TTS_MODELS:
        raise ValueError(
            f"Unknown OpenAI TTS model '{tts_model}'. Options: {sorted(_OPENAI_TTS_MODELS)}"
        )

    log.debug("openai TTS model=%s voice=%s", tts_model, voice)
    resp = client.audio.speech.create(model=tts_model, voice=voice, input=text,
                                      response_format="wav")
    resp.stream_to_file(str(out_wav))


def _elevenlabs(text: str, out_wav: Path, tts_cfg: dict[str, Any]) -> None:
    """Synthesize with ElevenLabs (cloud). Requires ELEVEN_API_KEY or tts.api_key."""
    log.trace("_elevenlabs -> %s", out_wav)
    try:
        from elevenlabs.client import ElevenLabs  # type: ignore
    except ImportError as exc:
        raise RuntimeError("elevenlabs package not installed.") from exc
    key = tts_cfg.get("api_key") or os.environ.get("ELEVEN_API_KEY")
    if not key:
        raise RuntimeError("ElevenLabs API key missing (tts.api_key or ELEVEN_API_KEY).")
    client = ElevenLabs(api_key=key)
    voice = tts_cfg.get("voice") or "Rachel"
    audio = client.text_to_speech.convert(
        voice_id=voice, text=text, output_format="pcm_24000",
    )
    tmp = out_wav.with_suffix(".pcm")
    with open(tmp, "wb") as fh:
        for chunk in audio:
            fh.write(chunk)
    # Wrap raw PCM into a WAV container.
    ffmpeg_utils.run(
        ["-f", "s16le", "-ar", "24000", "-ac", "1", "-i", str(tmp), str(out_wav)],
        desc="elevenlabs pcm->wav",
    )
    tmp.unlink(missing_ok=True)


_BACKENDS: dict[str, _BackendFn] = {
    "piper": _piper,
    "kokoro": _piper,        # placeholder: route to piper until kokoro is wired
    "openai": _openai,
    "elevenlabs": _elevenlabs,
}


# --- Public API -----------------------------------------------------------

def synthesize(text: str, out_wav: Path, tts_cfg: dict[str, Any]) -> Narration:
    """Render ``text`` to a WAV file using the configured TTS engine.

    Args:
        text: the story text to narrate.
        out_wav: destination WAV path.
        tts_cfg: the ``tts`` section of the config (``engine``, ``voice``, ...).

    Returns:
        A :class:`Narration` with the audio path and its duration.

    Raises:
        ValueError: if the engine name is unknown.
        RuntimeError: if the backend fails or is misconfigured.
    """
    engine = tts_cfg.get("engine", "piper")
    log.trace("synthesize engine=%s chars=%d", engine, len(text))
    if engine not in _BACKENDS:
        raise ValueError(f"Unknown TTS engine '{engine}'. Options: {sorted(_BACKENDS)}")
    if not text.strip():
        raise ValueError("Narration text is empty.")

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    _BACKENDS[engine](text, out_wav, tts_cfg)
    if not out_wav.exists():
        raise RuntimeError(f"TTS backend '{engine}' produced no output.")

    duration = ffmpeg_utils.get_duration(out_wav)
    log.info("Synthesized narration (%s): %.1fs -> %s", engine, duration, out_wav.name)
    return Narration(audio_path=out_wav, duration=duration)
