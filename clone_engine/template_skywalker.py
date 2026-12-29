#!/usr/bin/env python3
"""Stage (e): Fixed Skywalker 4K Template Renderer.
- 2160x2160 @ reference FPS (dynamically probed from --ref)
- Centered 2160x960 sharp movie window (no zoom, no shake, no crop-off-edge, no white box)
- Auto HDR10 -> SDR tonemapping (zscale + hable) when source color_transfer is smpte2084/arib-std-b67
- Real frosted glass-blur top/bottom bands from the same moving tone-matched movie frame (clearly visible!)
- Subtitles INSIDE the lower part of the movie window, rising from below (bottom y~1510).
  Montserrat ExtraBold 64 px white with dark stroke/shadow; automatic keywords in Anton 80 px
  blood-red #FF2A2A with red glow. See subtitle_style.py.
"""
import argparse, json, math, os, subprocess, sys, time
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

OUT_W, OUT_H = 2160, 2160
WIN_W, WIN_H = 2160, 960
WIN_Y0 = (OUT_H - WIN_H) // 2   # 600
WIN_Y1 = WIN_Y0 + WIN_H         # 1560

SUB_CENTER_ONE = 1250
SUB_CENTER_TWO = 1212
SUBTITLE_LOWEST_Y = 1506
SUBTITLE_HIGHEST_Y = 1288  # reserved top including glow
# Logo sits 20 px above the active subtitle; skywalker_logo.py raises it for two-line blocks.
LOGO_DEFAULT_SUBTITLE_TOP = 1453
LOGO_SUBTITLE_GAP = 20



COLOR_ACTIVE = (0, 240, 255)
COLOR_ACTIVE_GLOW = (0, 215, 255)
COLOR_INACTIVE = (255, 255, 255)
COLOR_STROKE = (8, 10, 18)

HDR_VF = (
    "zscale=t=linear:npl=100,format=gbrpf32le,"
    "zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
    "zscale=t=bt709:m=bt709:r=tv"
)

def build_glass_mask():
    vy = np.ones((OUT_H, 1, 1), dtype=np.float32)
    for y in range(WIN_Y0):
        frac = y / float(WIN_Y0)
        vy[y, 0, 0] = 0.52 + 0.16 * frac
    for y in range(WIN_Y1, OUT_H):
        frac = (OUT_H - 1 - y) / float(OUT_H - WIN_Y1)
        vy[y, 0, 0] = 0.52 + 0.16 * frac
    return vy

VY_MASK = build_glass_mask()

def apply_tone_lut(fr_bgr: np.ndarray, tone: dict) -> np.ndarray:
    gamma = float(tone.get("gamma", 1.0))
    gain = float(tone.get("gain", 1.0))
    lift = float(tone.get("lift", 0.0))
    if abs(gamma - 1.0) < 0.01 and abs(gain - 1.0) < 0.01 and abs(lift) < 0.002:
        return fr_bgr
    x = np.linspace(0.0, 1.0, 256, dtype=np.float32)
    y = np.power(x, gamma) * gain
    if lift > 0.0:
        y = y + lift * np.sin(np.minimum(1.0, x * 2.5) * math.pi * 0.5) * (1.0 - x)
    lut = np.clip(y * 255.0, 0, 255).astype(np.uint8)
    return cv2.LUT(fr_bgr, lut)

