"""autoVideo — entry point / orchestration.

Reads source videos and story scripts, narrates each story with TTS, cuts and
assembles clips to cover the narration, burns in synced captions, mixes audio,
and writes web-friendly MP4(s) to the output directory.

Usage:
    python src/main.py [--config config/config.yaml] [--story stories/my_story.txt]
                       [--log-level INFO] [--name output.mp4]
"""
from __future__ import annotations

import argparse
import math
import random
import shutil
import sys
from datetime import datetime
from pathlib import Path

import yaml

from . import (
    assembler,
    audio_mixer,
    captions as captions_mod,
    clip_extractor,
    encoder,
    ffmpeg_utils,
    manifest as manifest_mod,
    uploader,
    video_scanner,
)
from .config import load_config, Config
from .deciders import order_clips, select_segments
from .logging_setup import add_file_handler, configure, get_logger, remove_handler
from .tts import synthesize

log = get_logger(__name__)

STORY_EXTENSIONS = {".txt", ".md"}


def _read_log_level_from_config(config_path: str | None) -> str | None:
    """Peek at config/config.yaml for logging.level without doing a full config load."""
    root = Path(__file__).resolve().parents[1]
    path = Path(config_path) if config_path else (root / "config" / "config.yaml")
    if not path.exists():
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = yaml.safe_load(fh) or {}
        return raw.get("logging", {}).get("level")
    except Exception:
        return None


def _list_stories(cfg: Config, explicit: str | None) -> list[Path]:
    """Return all story files to process in sorted order.

    If --story is given, only that file is returned. Otherwise every .txt/.md
    file in cfg.stories (file or directory) is returned.
    """
    if explicit:
        p = Path(explicit)
        if not p.exists():
            raise FileNotFoundError(f"Story file not found: {p}")
        return [p]
    if cfg.stories.is_file():
        log.info("Using story: %s", cfg.stories.name)
        return [cfg.stories]
    if cfg.stories.is_dir():
        candidates = sorted(
            p for p in cfg.stories.iterdir()
            if p.is_file() and p.suffix.lower() in STORY_EXTENSIONS
        )
        if not candidates:
            raise FileNotFoundError(
                f"No story files (.txt/.md) found in {cfg.stories}. "
                "Add one or pass --story."
            )
        log.info("Found %d story file(s) in %s", len(candidates), cfg.stories)
        return candidates
    raise FileNotFoundError(f"Stories path not found: {cfg.stories}")


def _plan_segments(
    words: list, total_duration: float, target_secs: float, min_secs: float
) -> list[tuple[float, float]]:
    """Split total_duration into time windows of ~target_secs aligned to word boundaries.

    Uses floor division so the last segment always absorbs the remainder rather
    than creating a new very-short clip. When words are available the internal
    boundaries snap to the nearest word end; otherwise exact time splits are used.

    The last segment is merged into the previous one if it would be shorter than
    min_secs (which defaults to 50% of target_secs in the caller).
    """
    n = max(1, math.floor(total_duration / target_secs))
    if n == 1:
        return [(0.0, total_duration)]

    boundaries = [0.0]
    for i in range(1, n):
        t = i * target_secs
        if words:
            best = min(words, key=lambda w, _t=t: abs(w.end - _t))
            boundaries.append(best.end)
        else:
            boundaries.append(t)
    boundaries.append(total_duration)

    # Merge the last segment into the previous if it's too short.
    if len(boundaries) > 2:
        last_dur = boundaries[-1] - boundaries[-2]
        if last_dur < min_secs:
            boundaries.pop(-2)
            log.info(
                "Last segment (%.1fs) < min (%.1fs); merged into previous",
                last_dur, min_secs,
            )

    return [(boundaries[i], boundaries[i + 1]) for i in range(len(boundaries) - 1)]


def _output_name(
    story_path: Path,
    stamp: str,
    out_name: str | None,
    seg_i: int,
    multi_seg: bool,
    single_story: bool,
) -> str:
    """Build the output filename for a single video."""
    part = f"_part{seg_i + 1:02d}" if multi_seg else ""
    if single_story:
        base = out_name.rsplit(".", 1)[0] if out_name else f"autovideo_{stamp}"
        return f"{base}{part}.mp4"
    return f"{story_path.stem}{part}_{stamp}.mp4"


def _top_level_subdir(video_path: Path, input_dirs: list[Path]) -> Path:
    """Return the immediate child of the matching input_dir that contains this video.

    For a video at input_dir/creator/Videos/clip.mp4 this returns input_dir/creator,
    so all videos under a creator folder are counted together regardless of nesting depth.
    Falls back to video_path.parent if the video doesn't sit under any known input_dir.
    """
    for input_dir in input_dirs:
        try:
            rel = video_path.relative_to(input_dir)
            if rel.parts:
                return input_dir / rel.parts[0]
        except ValueError:
            continue
    return video_path.parent


