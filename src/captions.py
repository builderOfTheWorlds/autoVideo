"""Generate burned-in captions synced to the narration audio.

Word-level timing comes from faster-whisper run over the rendered narration,
which keeps captions accurate regardless of which TTS engine produced the
audio. Two visual styles are supported:

* ``tiktok``   — one word at a time, big and centered, pops as spoken.
* ``subtitle`` — a few words per line, swapping like normal subtitles.

Output is an Advanced SubStation Alpha (.ass) file that ffmpeg burns in.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import hwaccel
from .config import Config
from .logging_setup import get_logger

log = get_logger(__name__)


@dataclass
class Word:
    """A single timed word."""

    text: str
    start: float
    end: float


# --- Timing via Whisper ---------------------------------------------------

def _transcribe_words(audio_path: Path, model_name: str,
                      device: str = "cpu", compute_type: str = "int8") -> list[Word]:
    """Run faster-whisper and return word-level timings.

    Tries ``device``/``compute_type`` first (e.g. CUDA float16) and falls back
    to CPU/int8 if the GPU runtime (cuBLAS/cuDNN) isn't available.
    """
    log.trace("_transcribe_words model=%s device=%s compute=%s audio=%s",
              model_name, device, compute_type, audio_path)
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "faster-whisper not installed (`pip install faster-whisper`)."
        ) from exc

    def _run(dev: str, compute: str) -> list[Word]:
        mdl = WhisperModel(model_name, device=dev, compute_type=compute)
        segs, _ = mdl.transcribe(str(audio_path), word_timestamps=True)
        result: list[Word] = []
        for seg in segs:
            for w in (seg.words or []):
                t = w.word.strip()
                if t:
                    result.append(Word(text=t, start=float(w.start), end=float(w.end)))
        return result

    # CUDA libs may be absent or fail during inference (not just model load),
    # so wrap the entire load+transcribe in one try and fall back to CPU.
    try:
        words = _run(device, compute_type)
    except Exception as exc:
        if device != "cpu":
            log.warning("Whisper on %s failed (%s); falling back to CPU", device, exc)
            words = _run("cpu", "int8")
        else:
            raise

    log.info("Whisper produced %d timed word(s)", len(words))
    return words


# --- ASS generation -------------------------------------------------------

def _fmt_time(seconds: float) -> str:
    """Format seconds as ASS time H:MM:SS.cc."""
    if seconds < 0:
        seconds = 0.0
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    cs = int(round((seconds - int(seconds)) * 100))
    if cs == 100:
        cs = 0
        s += 1
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _alignment(position: str) -> int:
    """ASS \\an alignment code for a vertical position (centered horizontally)."""
    return {"bottom": 2, "center": 5, "top": 8}.get(position, 5)


def _to_ass_color(color: str) -> str:
    """Convert a CSS #RRGGBB hex color to ASS &H00BBGGRR format.

    Pass-through if already in ASS format (&H...) or unrecognized.
    """
    if not color or color.startswith("&H"):
        return color
    hex_color = color.lstrip("#")
    if len(hex_color) == 6:
        r, g, b = hex_color[0:2], hex_color[2:4], hex_color[4:6]
        return f"&H00{b}{g}{r}".upper()
    return color


def _style_line(cfg_caps: dict[str, Any]) -> str:
    """Build the ASS [V4+ Styles] Style line from config."""
    return (
        "Style: Default,{font},{size},{primary},&H000000FF,{outline_col},"
        "&H64000000,1,0,0,0,100,100,0,0,1,{outline},1,{align},40,40,60,1"
    ).format(
        font=cfg_caps.get("font", "Arial"),
        size=int(cfg_caps.get("font_size", 96)),
        primary=_to_ass_color(cfg_caps.get("primary_color", "&H00FFFFFF")),
        outline_col="&H00000000",
        outline=int(cfg_caps.get("outline", 4)),
        align=_alignment(cfg_caps.get("position", "center")),
    )


def _header(width: int, height: int, cfg_caps: dict[str, Any]) -> str:
    return (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\nPlayResY: {height}\n"
        "WrapStyle: 2\n\n"
        "[V4+ Styles]\n"
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,"
        "OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,"
        "ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,"
        "MarginL,MarginR,MarginV,Encoding\n"
        f"{_style_line(cfg_caps)}\n\n"
        "[Events]\n"
        "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n"
    )


def _dialogue(start: float, end: float, text: str, highlight: str | None) -> str:
    """One ASS Dialogue line; optionally color the whole text as highlight."""
    payload = text.replace("\n", " ")
    if highlight:
        payload = f"{{\\c{highlight}}}{payload}"
    return f"Dialogue: 0,{_fmt_time(start)},{_fmt_time(end)},Default,,0,0,0,,{payload}\n"


def _tiktok_events(words: list[Word], highlight: str | None) -> list[str]:
    """One word on screen at a time (pop style)."""
    lines = []
    for i, w in enumerate(words):
        # Hold each word until the next begins to avoid flicker gaps.
        end = words[i + 1].start if i + 1 < len(words) else w.end
        lines.append(_dialogue(w.start, max(end, w.end), w.text, highlight))
    return lines


def _subtitle_events(words: list[Word], per_line: int = 5) -> list[str]:
    """Group words into short lines, subtitle-style."""
    lines = []
    for i in range(0, len(words), per_line):
        chunk = words[i:i + per_line]
        text = " ".join(w.text for w in chunk)
        lines.append(_dialogue(chunk[0].start, chunk[-1].end, text, None))
    return lines


def transcribe_words(audio_path: Path, cfg: Config) -> list[Word]:
    """Run Whisper on narration audio and return word-level timings.

    Returns an empty list if captions are disabled or no words are found.

    Args:
        audio_path: rendered narration WAV.
        cfg: resolved configuration.
    """
    caps = cfg.captions
    if not caps.get("enabled", True):
        log.info("Captions disabled; skipping transcription")
        return []
    log.trace("transcribe_words audio=%s", audio_path)
    device, compute = hwaccel.whisper_params(cfg)
    words = _transcribe_words(
        audio_path, caps.get("whisper_model", "base"), device, compute
    )
    if not words:
        log.warning("No words transcribed from %s", audio_path.name)
    return words


def captions_from_words(
    words: list[Word],
    cfg: Config,
    out_path: Path,
    start_time: float = 0.0,
    end_time: float | None = None,
) -> Path | None:
    """Write an .ass caption file from pre-computed word timings.

    Filters words to the [start_time, end_time) window and shifts timestamps
    to be segment-relative (starting at 0). This lets the same Whisper pass
    serve all segments without re-running transcription.

    Args:
        words: full-audio word timings from :func:`transcribe_words`.
        cfg: resolved configuration.
        out_path: destination .ass file.
        start_time: segment start in seconds (inclusive).
        end_time: segment end in seconds (exclusive); None = no upper bound.

    Returns:
        Path to the .ass file, or None if captions are disabled or no words
        fall within the time window.
    """
    caps = cfg.captions
    if not caps.get("enabled", True) or not words:
        return None

    subset = [
        Word(w.text, w.start - start_time, w.end - start_time)
        for w in words
        if w.start >= start_time and (end_time is None or w.start < end_time)
    ]
    if not subset:
        log.warning(
            "No words in segment %.1f-%.1fs; skipping captions", start_time, end_time
        )
        return None

    style = caps.get("style", "tiktok")
    if style == "tiktok":
        events = _tiktok_events(subset, _to_ass_color(caps.get("highlight_color", "")))
    elif style == "subtitle":
        events = _subtitle_events(subset)
    else:
        raise ValueError(f"Unknown caption style '{style}'. Use tiktok|subtitle.")

    out_path.write_text(
        _header(cfg.width, cfg.height, caps) + "".join(events), encoding="utf-8"
    )
    log.info("Wrote %d caption event(s) (%s) -> %s", len(events), style, out_path.name)
    return out_path


def generate_captions(narration_audio: Path, cfg: Config) -> Path | None:
    """Generate an .ass caption file synced to the narration.

    Single-story convenience wrapper around :func:`transcribe_words` +
    :func:`captions_from_words`. For segmented stories call those two functions
    directly so Whisper only runs once across all segments.

    Args:
        narration_audio: the rendered narration WAV.
        cfg: resolved configuration.

    Returns:
        Path to the .ass file, or None if captions are disabled or no words
        were transcribed.
    """
    words = transcribe_words(narration_audio, cfg)
    if not words:
        return None
    return captions_from_words(words, cfg, cfg.work_dir / "captions.ass")
