# Skywalker 4K Clone Engine

Reusable, data-only pipeline to clone any reference YouTube Short shot-for-shot from raw movie files in 4K (2160x2160 @ reference fps) with the fixed Skywalker glass-blur template, Whisper word-level lip-synced subtitles, automatic per-shot brightness matching, and automated QC verification.

## Pipeline Stages
1. `detect_cuts.py` — Scene-cut detection on the reference Short (frame-to-frame luma/color histogram + pixel diff -> `cuts.json`).
2. `match_shots.py` — Hybrid Visual + Audio shot matcher:
   - Matches each reference shot to raw movie source(s) via multi-crop perceptual visual correlation (handles 1:1 / 9:16 ref vs 2.39:1 raw).
   - Refines dialogue shots with 8kHz audio cross-correlation ONLY when both audio NCC >= 0.72 AND visual similarity remains high (prevents L-cut/J-cut or false-peak picture mismatches).
   - Computes per-shot LAB luminance tone-matching curves (`gamma`, `gain`, `lift`) so dark/night raw scenes match reference brightness without washing out blacks.
3. `transcribe_subs.py` — Extracts reference audio and runs `faster-whisper` (`small.en`, CPU, stripped env) with word-level timestamps. Supports a data-only JSON corrections map to fix Whisper misspellings while keeping exact Whisper word timestamps.
4. `template_skywalker.py` — Fixed Skywalker 4K renderer:
   - 2160x2160 @ reference FPS (59.94fps), centered 2160x960 sharp movie window (no zoom, no shake, no crop-off-edge, no white box).
   - Real frosted glass-blur top/bottom bands from the same moving tone-matched movie frame (clearly visible, never near-black).
   - DEFAULT subtitle style = approved **Option A** (`subtitle_style.py`, keyword rule in `keywords.py`):
     - Normal words: Montserrat ExtraBold 64 px, white, dark stroke + shadow.
     - Keywords (automatic: power words + names + phrases such as MR WICK / BABA YAGA / HIGH TABLE; MR. marks the next word): Anton 80 px, blood-red #FF2A2A with red glow.
     - No per-word cyan highlight. Subtle rise-from-below entry (6 px).
     - Bottom-anchored: text bottom y=1506 (inside 1505-1515). Extra lines grow UPWARD, max 2 lines.
     - Side margins >= 140 px; long single lines wrap to 2 balanced lines, and the font auto-shrinks if a line still does not fit.
     - All subtitle pixels (stroke/glow/shadow + rise offset) stay inside the movie window (y=600..1560) and at least 40 px above y=1560 (lowest allowed y=1520).
     - `keywords.py` supports per-movie names via `keywords_extra.json` or `add_movie_names()`.
   - Single-pass 4K sharp encode (`hqdn3d` + `cas` + light `unsharp`), audio copied directly from reference.
5. `qc_verify.py` — Automated QC:
   - Side-by-side contact sheets (Reference vs Output) at every cut and key segment.
   - Per-shot visual similarity check (fails loudly on mismatch).
   - Subtitle timing audit vs Whisper word timestamps (fails if any line is off by > 60ms).
   - Subtitle bounds check: fails if any subtitle pixel (including glow) leaves the movie window, is within 140 px of the side edges, or ends < 40 px above the window bottom. With `--logo-video LOGO.mp4` it also fails if the logo overlaps subtitle pixels.
   - `ffprobe` check for 2160x2160, 59.94fps, duration, audio stream, and < 200MB size.
6. `run_clone.py` — End-to-end orchestrator taking a data-only JSON project config.

## Usage
```bash
python3 /workspace/pro_edit_new/clone_engine/run_clone.py --config /path/to/project.json
```

## Security
All inputs are strictly data-only JSON configs, local media files, and argument lists (no `shell=True`, never executes code from external sources).

## Animated Skywalker logo
After rendering a clean video, apply the default Style 1 logo with:
`python3 /workspace/pro_edit_new/logo_anim/skywalker_logo.py apply CLEAN.mp4 LOGO.mp4 --subs /path/to/subtitles.json`.
The logo is centered inside the movie window, just above the active subtitle (20 px gap), and moves upward for two-line subtitles. It is 25% smaller than the previous Style 1 and appears at 4 seconds and 10 seconds before the end.

## Matching repairs and movie index
- `match_shots.py` bridges continuous reaction shots, carries the previous shot across blank flashes, splits hidden audio jump cuts, and uses `visual_repair.py` for low-confidence local visual repairs.
- `tg_parallel_fetch.js` writes exact source identity to `<jobs.json>.source.json`. Build the reusable index with `movie_index.py build --source-meta <jobs.json>.source.json --chunk path:offset ...`.
- Test results, failures, and timings: `TEST_LOG.md`.