def _cap_videos_by_subdir(
    videos: list,
    max_per_subdir: int,
    input_dirs: list[Path],
) -> list:
    """Randomly sample up to max_per_subdir videos from each top-level subdirectory."""
    from collections import defaultdict
    by_bucket: dict = defaultdict(list)
    for v in videos:
        bucket = _top_level_subdir(v.path, input_dirs)
        by_bucket[bucket].append(v)

    result = []
    for bucket, vids in by_bucket.items():
        if len(vids) > max_per_subdir:
            sampled = random.sample(vids, max_per_subdir)
            log.info(
                "max_from_subdirectory=%d: capped '%s' from %d to %d videos",
                max_per_subdir, bucket.name, len(vids), max_per_subdir,
            )
        else:
            sampled = vids
        result.extend(sampled)
    return result


def _run_story(
    cfg: Config,
    videos: list,
    story_path: Path,
    story_dir: Path,
    stamp: str,
    out_name: str | None,
    single_story: bool,
) -> list[Path]:
    """Run the full pipeline for one story file. Returns output video path(s)."""
    log.info("--- Story: %s ---", story_path.name)

    story_text = story_path.read_text(encoding="utf-8").strip()
    if not story_text:
        raise RuntimeError(f"Story file is empty: {story_path}")

    # 1. Narration — synthesize the full story once
    narration = synthesize(story_text, cfg.work_dir / "narration.wav", cfg.tts)

    # 2. Word timings via Whisper — one pass, shared by captions and segmentation
    words = captions_mod.transcribe_words(narration.audio_path, cfg)

    # 3. Decide time segments
    seg_target = cfg.duration.get("segment_length_seconds")
    if seg_target:
        seg_target = float(seg_target)
        seg_min = float(cfg.duration.get("segment_min_seconds") or seg_target * 0.5)
        segments = _plan_segments(words, narration.duration, seg_target, seg_min)
        log.info(
            "Duration split: %.1fs story -> %d segment(s) of ~%.0fs",
            narration.duration, len(segments), seg_target,
        )
    else:
        segments = [(0.0, narration.duration)]

    # 4. Clip planning — base on full story duration so all segments have variety
    drives = cfg.duration.get("mode", "narration_drives") == "narration_drives"
    target_duration = narration.duration if drives else None
    clip_length = float(cfg.clips.get("clip_length_seconds", 6))

    specs = select_segments(
        videos,
        strategy=cfg.clips.get("segment_decider", "uniform"),
        clips_per_video=int(cfg.clips.get("clips_per_video", 2)),
        clip_length=clip_length,
        edge_padding=float(cfg.clips.get("edge_padding_seconds", 2.0)),
    )
    if not specs:
        raise RuntimeError("No clips could be selected (videos too short?).")

    if target_duration:
        needed = math.ceil(target_duration / clip_length)
        max_clips = max(needed * 2, 6)
        if len(specs) > max_clips:
            random.shuffle(specs)
            specs = specs[:max_clips]
            log.info(
                "Capped to %d clip(s) for %.0fs narration (%.1fs/clip)",
                max_clips, target_duration, clip_length,
            )

    specs = order_clips(specs, strategy=cfg.clips.get("order_decider", "source_alpha"))

    # 5. Extract clips once — all segments reuse the same extracted clips
    audio_by_path = {v.path: v.has_audio for v in videos}
    clip_paths = clip_extractor.extract_clips(specs, cfg, audio_by_path)

    # Select music once per story so all segments share the same track
    music_track = audio_mixer.select_music_track(cfg)

    # 6. Per-segment: audio slice + captions + assemble + mix + encode
    multi_seg = len(segments) > 1
    outputs: list[Path] = []

    for seg_i, (seg_start, seg_end) in enumerate(segments):
        seg_dur = seg_end - seg_start
        part_label = f"_part{seg_i + 1:02d}" if multi_seg else ""

        log.info(
            "Segment %d/%d: %.1fs - %.1fs (%.1fs)",
            seg_i + 1, len(segments), seg_start, seg_end, seg_dur,
        )

        # Extract audio slice for this segment (full WAV reused when there's only one)
        if multi_seg:
            seg_audio = cfg.work_dir / f"narration_seg{seg_i + 1:02d}.wav"
            ffmpeg_utils.extract_audio_segment(
                narration.audio_path, seg_audio, seg_start, seg_end
            )
        else:
            seg_audio = narration.audio_path

        # Caption file for this segment (time-shifted to segment-relative timestamps)
        caption_file = captions_mod.captions_from_words(
            words, cfg,
            out_path=cfg.work_dir / f"captions{part_label}.ass",
            start_time=seg_start,
            end_time=seg_end if multi_seg else None,
        )

        # Assemble clips to cover this segment's duration, mix audio, encode
        base_video = assembler.assemble(clip_paths, cfg, seg_dur)
        mixed = audio_mixer.mix_audio(base_video, seg_audio, cfg, music=music_track)
        name = _output_name(story_path, stamp, out_name, seg_i, multi_seg, single_story)
        final = encoder.encode_final(
            base_video, mixed, caption_file, cfg, seg_dur, name,
            out_dir=story_dir,
        )

        # Manifest
        repeats = assembler.plan_repeats(len(specs), clip_length, seg_dur)
        timeline = manifest_mod.build_timeline(specs, repeats, seg_dur)
        manifest_mod.write_manifest(
            story_dir, cfg, sources=videos, story_file=story_path,
            narration_duration=seg_dur, timeline=timeline,
            output_video=final,
            stem=f"manifest{part_label}" if multi_seg else "manifest",
        )

        if not cfg.save_base_video and base_video.exists():
            base_video.unlink()
            log.debug("Deleted base_video (save_base_video=false): %s", base_video)

        uploader.upload(final, cfg)
        log.info("Segment %d/%d done: %s", seg_i + 1, len(segments), final)
        outputs.append(final)

    return outputs


