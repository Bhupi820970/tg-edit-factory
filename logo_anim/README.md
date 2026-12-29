# Skywalker animated logo

**Style 1 (cursor wipe) is the approved default.** Styles 2, 3 and 4 and their original demo/overlay files remain saved.

- `01_cursor_wipe_v2_alpha.mov`: approved smaller Style 1, transparent 788×184 overlay, 4.30 s at 60 fps.
- `01_cursor_wipe_v2_alpha.json`: bounds of that overlay.
- `01_cursor_wipe_demo.mp4`, `02_shine_glow...`, `03_slide_typewriter...`, `04_lightsaber...`: original style samples preserved for comparison.

## Apply to any clean video

```bash
cd /workspace/pro_edit_new/logo_anim
python3 skywalker_logo.py apply /path/to/clean_input.mp4 /path/to/new_output.mp4
```

Style 1 is the default; `--style 1` can also be specified. Use a clean input without the old static logo.
The script detects the input resolution, duration and source frame rate. Output is H.264 High, CRF 18, yuv420p, with copied audio and faststart.

Python:

```python
from skywalker_logo import apply_selected

apply_selected("/path/to/clean_input.mp4", "/path/to/new_output.mp4")
```

Regenerate the approved transparent overlay:

```bash
python3 skywalker_logo.py overlay --style 1
```

## Size and position (current Style 1 defaults)

Both appearances are centered inside the sharp movie window, directly above the active subtitle.
The logo is 25% smaller than the previous approved Style 1 (overlay 592×138 instead of 788×184 at 2160 px; 61.5% of the original sample).
It sits 20 px above a one-line subtitle and moves up for taller one-line or two-line subtitles.
Pass `--subs /path/to/subtitles.json` to adapt to the subtitle timing. If omitted, the script looks for the matching project configuration under `work/`.
`--subtitle-top` forces one fixed subtitle-top boundary in input pixels.

## Timing rule

The logo appears **only twice**, both times at bottom center. Each appearance plays the full **4.30-second** animation.

1. **First:** starts at **4.0 s**, ends at **8.3 s**.
2. **Second:** starts at **duration − 10.0 s**, ends at **duration − 5.7 s**.
3. No middle appearance.

Examples:
- Aladdin, 50.516667 s: **4.000–8.300 s** and **40.517–44.817 s**.
- Hollywood, 164.86 s: **4.000–8.300 s** and **154.860–159.160 s**.

For videos shorter than 18.3 seconds, the first appearance starts earlier when necessary to avoid overlap. Extremely short videos use fallback positions within the timeline. Videos shorter than 8.6 seconds cannot contain two complete cycles and produce an error.

## Saved alternative styles

The original sample behavior remains available for Style 2 (gold shine), Style 3 (slide and typewriter), and Style 4 (lightsaber). Their original default is a centered logo with three appearances on 2160×2400 video.

```bash
python3 skywalker_logo.py apply /path/to/clean_input.mp4 /path/to/new_output.mp4 --style 2
```

To render the original centered three-appearance version of Style 1, add `--style 1 --position reference`.
```


## Superseded (earlier Dec 29, 2026): fixed spot above the tallest 2-line block

- Style 1 is now **25% smaller** than the previous approved v2 logo (overlay 592x138 on 2160-wide video; v2 was 788x184).
- Both appearances are centered horizontally at one **fixed** spot just **above** the subtitle area, inside the sharp movie window, above the top of the tallest 2-line subtitle block (reserved subtitle top y=1288 on 2160x2160). The logo never overlaps subtitle text.
  - 2160x2160: overlay x=784, y=1143. Whole animation about y=1149-1270.
- Same animation and timing: first appearance starts at 4.0 s, second starts 10 s before the end.
- Optional `--subs subtitles.json` checks the fixed logo stays above every subtitle block.
- The previous below-subtitle placement is no longer the default.


## Latest default (Dec 29, 2026): logo sits right on top of the subtitles

The section above is superseded. The default now places the logo lower, directly above the active subtitle:
- Default spot: overlay x=784, y=1299 on 2160x2160. The full animation (cursor included) ends at y≈1426, about 20 px above the top of a plain 1-line subtitle's glow (y≈1446).
- When the subtitle on screen is taller (a 1-line keyword in Anton, or any 2-line block), the logo moves up for that subtitle's time range so the gap stays about 20 px and nothing overlaps. Pass `--subs subtitles.json`, or let the script find the subtitles through the project config.
- Size stays 25% smaller than the previous Style 1 (overlay 592x138). Timing is unchanged: first appearance at 4.0 s, second starting 10 s before the end.
