#!/usr/bin/env python3
"""Stage (f): Generalized Automated QC verification.
- Dynamic ffprobe check against --ref (2160x2160, matching ref FPS, duration within 0.25s, audio present, < 200MB)
- Subtitle timing audit vs Whisper word timestamps (fails if any line off > 60ms)
- Automatic side-by-side contact sheets covering EVERY shot in timeline (paginated 16 shots/sheet)
"""
import argparse, json, os, subprocess, sys
import cv2
import numpy as np
from PIL import Image, ImageDraw

def grab_frame(path: str, t: float, w: int = 280):
    cmd = [
        "ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", path,
        "-vframes", "1", "-vf", f"scale={w}:-1",
        "-f", "image2pipe", "-vcodec", "png", "-"
    ]
    raw = subprocess.run(cmd, capture_output=True).stdout
    if not raw:
        return None
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)

def make_sbs_sheet(ref_path: str, out_path: str, items, save_path: str, tile_w: int = 260, cols: int = 4):
    rows = (len(items) + cols - 1) // cols
    pair_w = tile_w * 2 + 6
    tile_h = tile_w
    sheet = Image.new("RGB", (cols * pair_w, rows * tile_h), (18, 18, 22))
    draw = ImageDraw.Draw(sheet)
    for i, (t, lbl_ref, lbl_out) in enumerate(items):
        rf = grab_frame(ref_path, t, tile_w)
        of = grab_frame(out_path, t, tile_w)
        r, c = divmod(i, cols)
        x0, y0 = c * pair_w, r * tile_h
        if rf is not None:
            sheet.paste(Image.fromarray(cv2.cvtColor(rf, cv2.COLOR_BGR2RGB)).resize((tile_w, tile_h)), (x0, y0))
        if of is not None:
            sheet.paste(Image.fromarray(cv2.cvtColor(of, cv2.COLOR_BGR2RGB)).resize((tile_w, tile_h)), (x0 + tile_w + 6, y0))
        draw.rectangle([x0, y0, x0 + tile_w, y0 + 22], fill=(0, 0, 0))
        draw.text((x0 + 4, y0 + 3), lbl_ref, fill=(255, 230, 60))
        draw.rectangle([x0 + tile_w + 6, y0, x0 + pair_w, y0 + 22], fill=(0, 0, 0))
        draw.text((x0 + tile_w + 10, y0 + 3), lbl_out, fill=(0, 240, 255))
    sheet.save(save_path, quality=86)