def run(config_path: str | None, story: str | None, out_name: str | None) -> list[Path]:
    """Run the full pipeline for all stories. Returns all output video paths."""
    cfg = load_config(config_path)
    cfg.ensure_dirs()

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    run_dir = cfg.output_dir / f"run_{stamp}"
    run_dir.mkdir(parents=True, exist_ok=True)
    log_handler = add_file_handler(run_dir / "run.log")

    # Snapshot the config used for this run for historical tracking
    root = Path(__file__).resolve().parents[1]
    src_config = Path(config_path) if config_path else root / "config" / "config.yaml"
    if src_config.exists():
        shutil.copy2(src_config, run_dir / "config.yaml")

    log.info("=== autoVideo pipeline starting ===")
    log.info("Run folder: %s", run_dir)
    ffmpeg_utils.check_tools()

    try:
        videos = video_scanner.scan_videos(cfg.input_dirs)
        if not videos:
            raise RuntimeError(
                f"No usable videos in {cfg.input_dirs}. Add some and retry."
            )

        max_per_subdir = cfg.clips.get("max_from_subdirectory")
        if max_per_subdir is not None:
            videos = _cap_videos_by_subdir(videos, int(max_per_subdir), cfg.input_dirs)

        stories = _list_stories(cfg, story)
        single_story = len(stories) == 1

        # Save original dirs to restore after each story
        orig_work_dir = cfg.work_dir
        orig_clips_dir = cfg.clips_dir

        all_outputs: list[Path] = []
        for story_path in stories:
            # Single-story: outputs land in run_dir itself (existing behaviour).
            # Multi-story: each story gets its own subfolder.
            if single_story:
                story_dir = run_dir
            else:
                story_dir = run_dir / story_path.stem
                story_dir.mkdir(parents=True, exist_ok=True)

            cfg.work_dir = story_dir / "work"
            cfg.clips_dir = story_dir / "clips"
            cfg.work_dir.mkdir(parents=True, exist_ok=True)
            cfg.clips_dir.mkdir(parents=True, exist_ok=True)

            try:
                outputs = _run_story(
                    cfg, videos, story_path, story_dir,
                    stamp, out_name, single_story,
                )
                all_outputs.extend(outputs)
            except Exception as exc:
                log.error(
                    "Story '%s' failed: %s", story_path.name, exc, exc_info=True
                )
                if single_story:
                    raise  # propagate when there's only one story
                # For batch runs, log the failure and continue with remaining stories

        cfg.work_dir = orig_work_dir
        cfg.clips_dir = orig_clips_dir

        log.info("=== Done: %d video(s) produced ===", len(all_outputs))
        return all_outputs
    finally:
        remove_handler(log_handler)


