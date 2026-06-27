# autoVideo

Automated short-video pipeline. Drop a set of source videos in a folder, write
a short story, and autoVideo will: narrate the story with an AI voice, cut clips
from your videos and stitch them together to cover the narration, burn in
TikTok-style synced captions, mix the audio, and export a web-friendly MP4.

## Summary

autoVideo turns a written story plus a pile of stock/source clips into a
finished narrated video with on-screen text — no manual editing. It exists to
make repeatable, hands-off video production possible from a directory of raw
footage and a text file. It's for creators who want to batch-produce narrated
montage/story videos.

The pipeline:

```
source videos ─┐
               ├─► pick clip windows ─► extract+normalize ─► order ─► concat ─┐
story text ─┐  │                                                              │
            ├──┴─► AI narration (TTS) ─► Whisper timing ─► captions ──────────┤
            │                                                                 ▼
            └────────────────────────► mix audio (source ducked + voice) ─► encode ─► output MP4
```

## Prerequisites

- **Python 3.11+**
- **ffmpeg + ffprobe** on your PATH:
  ```powershell
  winget install --id Gyan.FFmpeg -e
  ```
  (Restart your terminal afterward so PATH refreshes; verify with `ffmpeg -version`.)
- **A TTS voice.** Default engine is [Piper](https://github.com/rhasspy/piper)
  (local, free). Download a voice `.onnx` from
  [piper-voices](https://huggingface.co/rhasspy/piper-voices) and set its path
  in `config/config.yaml` (`tts.model`). Cloud engines (OpenAI, ElevenLabs) are also
  supported — see Configuration.

## Installation

```powershell
# from the project root
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

> The ML dependencies (`faster-whisper`, `piper-tts`) are imported lazily, so the
> code runs even before they're installed — but you need them for an actual run.

## Usage

1. Put source videos in `input/` (any mix of `.mp4`, `.mov`, `.mkv`, ...).
2. Put a story in `stories/` as a `.txt` or `.md` file (or pass `--story`).
3. Run:
   ```powershell
   python src/main.py
   ```
4. Each run creates a **timestamped folder** `output/run_<YYYYMMDD_HHMMSS>/` containing:
   - the finished video (`autovideo_<timestamp>.mp4`)
   - `manifest.json` / `manifest.txt` — which source clip was used, its in/out
     time within the source, and where it lands on the final timeline
   - `run.log` — the full log for that run

On Windows you can also use the launcher, which sets up ffmpeg/venv and downloads
the voice model automatically:

```powershell
.\scripts\run.ps1 -Install                       # first run: deps + voice model
.\scripts\run.ps1 -Story stories\sample.txt      # subsequent runs
```

Options:

```powershell
python src/main.py --story stories/dragon.txt --name dragon.mp4 --log-level DEBUG
python src/main.py --config config/config.yaml
```

### Re-mixing audio without re-processing

Tweak `audio.source_duck_db`, `audio.narration_gain_db`, or `audio.music_gain_db` in
`config/config.yaml`, then point `--remix` at an existing run folder:

```powershell
# Via the launcher script (recommended) — edit $RunDir inside the file first
.\scripts\remix.ps1

# Or directly
python src/main.py --remix output\run_20260626_121840
```

This skips TTS, clip extraction, assembly, and caption generation entirely — only
`mix_audio` and `encode_final` run. The result is saved as `remix_<timestamp>.mp4`
inside the same run folder, so the original is preserved.

> **Limitation — multi-segment runs:** When `segment_length_seconds` is enabled,
> the pipeline produces multiple shorter videos from one story. During that process,
> each segment overwrites the same `work/base_video.mp4` on disk, so by the time
> the run finishes only the *last* segment's assembled video survives. Remixing
> earlier segments is therefore not possible without re-running the full pipeline.
> Single-segment runs (the default) are fully supported.

## Configuration

All behavior is controlled by `config/config.yaml`. Key settings:

| Section | Setting | What it does |
|---|---|---|
| `target` | `orientation` | `landscape` (1920×1080), `vertical` (1080×1920), or `custom` |
| `clips` | `segment_decider` | how clip windows are chosen: `uniform` (default), `random` |
| `clips` | `order_decider` | clip order: `source_alpha` (default), `random`, `interleave` |
| `clips` | `clip_length_seconds` / `clips_per_video` | clip size and how many per source |
| `duration` | `mode` | `narration_drives` (default): video length follows the voice |
| `tts` | `engine` | `piper` (default, local), `openai`, `elevenlabs` |
| `tts` | `model` | path to the Piper voice `.onnx` (required for Piper) |
| `tts` | `voice` | OpenAI: `alloy` `echo` `fable` `onyx` `nova` `shimmer`; ElevenLabs: voice ID |
| `tts` | `tts_model` | OpenAI model tier: `tts-1` (default, fast) or `tts-1-hd` (higher quality) |
| `captions` | `style` | `tiktok` (word-by-word) or `subtitle` (line-by-line) |
| `captions` | `whisper_model` | `tiny`..`large-v3` (timing accuracy vs speed) |
| `audio` | `source_duck_db` | how much to lower source audio under the narration |
| `encode` | `crf` / `preset` | output quality vs file size / speed (CPU `libx264`) |
| `acceleration` | `gpu` | master switch for NVIDIA GPU offload |
| `acceleration` | `encoder` | `nvenc` (GPU) or `cpu` (libx264) |
| `acceleration` | `decode` | NVDEC GPU decoding of source videos |
| `acceleration` | `whisper_device` | `auto`/`cuda`/`cpu` for caption timing |
| `upload` | `enabled` | `false` for POC (local-only) |

### GPU acceleration (NVIDIA)

With `acceleration.gpu: true` (default), video **encoding uses NVENC** and
**decoding uses NVDEC** on the GPU — a large speedup over CPU `libx264`, and it
needs nothing beyond your NVIDIA driver. Every setting falls back to CPU
automatically if the GPU or a feature isn't available.

**Whisper on GPU** (caption timing) additionally needs the CUDA runtime libs:

```powershell
pip install nvidia-cublas-cu12 nvidia-cudnn-cu12
```

Without them, `whisper_device: auto` tries CUDA, logs a warning, and falls back
to CPU — so it still works, just slower. NVENC/NVDEC do **not** need these libs.

Cloud TTS keys: set `tts.api_key` in config or the `OPENAI_API_KEY` /
`ELEVEN_API_KEY` environment variable.

## Project Structure

```
autoVideo/
├── config/
│   └── config.yaml         # all settings
├── requirements.txt
├── input/                  # ← put source videos here
├── stories/                # ← put story scripts here
├── output/                 # ← finished videos appear here
├── clips/ , work/          # temp working files
├── scripts/
│   ├── run.ps1             # launcher (sets up venv, ffmpeg, voice model)
│   ├── remix.ps1           # re-mix audio of a previous run
│   └── scan.ps1            # scan input dir and update video cache
├── src/
│   ├── main.py             # orchestration entry point
│   ├── config.py           # load + resolve config
│   ├── logging_setup.py    # logging
│   ├── ffmpeg_utils.py     # ffmpeg/ffprobe wrappers
│   ├── video_scanner.py    # scan + probe source videos
│   ├── deciders/           # clip-selection strategies
│   │   ├── segment_decider.py   # WHERE to cut (uniform/random/...)
│   │   └── order_decider.py     # WHAT ORDER (source_alpha/...)
│   ├── clip_extractor.py   # extract + normalize clips
│   ├── assembler.py        # concat + loop to narration length
│   ├── tts/narrator.py     # pluggable TTS (piper/openai/elevenlabs)
│   ├── captions.py         # Whisper timing + .ass captions
│   ├── audio_mixer.py      # source ducking + narration mix
│   ├── encoder.py          # burn captions + final web MP4
│   └── uploader.py         # upload (local-only for POC)
└── docs/                   # detailed module docs
```

See `docs/` for module-level documentation.