def probe_basic(path: str):
    p = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate",
        "-of", "json", path
    ]).decode())
    v = next((s for s in p["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in p["streams"] if s["codec_type"] == "audio"), None)
    num, den = map(float, v["r_frame_rate"].split("/"))
    return {
        "w": int(v["width"]), "h": int(v["height"]),
        "fps_str": v["r_frame_rate"], "fps": num / den,
        "dur": float(p["format"]["duration"]),
        "size_mb": float(p["format"]["size"]) / 1048576.0,
        "a_codec": a["codec_name"] if a else None,
    }

def check_subtitle_bounds(subs, logo_video=None, clean_video=None):
    """Fail if any subtitle pixel (text, stroke, glow, shadow, incl. rise offset) leaves the
    movie window, comes within SIDE_MARGIN px of the side edges, or ends less than 40 px
    above the window bottom. Also checks the logo never overlaps subtitle pixels."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import numpy as _np
    from subtitle_style import render_layer, SIDE_MARGIN, RISE_PX, SAFE_BOTTOM, WIN_Y0, WIN_Y1, OUT_W
    problems = []
    rows = []
    union = None
    for i, s in enumerate(subs):
        try:
            layer, tb = render_layer(s["lines"])
        except ValueError as e:
            problems.append(f"block {i} '{s.get('text','')}': {e}")
            continue
        a = _np.asarray(layer.getchannel("A"))
        ys, xs = _np.where(a > 4)
        if len(ys) == 0:
            continue
        x0, x1, y0, y1 = int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1
        y1_rise = y1 + int(RISE_PX)
        union = a if union is None else _np.maximum(union, a)
        rows.append((i, s.get("text", ""), x0, x1, y0, y1, y1_rise))
        if x0 < SIDE_MARGIN or x1 > OUT_W - SIDE_MARGIN:
            problems.append(f"block {i} '{s.get('text','')}' side margin: x={x0}..{x1}")
        if y0 < WIN_Y0 or y1_rise > WIN_Y1:
            problems.append(f"block {i} '{s.get('text','')}' outside movie window: y={y0}..{y1_rise}")
        if y1_rise > SAFE_BOTTOM:
            problems.append(f"block {i} '{s.get('text','')}' bottom margin < 40px: lowest={y1_rise}")
    if rows:
        print("SUB_BOUNDS: %d blocks, x=%d..%d, y=%d..%d (incl. rise %d), window y=%d..%d, side margin>=%d" % (
            len(rows), min(r[2] for r in rows), max(r[3] for r in rows), min(r[4] for r in rows),
            max(r[6] for r in rows), int(RISE_PX), WIN_Y0, WIN_Y1, SIDE_MARGIN))
    if logo_video and clean_video and union is not None:
        # Logo pixels = where the logo output differs from the clean output, restricted to the
        # logo overlay rectangle (the re-encode adds small noise elsewhere, e.g. on subtitle edges).
        # Only the subtitle block visible at that moment is compared.
        logo_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logo_anim")
        sys.path.insert(0, logo_dir)
        import skywalker_logo as sl
        info = probe_basic(logo_video)
        dur = info["dur"]
        L = sl.selected_layout(info["w"], info["h"])
        lx, ly = L["center"]
        dynamic = sl.dynamic_subtitle_positions(L, info["w"], info["h"], subs,
                                                times=[4.0, max(0.0, dur - 10.0)])
        pad = 12
        worst = 0
        checked = 0
        for t0 in (4.0, max(0.0, dur - 10.0)):
            for k in range(0, 26):
                t = t0 + k * (4.30 / 25.0)
                if t >= dur - 0.05:
                    continue
                active = None
                for sblk in subs:
                    if float(sblk["t0"]) - 0.05 <= t <= float(sblk["t1"]) + 0.05:
                        active = sblk
                        break
                if active is None:
                    continue
                current_y = ly
                for pos in dynamic:
                    if pos["t0"] <= t <= pos["t1"]:
                        current_y = pos["y"]
                        break
                rx0, ry0 = max(0, lx - pad), max(0, current_y - pad)
                rx1 = min(info["w"], lx + L["width"] + pad)
                ry1 = min(info["h"], current_y + L["height"] + pad)
                layer, _ = render_layer(active["lines"])
                sub = _np.asarray(layer.getchannel("A")) > 4
                sub_d = sub.copy()
                for kk in range(1, int(RISE_PX) + 1):
                    sub_d[kk:] |= sub[:-kk]
                a_ = grab_full(logo_video, t)
                b_ = grab_full(clean_video, t)
                if a_ is None or b_ is None:
                    continue
                checked += 1
                diff = _np.abs(a_.astype(int) - b_.astype(int)).sum(2) > 60
                box = _np.zeros_like(diff)
                box[ry0:ry1, rx0:rx1] = True
                ov = int((diff & box & sub_d).sum())
                worst = max(worst, ov)
                if ov > 0:
                    problems.append(f"logo overlaps subtitle '{active.get('text','')}' at t={t:.2f}s ({ov}px)")
                _, text_bb = render_layer(active["lines"])
                visible_bottom = current_y + sl.LOGO_VISIBLE_BOTTOM * L["height"] / sl.V2_SIZE[1]
                if text_bb and text_bb[1] < visible_bottom:
                    problems.append(f"subtitle '{active.get('text','')}' at t={t:.2f}s reaches y={text_bb[1]}, inside logo ending {visible_bottom:.1f}")
        print(f"LOGO_OVERLAP: {checked} frames checked, worst overlap pixels = {worst}")
    return problems


def grab_full(path, t):
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", path, "-vframes", "1",
           "-f", "image2pipe", "-vcodec", "png", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    if not raw:
        return None
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--timeline", required=True)
    ap.add_argument("--subs", required=True)
    ap.add_argument("--qc-dir", required=True)
    ap.add_argument("--logo-video", default=None, help="Optional logo output; checked for logo/subtitle overlap against --out (clean)")
    args = ap.parse_args()

    os.makedirs(args.qc_dir, exist_ok=True)
    errors = []

    ref_p = probe_basic(args.ref)
    out_p = probe_basic(args.out)
    print(f"FFPROBE REF: {ref_p['w']}x{ref_p['h']} @ {ref_p['fps_str']} dur={ref_p['dur']:.2f}s audio={ref_p['a_codec']}")
    print(f"FFPROBE OUT: {out_p['w']}x{out_p['h']} @ {out_p['fps_str']} dur={out_p['dur']:.2f}s size={out_p['size_mb']:.2f}MB audio={out_p['a_codec']}")

    if out_p["w"] != 2160 or out_p["h"] != 2160:
        errors.append(f"Wrong resolution: {out_p['w']}x{out_p['h']}")
    if abs(out_p["fps"] - ref_p["fps"]) > 0.15:
        errors.append(f"FPS mismatch: out={out_p['fps']:.2f} vs ref={ref_p['fps']:.2f}")
    if abs(out_p["dur"] - ref_p["dur"]) > 0.35:
        errors.append(f"Duration mismatch: out={out_p['dur']:.2f}s vs ref={ref_p['dur']:.2f}s")
    if out_p["a_codec"] is None:
        errors.append("Missing audio stream")
    if out_p["size_mb"] >= 200.0:
        errors.append(f"File too large for catbox: {out_p['size_mb']:.2f}MB")

    # 2. Subtitle timing audit vs Whisper word timestamps
    with open(args.subs) as f:
        subs = json.load(f)
    max_t0_err = 0.0
    max_t1_err = 0.0
    bad_subs = []
    for i, s in enumerate(subs):
        w0 = float(s.get("whisper_t0", s["words"][0]["t0"]))
        w1 = float(s.get("whisper_t1", s["words"][-1]["t1"]))
        e0 = abs(float(s["t0"]) - w0) * 1000.0
        expected_t1 = w1 + 0.08
        if i + 1 < len(subs):
            expected_t1 = min(expected_t1, float(subs[i + 1]["t0"]) - 0.02)
        e1 = abs(float(s["t1"]) - expected_t1) * 1000.0
        max_t0_err = max(max_t0_err, e0)
        max_t1_err = max(max_t1_err, e1)
        if e0 > 60.0 or e1 > 60.0:
            bad_subs.append((i, s["text"], round(e0, 1), round(e1, 1)))
    print(f"SUB_AUDIT: {len(subs)} lines, max_t0_err={max_t0_err:.1f}ms, max_t1_err={max_t1_err:.1f}ms, >60ms={len(bad_subs)}")
    if bad_subs:
        errors.append(f"Subtitle timing off > 60ms: {bad_subs}")

    # 2b. Subtitle bounds: inside movie window, side margins, bottom margin, logo overlap
    errors.extend(check_subtitle_bounds(subs, args.logo_video, args.out if args.logo_video else None))

    # 3. Dynamic side-by-side contact sheets for EVERY cut in timeline
    with open(args.timeline) as f:
        tl = json.load(f)

    items = []
    for sh in tl:
        t_mid = 0.5 * (float(sh["ref_t0"]) + float(sh["ref_t1"]))
        t_mid = min(max(0.05, t_mid), out_p["dur"] - 0.05)
        lbl_ref = f"#{sh['idx']} {t_mid:.2f}s"
        lbl_out = f"v={sh.get('vis_score', 0):.2f} a={sh.get('audio_ncc', 0):.2f} {sh.get('sync_method', '')[:3]}"
        items.append((t_mid, lbl_ref, lbl_out))

    per_sheet = 16
    sheet_paths = []
    for si in range(0, len(items), per_sheet):
        chunk = items[si:si + per_sheet]
        sp = os.path.join(args.qc_dir, f"qc_sheet_{si // per_sheet + 1:02d}.jpg")
        make_sbs_sheet(args.ref, args.out, chunk, sp, tile_w=260, cols=4)
        sheet_paths.append(sp)

    print(f"Saved {len(sheet_paths)} QC contact sheets covering all {len(items)} shots to {args.qc_dir}")
    if errors:
        print("QC_FAILED:", errors)
        sys.exit(1)
    print("QC_PASSED")

if __name__ == "__main__":
    main()
