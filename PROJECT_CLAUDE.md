# Project-Specific Instructions — autoVideo

This complements the shared `CLAUDE.md`. Read both.

## What this project is

A hands-off pipeline that turns **a directory of source videos + a written
story** into a **narrated, captioned, web-friendly MP4**. POC scope is the full
pipeline (clips → TTS → captions → mix → encode) saving locally; upload is
stubbed for a later phase.

## Architecture (orchestration in `main.py`, logic in `src/`)

Pipeline order (see `main.py:run`):
1. `video_scanner` — scan/probe `input/`
2. `tts.narrator` — narrate the story; **narration length is the master duration**
3. `captions` — faster-whisper word timing → `.ass` (TikTok word-by-word default)
4. `deciders.segment_decider` → `deciders.order_decider` — plan clips
5. `clip_extractor` — extract + **normalize every clip** to the target format
6. `assembler` — concat (fast demuxer) + **loop to cover the narration**
7. `audio_mixer` — source audio loudnorm + ducked under the narration
8. `encoder` — burn captions, mux audio, trim to narration, faststart MP4
9. `uploader` — local-only for now

## Key design decisions (locked with the user)

- **Duration:** narration-driven — clips loop/extend to cover the full voice.
- **Orientation:** configurable; **landscape** default.
- **Source audio:** kept, loudness-normalized, **ducked** under narration.
- **Normalization:** every clip re-encoded to identical res/fps/codec so concat
  is glitch-free (this is the #1 thing that breaks naive pipelines).
- **Deciders are pluggable** by name in config. POC: `uniform` segments,
  `source_alpha` order. Stubs exist for `scene`/`motion`/`manifest`.
- **TTS is pluggable, local-first** (Piper default; OpenAI/ElevenLabs optional).
- **Captions:** Whisper-timed (engine-agnostic), **TikTok word-by-word** style;
  `subtitle` style also available. Switching style is a `captions.py` change,
  not new infrastructure.

## Conventions specific to this repo

- **All ffmpeg/ffprobe calls go through `src/ffmpeg_utils.py`.** Don't shell out
  to ffmpeg elsewhere.
- **Heavy ML imports (`faster_whisper`, TTS engines) are lazy** — imported
  inside functions, not at module top — so the pipeline imports and unit-tests
  without them installed. Keep it that way.
- Windows subtitle paths must be escaped for ffmpeg filters
  (see `encoder._escape_subtitle_path`).
- Temp artifacts go in `work/` and `clips/`; finished videos in `output/`.

## How to add a new decider

Add a function to `_STRATEGIES` in `segment_decider.py` (or `order_decider.py`)
matching the existing signature. No other changes needed — it's selectable from
`config.yaml` immediately.

## Status / next steps

- Core pipeline implemented and import-validated.
- **Pending:** ffmpeg install (user, admin), TTS voice model, end-to-end run
  with real videos + story, then unit tests for deciders/config.