def compose_glass_frame(fr_bgr: np.ndarray, tone: dict) -> np.ndarray:
    fr_toned = apply_tone_lut(fr_bgr, tone)
    H, W = fr_toned.shape[:2]

    sq_x0 = max(0, (W - H) // 2)
    sq = fr_toned[:, sq_x0:sq_x0 + min(H, W)]
    bg_small = cv2.resize(sq, (240, 240), interpolation=cv2.INTER_AREA)
    bg_hsv = cv2.cvtColor(bg_small, cv2.COLOR_BGR2HSV).astype(np.float32)
    bg_hsv[:, :, 1] = np.clip(bg_hsv[:, :, 1] * 1.18, 0, 255)
    bg_hsv[:, :, 2] = np.clip(bg_hsv[:, :, 2] * 1.12 + 8.0, 0, 255)
    bg_sat = cv2.cvtColor(bg_hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
    bg_blur = cv2.GaussianBlur(bg_sat, (31, 31), 9.5)
    bg_full = cv2.resize(bg_blur, (OUT_W, OUT_H), interpolation=cv2.INTER_LINEAR)
    bg_rgb = cv2.cvtColor(bg_full, cv2.COLOR_BGR2RGB).astype(np.float32)
    bg_rgb *= VY_MASK
    canvas = np.clip(bg_rgb, 0, 255).astype(np.uint8)

    crop_w = min(W, int(round(H * (WIN_W / float(WIN_H)))))
    x0 = max(0, (W - crop_w) // 2)
    main_bgr = fr_toned[:, x0:x0 + crop_w]
    main_up = cv2.resize(main_bgr, (WIN_W, WIN_H), interpolation=cv2.INTER_LANCZOS4)
    canvas[WIN_Y0:WIN_Y1, :, :] = cv2.cvtColor(main_up, cv2.COLOR_BGR2RGB)

    canvas[WIN_Y0 - 3:WIN_Y0, :, :] = np.clip(canvas[WIN_Y0 - 3:WIN_Y0, :, :].astype(np.int16) + 46, 0, 255).astype(np.uint8)
    canvas[WIN_Y1:WIN_Y1 + 3, :, :] = np.clip(canvas[WIN_Y1:WIN_Y1 + 3, :, :].astype(np.int16) + 46, 0, 255).astype(np.uint8)
    return canvas

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def render_word_state_patch(lines, active_word_idx: int = -1):
    # Option A: static color within a subtitle block; no per-word highlight.
    from subtitle_style import render_layer
    out, _ = render_layer(lines)
    patch_h = WIN_Y1 - 1220
    y_base = 1220
    arr = np.array(out.crop((0, y_base, OUT_W, y_base + patch_h)), dtype=np.uint8)
    rgb = arr[:, :, :3].astype(np.float16)
    alpha = arr[:, :, 3:4].astype(np.float16) / 255.0
    return (y_base, patch_h, rgb, alpha)

def precompute_sub_patches(subs):
    out = []
    for blk in subs:
        lines = blk["lines"]
        words = blk["words"]
        patch = render_word_state_patch(lines, -1)
        states = {idx: patch for idx in range(-1, len(words))}
        out.append((blk["t0"], blk["t1"], words, states))
    return out

def probe_media(path: str):
    p = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration:stream=codec_type,codec_name,width,height,r_frame_rate,color_transfer",
        "-of", "json", path
    ]).decode())
    v_st = next(s for s in p["streams"] if s["codec_type"] == "video")
    a_st = next((s for s in p["streams"] if s["codec_type"] == "audio"), None)
    num, den = map(float, v_st["r_frame_rate"].split("/"))
    ct = (v_st.get("color_transfer") or "").lower()
    return {
        "w": int(v_st["width"]), "h": int(v_st["height"]),
        "fps_str": v_st["r_frame_rate"], "fps": num / den,
        "dur": float(p["format"]["duration"]),
        "is_hdr": ct in ("smpte2084", "arib-std-b67"),
        "a_codec": a_st["codec_name"] if a_st else None,
    }

