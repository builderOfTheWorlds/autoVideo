"""Build the final audio track: source clip audio mixed under the narration,
with an optional looping background music track.

The source audio (from the assembled base video) is optionally loudness-
normalized and ducked (lowered) so the AI narration sits clearly on top.
Background music is looped to fill the full video duration.
If source audio is disabled, the narration (+ optional music) becomes the track.
"""
from __future__ import annotations

import random
from pathlib import Path

from . import ffmpeg_utils
from .config import Config
from .logging_setup import get_logger

log = get_logger(__name__)

_MUSIC_EXTENSIONS = {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac"}


def select_music_track(cfg: Config) -> Path | None:
    """Return a music file to use, or None if music is disabled / not configured.

    If input_path is a folder, one file is chosen at random each run.
    If input_path is a file, that file is used directly.
    """
    music_cfg = cfg.music
    if not music_cfg.get("enabled", False):
        log.debug("select_music_track music disabled")
        return None

    raw_path = music_cfg.get("input_path")
    if not raw_path:
        log.warning("music.enabled is true but music.input_path is not set; skipping music")
        return None

    p = Path(raw_path)
    if not p.is_absolute():
        p = cfg.root / p

    if p.is_file():
        log.info("Music track: %s", p.name)
        return p

    if p.is_dir():
        candidates = [f for f in p.iterdir() if f.suffix.lower() in _MUSIC_EXTENSIONS]
        if not candidates:
            log.warning("No audio files found in music folder %s; skipping music", p)
            return None
        chosen = random.choice(candidates)
        log.info("Music track (random): %s", chosen.name)
        return chosen

    log.warning("music.input_path %s does not exist; skipping music", p)
    return None


def mix_audio(base_video: Path, narration: Path, cfg: Config, music: Path | None = None) -> Path:
    """Produce the final mixed audio track.

    Mixes source clip audio (ducked), TTS narration, and optional looping
    background music into a single AAC stream.

    Args:
        base_video: assembled video whose audio is the source track.
        narration: rendered TTS narration WAV.
        cfg: resolved configuration.
        music: optional music file; loops to fill the video duration.

    Returns:
        Path to the mixed audio file (AAC in an .m4a container).
    """
    audio = cfg.audio
    out_path = cfg.work_dir / "mixed_audio.m4a"
    log.trace("mix_audio keep_source=%s music=%s", audio.get("keep_source_audio", True), music)

    narration_gain = float(audio.get("narration_gain_db", 0))
    music_gain = float(audio.get("music_gain_db", -20))
    keep_source = audio.get("keep_source_audio", True)

    # --- narration only, no music ---
    if not keep_source and music is None:
        ffmpeg_utils.run(
            ["-i", str(narration),
             "-af", f"volume={narration_gain}dB",
             "-c:a", "aac", "-b:a", cfg.encode.get("audio_bitrate", "192k"),
             str(out_path)],
            desc="mix audio (narration only)",
        )
        log.info("Built narration-only audio -> %s", out_path.name)
        return out_path

    # --- narration + music (no source clip audio) ---
    if not keep_source and music is not None:
        filter_complex = (
            f"[0:a]volume={narration_gain}dB[nar];"
            f"[1:a]volume={music_gain}dB[mus];"
            f"[nar][mus]amix=inputs=2:duration=first:dropout_transition=0[out]"
        )
        ffmpeg_utils.run(
            ["-i", str(narration),
             "-stream_loop", "-1", "-i", str(music),
             "-filter_complex", filter_complex, "-map", "[out]",
             "-c:a", "aac", "-b:a", cfg.encode.get("audio_bitrate", "192k"),
             str(out_path)],
            desc="mix audio (narration + music)",
        )
        log.info("Mixed narration+music(%.0fdB) -> %s", music_gain, out_path.name)
        return out_path

    # --- source clip audio + narration ---
    duck_db = float(audio.get("source_duck_db", -18))
    normalize = audio.get("normalize_source", True)

    src_chain = "[0:a]"
    if normalize:
        src_chain += "loudnorm=I=-23:LRA=7:tp=-2,"
    src_chain += f"volume={duck_db}dB[src]"

    if music is None:
        filter_complex = (
            f"{src_chain};"
            f"[1:a]volume={narration_gain}dB[nar];"
            f"[src][nar]amix=inputs=2:duration=longest:dropout_transition=0[out]"
        )
        ffmpeg_utils.run(
            ["-i", str(base_video), "-i", str(narration),
             "-filter_complex", filter_complex, "-map", "[out]",
             "-c:a", "aac", "-b:a", cfg.encode.get("audio_bitrate", "192k"),
             str(out_path)],
            desc="mix audio (source + narration)",
        )
        log.info("Mixed source(ducked %.0fdB)+narration -> %s", duck_db, out_path.name)
        return out_path

    # --- source clip audio + narration + music ---
    filter_complex = (
        f"{src_chain};"
        f"[1:a]volume={narration_gain}dB[nar];"
        f"[2:a]volume={music_gain}dB[mus];"
        f"[src][nar][mus]amix=inputs=3:duration=first:dropout_transition=0[out]"
    )
    ffmpeg_utils.run(
        ["-i", str(base_video), "-i", str(narration),
         "-stream_loop", "-1", "-i", str(music),
         "-filter_complex", filter_complex, "-map", "[out]",
         "-c:a", "aac", "-b:a", cfg.encode.get("audio_bitrate", "192k"),
         str(out_path)],
        desc="mix audio (source + narration + music)",
    )
    log.info(
        "Mixed source(ducked %.0fdB)+narration+music(%.0fdB) -> %s",
        duck_db, music_gain, out_path.name,
    )
    return out_path