def _run_remix(run_dir: Path, config_path: str | None, out_name: str | None) -> Path:
    """Re-mix and re-encode a previous run using current audio level config.

    Reuses base_video.mp4, narration.wav, and captions.ass from the run's work/
    directory — skipping TTS, clip extraction, assembly, and caption generation.
    Only mix_audio and encode_final are re-executed.

    Args:
        run_dir: path to an existing output/run_<timestamp>/ directory.
        config_path: optional path to a config.yaml (defaults to project config).
        out_name: optional output filename; defaults to remix_<timestamp>.mp4.

    Returns:
        Path to the new remix video.

    Raises:
        FileNotFoundError: if the run dir is missing required work files.
        RuntimeError: if the run has multiple segments (not yet supported).
    """
    if not run_dir.is_dir():
        raise FileNotFoundError(f"Run directory not found: {run_dir}")

    work_dir = run_dir / "work"
    if not work_dir.is_dir():
        raise FileNotFoundError(
            f"No work/ directory found in {run_dir}. "
            "The run may not have completed successfully."
        )

    base_video = work_dir / "base_video.mp4"
    narration = work_dir / "narration.wav"
    captions = work_dir / "captions.ass"

    if not base_video.exists():
        raise FileNotFoundError(f"base_video.mp4 not found in {work_dir}")
    if not narration.exists():
        raise FileNotFoundError(f"narration.wav not found in {work_dir}")

    # Detect multi-segment runs (base_video.mp4 is overwritten each segment, so
    # only the last segment's video is still on disk — unsupported for now).
    seg_files = sorted(work_dir.glob("narration_seg*.wav"))
    if seg_files:
        raise RuntimeError(
            f"Remix does not yet support multi-segment runs "
            f"({len(seg_files)} segments found in {work_dir}). "
            "Re-run the full pipeline instead."
        )

    cfg = load_config(config_path)
    cfg.work_dir = work_dir  # write new mixed_audio.m4a back into the same work dir

    duration = ffmpeg_utils.get_duration(narration)
    log.info(
        "Remixing run %s (duration=%.2fs, base_video=%s, narration=%s)",
        run_dir.name, duration, base_video.name, narration.name,
    )

    music_track = audio_mixer.select_music_track(cfg)
    mixed = audio_mixer.mix_audio(base_video, narration, cfg, music=music_track)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    name = out_name or f"remix_{stamp}.mp4"

    root = Path(__file__).resolve().parents[1]
    src_config = Path(config_path) if config_path else root / "config" / "config.yaml"
    if src_config.exists():
        shutil.copy2(src_config, run_dir / f"config_remix_{stamp}.yaml")
    caption_path = captions if captions.exists() else None
    final = encoder.encode_final(base_video, mixed, caption_path, cfg, duration, name, out_dir=run_dir)

    log.info("Remix done -> %s", final)
    return final


def _run_scan(config_path: str | None) -> int:
    """Scan input dirs, update the cache, and print a summary. No pipeline."""
    cfg = load_config(config_path)
    videos = video_scanner.scan_videos(cfg.input_dirs)
    if not videos:
        print("No usable videos found.")
        return 1
    print(f"\n{len(videos)} usable video(s) found and cached:\n")
    for v in videos:
        print(f"  {v.name:<40s}  {v.duration:7.1f}s  {v.width}x{v.height}  {v.fps:.2f}fps  audio={v.has_audio}")
    print()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="autoVideo pipeline")
    parser.add_argument("--config", default=None, help="Path to config.yaml")
    parser.add_argument("--story", default=None, help="Path to story .txt/.md")
    parser.add_argument("--name", default=None, help="Output filename")
    parser.add_argument("--log-level", default=None,
                        help="TRACE|DEBUG|INFO|WARN|ERROR (overrides config logging.level)")
    parser.add_argument("--scan", action="store_true",
                        help="Scan input dir and update the video cache, then exit")
    parser.add_argument(
        "--remix", default=None, metavar="RUN_DIR",
        help=(
            "Path to an existing output/run_<timestamp>/ directory. "
            "Skips TTS/clip/caption steps and re-runs only audio mixing + encoding "
            "with current config.yaml audio levels. Saves as remix_<timestamp>.mp4 "
            "in the same run folder."
        ),
    )
    args = parser.parse_args(argv)

    level = args.log_level or _read_log_level_from_config(args.config) or "INFO"
    configure(level)

    if args.scan:
        try:
            return _run_scan(args.config)
        except Exception as exc:
            log.error("Scan failed: %s", exc, exc_info=True)
            return 1

    if args.remix:
        try:
            ffmpeg_utils.check_tools()
            _run_remix(Path(args.remix), args.config, args.name)
            return 0
        except Exception as exc:
            log.error("Remix failed: %s", exc, exc_info=True)
            return 1

    try:
        run(args.config, args.story, args.name)
        return 0
    except Exception as exc:
        log.error("Pipeline failed: %s", exc, exc_info=True)
        return 1


if __name__ == "__main__":
    sys.exit(main())
