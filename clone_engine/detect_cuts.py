#!/usr/bin/env python3
"""Stage (a): Scene-cut detection on a reference Short with native-FPS boundary refinement."""
import argparse, json, subprocess
import cv2
import numpy as np

def probe_ref(ref_path: str):
    probe = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "format=duration:stream=r_frame_rate,width,height",
        "-of", "json", ref_path
    ]).decode())
    dur = float(probe["format"]["duration"])
    st = probe["streams"][0]
    num, den = map(float, st["r_frame_rate"].split("/"))
    return dur, num / den

def refine_cut_native(ref_path: str, t_coarse: float, ref_fps: float, dur: float):
    """Snap a coarse 20fps cut timestamp to the exact native-FPS frame with max pixel diff."""
    win_start = max(0.0, t_coarse - 0.10)
    win_dur = min(0.22, dur - win_start)
    if win_dur < 0.05:
        return t_coarse
    w, h = 64, 64
    cmd = [
        "ffmpeg", "-v", "error", "-ss", f"{win_start:.4f}", "-i", ref_path,
        "-t", f"{win_dur:.4f}", "-vf", f"scale={w}:{h}",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-"
    ]
    raw = subprocess.check_output(cmd)
    n = len(raw) // (w * h * 3)
    if n < 3:
        return t_coarse
    frs = np.frombuffer(raw[:n * w * h * 3], dtype=np.uint8).reshape((n, h, w, 3)).astype(np.float32)
    diffs = np.abs(frs[1:] - frs[:-1]).mean(axis=(1, 2, 3))
    best_k = int(np.argmax(diffs)) + 1
    return round(win_start + best_k / ref_fps, 4)

def detect_cuts(ref_path: str, sample_fps: float = 20.0, min_shot_s: float = 0.22, thresh: float = 0.30):
    dur, ref_fps = probe_ref(ref_path)
    w, h = 96, 96
    cmd = [
        "ffmpeg", "-v", "error", "-i", ref_path,
        "-vf", f"fps={sample_fps},scale={w}:{h}",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-"
    ]
    raw = subprocess.check_output(cmd)
    n = len(raw) // (w * h * 3)
    frames = np.frombuffer(raw[:n * w * h * 3], dtype=np.uint8).reshape((n, h, w, 3))

    coarse_cuts = [0.0]
    prev_hist = None
    for i in range(n):
        fr = frames[i]
        hsv = cv2.cvtColor(fr, cv2.COLOR_RGB2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [16, 8], [0, 180, 0, 256]).flatten()
        hist = hist / (hist.sum() + 1e-6)
        if i > 0:
            t = i / sample_fps
            hdiff = 0.5 * float(np.abs(hist - prev_hist).sum())
            pdiff = float(np.abs(fr.astype(np.float32) - frames[i - 1].astype(np.float32)).mean()) / 255.0
            score = 0.65 * hdiff + 0.35 * pdiff * 2.2
            if score >= thresh and (t - coarse_cuts[-1]) >= min_shot_s:
                coarse_cuts.append(round(t, 4))
        prev_hist = hist

    # Refine each cut to exact native-FPS frame boundary
    cuts = [0.0]
    for tc in coarse_cuts[1:]:
        tr = refine_cut_native(ref_path, tc, ref_fps, dur)
        if tr - cuts[-1] >= min_shot_s and tr < dur - 0.05:
            cuts.append(tr)
    if dur - cuts[-1] > 0.05:
        cuts.append(round(dur, 4))
    else:
        cuts[-1] = round(dur, 4)

    shots = []
    for idx in range(len(cuts) - 1):
        t0, t1 = cuts[idx], cuts[idx + 1]
        shots.append({"idx": idx, "ref_t0": t0, "ref_t1": t1, "dur": round(t1 - t0, 4)})
    return shots

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--thresh", type=float, default=0.30)
    ap.add_argument("--min-shot", type=float, default=0.22)
    args = ap.parse_args()
    shots = detect_cuts(args.ref, thresh=args.thresh, min_shot_s=args.min_shot)
    with open(args.out, "w") as f:
        json.dump(shots, f, indent=2)
    print(f"detect_cuts: {len(shots)} shots -> {args.out}")

if __name__ == "__main__":
    main()