_SRC_INFO = {}
def decode_shot_exact(path: str, src_t0: float, dur: float):
    if path not in _SRC_INFO:
        _SRC_INFO[path] = probe_media(path)
    inf = _SRC_INFO[path]
    sw, sh, sfps = inf["w"], inf["h"], inf["fps"]
    pre = max(0.0, src_t0 - 1.5)
    fine = src_t0 - pre
    cmd = [
        "ffmpeg", "-v", "error",
        "-ss", f"{pre:.4f}", "-i", path,
        "-map", "0:v:0",
        "-ss", f"{fine:.4f}", "-t", f"{dur + 0.30:.4f}",
    ]
    if inf["is_hdr"]:
        cmd += ["-vf", HDR_VF]
    cmd += ["-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    n = len(raw) // (sw * sh * 3)
    if n == 0:
        raise RuntimeError(f"No video frames decoded from {path} at {src_t0:.3f}s")
    return np.frombuffer(raw[:n * sw * sh * 3], dtype=np.uint8).reshape((n, sh, sw, 3)), sfps

def render_video(ref_audio: str, timeline_path: str, subs_path: str, out_mp4: str,
                 montage_path: str = None, total_dur: float = None):
    t_wall0 = time.time()
    os.makedirs(os.path.dirname(out_mp4), exist_ok=True)

    ref_inf = probe_media(ref_audio)
    fps = ref_inf["fps"]
    fps_str = ref_inf["fps_str"]

    with open(timeline_path) as f:
        story = json.load(f)
    with open(subs_path) as f:
        subs = json.load(f)

    full_tl = []
    for sh in story:
        full_tl.append({
            "ref_t0": float(sh["ref_t0"]),
            "ref_t1": float(sh["ref_t1"]),
            "file": sh["file"],
            "src_t0": float(sh["src_t0"]),
            "speed": float(sh.get("speed", 1.0)),
            "tone": sh.get("tone", {"gamma": 1.0, "gain": 1.0, "lift": 0.0}),
            "is_montage": False,
        })
    if montage_path and os.path.exists(montage_path):
        with open(montage_path) as f:
            m_list = json.load(f)
        if m_list:
            m_start = min(float(m["ref_t0"]) for m in m_list)
            # Trim story shots that overlap the custom montage range
            trimmed = []
            for seg in full_tl:
                if seg["ref_t0"] >= m_start - 0.01:
                    continue
                if seg["ref_t1"] > m_start:
                    seg = dict(seg, ref_t1=m_start)
                trimmed.append(seg)
            full_tl = trimmed
            for m in m_list:
                full_tl.append({
                    "ref_t0": float(m["ref_t0"]),
                    "ref_t1": float(m["ref_t1"]),
                    "file": m["file"],
                    "src_t0": float(m["src_t0"]),
                    "speed": float(m.get("speed", 1.0)),
                    "tone": m.get("tone", {"gamma": 1.0, "gain": 1.0, "lift": 0.0}),
                    "is_montage": True,
                })

    if total_dur is None:
        total_dur = min(ref_inf["dur"], full_tl[-1]["ref_t1"])
    total_frames = int(round(total_dur * fps))

    sub_patches = precompute_sub_patches(subs)
    print(f"template_skywalker: {len(full_tl)} shots, {len(sub_patches)} sub blocks, {total_frames} frames @ {fps_str} ({fps:.3f}fps) -> {out_mp4}", flush=True)

    vf = (
        "format=yuv420p10le,"
        "hqdn3d=1.0:0.8:2.0:1.5,"
        "cas=strength=0.55,"
        "unsharp=5:5:0.45:3:3:0.15,"
        "eq=contrast=1.03:saturation=1.08,"
        "format=yuv420p"
    )

    audio_args = ["-c:a", "copy"] if ref_inf["a_codec"] == "aac" else ["-c:a", "aac", "-b:a", "192k"]

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "warning",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24", "-s", f"{OUT_W}x{OUT_H}", "-r", fps_str,
        "-i", "-",
        "-i", ref_audio,
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", vf,
        "-c:v", "libx264", "-crf", "19", "-maxrate", "8500k", "-bufsize", "17000k",
        "-preset", "medium",
        "-profile:v", "high", "-level", "5.2",
        "-pix_fmt", "yuv420p",
        *audio_args,
        "-shortest",
        "-movflags", "+faststart",
        out_mp4,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    cur_seg_idx = -1
    cur_frames = None
    cur_sfps = 24000.0 / 1001.0
    last_cache_key = None
    last_canvas = None
    seg_ptr = 0
    n_segs = len(full_tl)

    for f_idx in range(total_frames):
        t = f_idx / fps
        while seg_ptr < n_segs - 1 and t >= full_tl[seg_ptr]["ref_t1"]:
            seg_ptr += 1

        seg = full_tl[seg_ptr]
        if seg_ptr != cur_seg_idx:
            cur_frames, cur_sfps = decode_shot_exact(seg["file"], seg["src_t0"], (seg["ref_t1"] - seg["ref_t0"]) * seg["speed"])
            cur_seg_idx = seg_ptr

        local_idx = min(len(cur_frames) - 1, max(0, int(round(max(0.0, t - seg["ref_t0"]) * seg["speed"] * cur_sfps))))
        cache_key = (seg_ptr, local_idx)
        if cache_key != last_cache_key:
            last_canvas = compose_glass_frame(cur_frames[local_idx], seg["tone"])
            last_cache_key = cache_key

        frame_rgb = last_canvas

        if seg["is_montage"]:
            f_in_seg = int(round((t - seg["ref_t0"]) * fps))
            if f_in_seg == 0:
                frame_rgb = np.clip(frame_rgb.astype(np.float32) * 1.14 + 28.0, 0, 255).astype(np.uint8)
            elif f_in_seg == 1:
                frame_rgb = np.clip(frame_rgb.astype(np.float32) * 1.06 + 12.0, 0, 255).astype(np.uint8)

        for st0, st1, words, states in sub_patches:
            if st0 <= t <= st1:
                dt_in = t - st0
                dt_out = st1 - t
                fade = min(1.0, dt_in / 0.08, dt_out / 0.07)
                if fade > 0.01:
                    p = min(1.0, max(0.0, dt_in / 0.12))
                    ease = 1.0 - (1.0 - p) ** 3
                    dy = int(round(6.0 * (1.0 - ease)))

                    active_idx = -1
                    for wi, w in enumerate(words):
                        if w["t0"] <= t <= w["t1"] + 0.04:
                            active_idx = wi
                            break
                        if t > w["t1"]:
                            active_idx = wi
                    if active_idx == -1 and words:
                        active_idx = 0

                    y_base, patch_h, srgb, salpha = states[active_idx]
                    y0 = y_base + dy
                    y1 = y0 + patch_h
                    src_y0, src_y1 = 0, patch_h
                    if y1 > WIN_Y1:
                        src_y1 -= (y1 - WIN_Y1)
                        y1 = WIN_Y1
                    if y0 < WIN_Y0:
                        src_y0 += (WIN_Y0 - y0)
                        y0 = WIN_Y0

                    if y1 > y0 and src_y1 > src_y0:
                        if frame_rgb is last_canvas:
                            frame_rgb = frame_rgb.copy()
                        a = salpha[src_y0:src_y1].astype(np.float32) * fade
                        roi = frame_rgb[y0:y1, :, :].astype(np.float32)
                        frame_rgb[y0:y1, :, :] = np.clip(roi * (1.0 - a) + srgb[src_y0:src_y1].astype(np.float32) * a, 0, 255).astype(np.uint8)
                break

        proc.stdin.write(frame_rgb.tobytes())
        if f_idx % 1200 == 0:
            print(f"Progress: {f_idx}/{total_frames} ({100.0*f_idx/total_frames:.1f}%) elapsed={time.time()-t_wall0:.0f}s", flush=True)

    proc.stdin.close()
    ret = proc.wait()
    sz = round(os.path.getsize(out_mp4) / 1048576.0, 2) if os.path.exists(out_mp4) else 0.0
    print(f"RENDER_DONE exit={ret} sizeMB={sz} elapsed={time.time()-t_wall0:.1f}s", flush=True)
    if ret != 0:
        sys.exit(ret)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True)
    ap.add_argument("--timeline", required=True)
    ap.add_argument("--subs", required=True)
    ap.add_argument("--montage", default=None)
    ap.add_argument("--out", required=True)
    ap.add_argument("--dur", type=float, default=None)
    args = ap.parse_args()
    render_video(args.ref, args.timeline, args.subs, args.out, args.montage, args.dur)

if __name__ == "__main__":
    main()
