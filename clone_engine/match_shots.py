#!/usr/bin/env python3
"""Stage (b): Generalized Hybrid Speech-Band Audio + Multi-Scale Visual Shot Matcher.
- Auto-detects English audio stream on dual/multi-audio MKVs
- Auto-detects HDR10 (smpte2084/arib-std-b67) and tonemaps to SDR via zscale+hable
- Global 300-3400Hz speech-bandpass audio cross-correlation (cuts through phonk/BGM edits)
- Multi-scale (1.0x pan + 0.72x + 0.56x zoom) color-grade-resilient visual matching
- Dual-lock L-cut/J-cut guardrail (locks audio lip-sync when visual is consistent; never forces wrong scene)
- Per-shot LAB luminance tone matching
"""
import argparse, json, os, subprocess, sys, time
import cv2
import numpy as np
from scipy.signal import butter, sosfiltfilt, correlate

HDR_VF = (
    "zscale=t=linear:npl=100,format=gbrpf32le,"
    "zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
    "zscale=t=bt709:m=bt709:r=tv"
)
BP_SOS = butter(4, [300, 3400], btype="bandpass", fs=8000, output="sos")

def get_video_info(path: str):
    p = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration:stream=index,codec_type,width,height,r_frame_rate,color_transfer:stream_tags=language,title",
        "-of", "json", path
    ]).decode())
    v_st = next(s for s in p["streams"] if s["codec_type"] == "video")
    a_streams = [s for s in p["streams"] if s["codec_type"] == "audio"]
    eng_a_idx = 0
    for rel_i, ast in enumerate(a_streams):
        lang = (ast.get("tags") or {}).get("language", "").lower()
        title = (ast.get("tags") or {}).get("title", "").lower()
        if lang in ("eng", "en") or "english" in title:
            eng_a_idx = rel_i
            break
    num, den = map(float, v_st["r_frame_rate"].split("/"))
    ct = (v_st.get("color_transfer") or "").lower()
    return {
        "w": int(v_st["width"]), "h": int(v_st["height"]),
        "fps": num / den, "dur": float(p["format"]["duration"]),
        "is_hdr": ct in ("smpte2084", "arib-std-b67"),
        "eng_a_idx": eng_a_idx, "n_audio": len(a_streams)
    }

def decode_all_frames(path: str, fps: float, out_h: int, info=None):
    if info is None:
        info = get_video_info(path)
    out_w = int(round(info["w"] * (out_h / info["h"])))
    out_w += out_w % 2
    vf_parts = [f"fps={fps}", f"scale={out_w}:{out_h}"]
    if info["is_hdr"]:
        vf_parts.append(HDR_VF)
    raw = subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", path, "-map", "0:v:0",
        "-vf", ",".join(vf_parts), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"
    ])
    n = len(raw) // (out_w * out_h * 3)
    return np.frombuffer(raw[:n * out_w * out_h * 3], dtype=np.uint8).reshape((n, out_h, out_w, 3))

def extract_bp_audio_8k(path: str, a_idx: int = 0):
    raw = subprocess.check_output([
        "ffmpeg", "-v", "error", "-i", path,
        "-map", f"0:a:{a_idx}", "-vn", "-ac", "1", "-ar", "8000", "-f", "f32le", "-"
    ])
    x = np.frombuffer(raw, dtype=np.float32).copy()
    if len(x) > 100:
        x = sosfiltfilt(BP_SOS, x).astype(np.float32)
    return x

def frame_vec(fr: np.ndarray):
    """Color-grade-resilient luma+chroma 36x36 inner crop vector (masks out heavy grading & edge overlays)."""
    small = cv2.resize(fr, (48, 48), interpolation=cv2.INTER_AREA)[6:42, 6:42].astype(np.float32)
    if small.mean() < 38.0:
        small = np.power(np.clip(small / 255.0, 0.0, 1.0), 0.55) * 255.0
    # Combine luminance (75% weight) + subtle RGB (25% weight) so teal/red Short color grading doesn't break matches
    gray = (0.299 * small[:, :, 0] + 0.587 * small[:, :, 1] + 0.114 * small[:, :, 2])
    g_v = gray.reshape(-1)
    g_v = (g_v - g_v.mean()) / (np.linalg.norm(g_v - g_v.mean()) + 1e-6)
    c_v = small.reshape(-1)
    c_v = (c_v - c_v.mean()) / (np.linalg.norm(c_v - c_v.mean()) + 1e-6)
    v = np.concatenate([g_v * 0.85, c_v * 0.5268]).astype(np.float32)  # unit norm: 0.85^2 + 0.5268^2 ≈ 1.0
    return v

VEC_DIM = 36 * 36 + 36 * 36 * 3

def build_src_matrix(frames: np.ndarray):
    n, sh, sw, _ = frames.shape
    max_x = max(0, sw - sh)
    fracs = (0.0, 0.25, 0.5, 0.75, 1.0) if max_x > 4 else (0.5,)
    mats = []
    for frac in fracs:
        x0 = int(round(max_x * frac))
        M = np.empty((n, VEC_DIM), dtype=np.float32)
        for i in range(n):
            M[i] = frame_vec(frames[i, :, x0:x0 + min(sh, sw)])
        mats.append(M)
    # Multi-scale center zooms (0.72x and 0.56x) for zoomed-in 1:1 / 9:16 portrait Short crops
    for z in (0.72, 0.56):
        zh = max(16, int(round(sh * z)))
        y0 = max(0, (sh - zh) // 2)
        x0 = max(0, (sw - zh) // 2)
        Mz = np.empty((n, VEC_DIM), dtype=np.float32)
        for i in range(n):
            Mz[i] = frame_vec(frames[i, y0:y0 + zh, x0:x0 + zh])
        mats.append(Mz)
    return mats

def sim_at(ref_v: np.ndarray, src_mats, idx: int) -> float:
    best = -1.0
    for M in src_mats:
        ii = min(len(M) - 1, max(0, idx))
        s = float(np.dot(M[ii], ref_v))
        if s > best:
            best = s
    return best

def sim_curve(ref_v: np.ndarray, src_mats) -> np.ndarray:
    best = src_mats[0] @ ref_v
    for M in src_mats[1:]:
        best = np.maximum(best, M @ ref_v)
    return best

def compute_tone_params(ref_rgb: np.ndarray, src_rgb: np.ndarray):
    ref_lab = cv2.cvtColor(ref_rgb, cv2.COLOR_RGB2LAB)[:, :, 0].astype(np.float32)
    sh, sw = src_rgb.shape[:2]
    x0 = max(0, (sw - sh) // 2)
    src_sq = src_rgb[:, x0:x0 + min(sh, sw)]
    src_lab = cv2.cvtColor(src_sq, cv2.COLOR_RGB2LAB)[:, :, 0].astype(np.float32)

    r_mean, r_p90 = float(ref_lab.mean()), float(np.percentile(ref_lab, 90))
    s_mean, s_p90 = float(src_lab.mean()), float(np.percentile(src_lab, 90))

    if s_mean >= 50.0 and r_mean / max(s_mean, 1.0) < 1.25:
        return {"gamma": 1.0, "gain": 1.0, "lift": 0.0, "ref_L": round(r_mean, 1), "src_L": round(s_mean, 1)}

    ratio = r_mean / max(s_mean, 8.0)
    if ratio <= 1.15:
        return {"gamma": 1.0, "gain": 1.0, "lift": 0.0, "ref_L": round(r_mean, 1), "src_L": round(s_mean, 1)}

    gamma = float(np.clip(1.0 / (ratio ** 0.52), 0.52, 0.95))
    s_norm = np.clip(src_sq.astype(np.float32) / 255.0, 0.0, 1.0)
    s_gam = np.power(s_norm, gamma)
    g_lab = cv2.cvtColor(np.clip(s_gam * 255.0, 0, 255).astype(np.uint8), cv2.COLOR_RGB2LAB)[:, :, 0].astype(np.float32)
    g_mean = float(g_lab.mean())
    g_p90 = float(np.percentile(g_lab, 90))

    gain_m = r_mean / max(g_mean, 8.0)
    gain_p = r_p90 / max(g_p90, 20.0)
    gain = float(np.clip(0.55 * gain_m + 0.45 * gain_p, 1.0, 1.45))
    lift = 0.012 if s_mean < 25.0 else 0.0
    return {
        "gamma": round(gamma, 3), "gain": round(gain, 3), "lift": round(lift, 3),
        "ref_L": round(r_mean, 1), "src_L": round(s_mean, 1)
    }

def audio_ncc_search(ref_aud: np.ndarray, src_aud: np.ndarray, ref_t0: float, dur: float, sr: int = 8000,
                     center_t: float = None, window_s: float = None):
    i0 = int(round(ref_t0 * sr))
    n = int(round(max(0.50, min(dur, 4.0)) * sr))
    if i0 + n > len(ref_aud):
        n = len(ref_aud) - i0
    if n < int(0.40 * sr):
        return 0.0, center_t if center_t is not None else 0.0
    seg = ref_aud[i0:i0 + n]
    seg = seg - seg.mean()
    seg_norm = float(np.linalg.norm(seg))
    if seg_norm < 1e-3:
        return 0.0, center_t if center_t is not None else 0.0

    if center_t is not None and window_s is not None:
        s0 = max(0, int(round((center_t - window_s) * sr)))
        s1 = min(len(src_aud), int(round((center_t + window_s) * sr)) + n)
    else:
        s0, s1 = 0, len(src_aud)
    sub = src_aud[s0:s1]
    if len(sub) < n + 10:
        return 0.0, center_t if center_t is not None else 0.0

    corr = correlate(sub, seg, mode="valid", method="fft")
    c2 = np.cumsum(np.insert(sub.astype(np.float64) ** 2, 0, 0.0))
    win_e = np.sqrt(np.maximum(1e-12, c2[n:] - c2[:-n]))
    ncc = corr / (win_e * seg_norm + 1e-9)
    best_i = int(np.argmax(ncc))
    return float(ncc[best_i]), (s0 + best_i) / float(sr)

def main():
    t0_wall = time.time()
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True)
    ap.add_argument("--sources", nargs="+", required=True)
    ap.add_argument("--cuts", help="cuts.json from detect_cuts.py")
    ap.add_argument("--seed-timeline", help="Optional existing timeline JSON to verify & repair")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    has_seed = bool(args.seed_timeline)
    with open(args.seed_timeline or args.cuts) as f:
        shots = json.load(f)

    IDX_FPS = 10.0
    print(f"match_shots: decoding ref + {len(args.sources)} sources at {IDX_FPS}fps...", flush=True)
    ref_info = get_video_info(args.ref)
    ref_frames = decode_all_frames(args.ref, IDX_FPS, out_h=80, info=ref_info)
    ref_aud = extract_bp_audio_8k(args.ref, a_idx=0)

    src_frames, src_mats, src_aud, src_info = {}, {}, {}, {}
    for p in args.sources:
        if os.path.exists(p):
            inf = get_video_info(p)
            src_info[p] = inf
            print(f"  source {os.path.basename(p)}: {inf['w']}x{inf['h']} hdr={inf['is_hdr']} eng_a=0:a:{inf['eng_a_idx']}/{inf['n_audio']}", flush=True)
            fr = decode_all_frames(p, IDX_FPS, out_h=80, info=inf)
            src_frames[p] = fr
            src_mats[p] = build_src_matrix(fr)
            src_aud[p] = extract_bp_audio_8k(p, a_idx=inf["eng_a_idx"])
    print(f"match_shots: indexed in {time.time()-t0_wall:.1f}s, matching {len(shots)} shots...", flush=True)

    out_shots = []
    prev_file, prev_t1 = None, None
    source_keys = list(src_mats.keys())

    for sh in shots:
        ref_t0 = float(sh["ref_t0"])
        ref_t1 = float(sh["ref_t1"])
        dur = float(sh.get("dur", ref_t1 - ref_t0))
        start_off = min(0.12, dur * 0.22)
        mid_off = dur * 0.50
        end_off = max(start_off, dur - min(0.12, dur * 0.22))

        ri0 = min(len(ref_frames) - 1, max(0, int(round((ref_t0 + start_off) * IDX_FPS))))
        rim = min(len(ref_frames) - 1, max(0, int(round((ref_t0 + mid_off) * IDX_FPS))))
        rie = min(len(ref_frames) - 1, max(0, int(round((ref_t0 + end_off) * IDX_FPS))))
        rv0 = frame_vec(ref_frames[ri0])
        rvm = frame_vec(ref_frames[rim])
        rve = frame_vec(ref_frames[rie])

        # Guard: pure-black / pure-white flash transition frame (zero variance -> argmax would jump to source[0]@0.0)
        is_blank_flash = (dur <= 0.65 and float(ref_frames[rim].std()) < 8.0 and prev_file is not None and prev_t1 is not None)
        if is_blank_flash:
            sim_idx = min(len(src_frames[prev_file]) - 1, max(0, int(round((prev_t1 + mid_off) * IDX_FPS))))
            tone = compute_tone_params(ref_frames[rim], src_frames[prev_file][sim_idx])
            out_shots.append({
                "idx": len(out_shots),
                "ref_t0": round(ref_t0, 4),
                "ref_t1": round(ref_t1, 4),
                "dur": round(dur, 4),
                "file": prev_file,
                "src_t0": round(float(prev_t1), 4),
                "speed": 1.0,
                "vis_score": 0.0,
                "audio_ncc": 0.0,
                "sync_method": "flash_cont",
                "tone": tone,
            })
            prev_t1 = prev_t1 + dur
            continue

        def eval_vis(sf, t_start, spd=1.0):
            s0 = sim_at(rv0, src_mats[sf], int(round((t_start + start_off * spd) * IDX_FPS)))
            sm = sim_at(rvm, src_mats[sf], int(round((t_start + mid_off * spd) * IDX_FPS)))
            se = sim_at(rve, src_mats[sf], int(round((t_start + end_off * spd) * IDX_FPS)))
            return (s0 + sm + se) / 3.0

        # Step 1: Global visual search at 1.0x speed across all sources
        off_m = max(0, int(round((mid_off - start_off) * IDX_FPS)))
        off_e = max(0, int(round((end_off - start_off) * IDX_FPS)))
        vis_best = (-1.0, source_keys[0], 0.0)
        for sf in source_keys:
            c0 = sim_curve(rv0, src_mats[sf])
            cm = sim_curve(rvm, src_mats[sf])
            ce = sim_curve(rve, src_mats[sf])
            L = len(c0) - off_e
            comb = (c0[:L] + cm[off_m:off_m + L] + ce[off_e:off_e + L]) / 3.0 if L > 2 else (c0 + cm + ce) / 3.0
            # Gentle temporal continuity tie-breaker (+0.03 within ±30s of previous shot)
            if prev_file == sf and prev_t1 is not None and len(comb) > 5:
                p_idx = int(round(prev_t1 * IDX_FPS))
                lo = max(0, p_idx - int(30 * IDX_FPS))
                hi = min(len(comb), p_idx + int(30 * IDX_FPS))
                comb_tie = comb.copy()
                comb_tie[lo:hi] += 0.03
                bi = int(np.argmax(comb_tie))
            else:
                bi = int(np.argmax(comb))
            sc = float(comb[bi])
            t_est = max(0.0, bi / IDX_FPS - start_off)
            if sc > vis_best[0]:
                vis_best = (sc, sf, t_est)

        best_vis, best_file, best_t0 = vis_best
        best_spd = 1.0

        # Step 2: Global speech-bandpass audio search across all sources (for any shot >= 0.55s)
        aud_best = (0.0, best_file, best_t0)
        if dur >= 0.55:
            for sf in source_keys:
                nc, at = audio_ncc_search(ref_aud, src_aud[sf], ref_t0, dur)
                if nc > aud_best[0]:
                    aud_best = (nc, sf, at)

        # Step 3: Dual-lock decision (audio+visual lock for dialogue, with L-cut/J-cut guardrail!)
        ncc, aud_file, aud_t = aud_best
        final_file, final_t0, final_vis, sync_method = best_file, best_t0, best_vis, "visual"

        if ncc >= 0.42:
            aud_vis = eval_vis(aud_file, aud_t, 1.0)
            # Accept global speech-band audio lock unless visual strongly proves an L-cut/J-cut
            is_lcut = (best_vis >= 0.78 and (best_vis - aud_vis) > 0.28 and (aud_file != best_file or abs(aud_t - best_t0) > 1.5))
            if not is_lcut and (aud_vis >= 0.30 or ncc >= 0.55):
                final_file, final_t0, final_vis, sync_method = aud_file, aud_t, aud_vis, "audio+visual"
        elif dur >= 0.45:
            # Local audio refinement (±0.35s) around visual match
            loc_ncc, loc_t = audio_ncc_search(ref_aud, src_aud[best_file], ref_t0, dur, center_t=best_t0, window_s=0.35)
            if loc_ncc >= 0.32:
                loc_vis = eval_vis(best_file, loc_t, 1.0)
                if loc_vis >= max(0.35, best_vis - 0.08):
                    final_t0, final_vis, ncc, sync_method = loc_t, loc_vis, loc_ncc, "audio+visual"

        # Step 4: Continuity fill for silent reaction shots sandwiched inside a continuous audio-locked scene
        # (Already handled naturally by visual search + continuity tie-breaker)

        sim_idx = min(len(src_frames[final_file]) - 1, max(0, int(round((final_t0 + mid_off * best_spd) * IDX_FPS))))
        tone = compute_tone_params(ref_frames[rim], src_frames[final_file][sim_idx])

        prev_file = final_file
        prev_t1 = final_t0 + dur * best_spd

        out_shots.append({
            "idx": len(out_shots),
            "ref_t0": round(ref_t0, 4),
            "ref_t1": round(ref_t1, 4),
            "dur": round(dur, 4),
            "file": final_file,
            "src_t0": round(float(final_t0), 4),
            "speed": round(float(best_spd), 3),
            "vis_score": round(float(final_vis), 3),
            "audio_ncc": round(float(ncc), 4),
            "sync_method": sync_method,
            "tone": tone,
        })


    # Step 4 (general post-pass): Sandwiched-shot continuity bridge.
    # If shot i-1 and shot i+1 are both audio-locked in the same file and their gap matches shot i's duration (±0.20s),
    # shot i is part of the same continuous movie take (e.g. a silent reaction shot) -> bridge directly!
    bridged = 0
    for i in range(1, len(out_shots) - 1):
        cur = out_shots[i]
        if cur["sync_method"] == "audio+visual":
            continue
        prv, nxt = out_shots[i - 1], out_shots[i + 1]
        if prv["file"] == nxt["file"] and prv["sync_method"] == "audio+visual" and nxt["sync_method"] == "audio+visual":
            prv_end = prv["src_t0"] + prv["dur"] * prv["speed"]
            gap = nxt["src_t0"] - prv_end
            if abs(gap - cur["dur"]) <= 0.20:
                cur["file"] = prv["file"]
                cur["src_t0"] = round(prv_end, 4)
                cur["speed"] = 1.0
                cur["sync_method"] = "bridge"
                # Recompute tone for bridged shot
                mid_off = cur["dur"] * 0.50
                rim = min(len(ref_frames) - 1, max(0, int(round((cur["ref_t0"] + mid_off) * IDX_FPS))))
                sim_idx = min(len(src_frames[cur["file"]]) - 1, max(0, int(round((cur["src_t0"] + mid_off) * IDX_FPS))))
                cur["tone"] = compute_tone_params(ref_frames[rim], src_frames[cur["file"]][sim_idx])
                bridged += 1
    # Step 4b (general post-pass): Backward continuity bridge for short pre-scene lead-in shots
    for i in range(len(out_shots) - 1):
        cur, nxt = out_shots[i], out_shots[i + 1]
        if cur["sync_method"] == "visual" and cur["dur"] <= 0.70 and cur["audio_ncc"] < 0.25 and cur["vis_score"] < 0.60:
            if nxt["sync_method"] == "audio+visual" and nxt["src_t0"] >= cur["dur"]:
                cand_t0 = nxt["src_t0"] - cur["dur"]
                nf = nxt["file"]
                mid_off = cur["dur"] * 0.50
                rim = min(len(ref_frames) - 1, max(0, int(round((cur["ref_t0"] + mid_off) * IDX_FPS))))
                rvm_c = frame_vec(ref_frames[rim])
                cand_vis = sim_at(rvm_c, src_mats[nf], int(round((cand_t0 + mid_off) * IDX_FPS)))
                if cand_vis >= 0.30 or (cur["file"] != nf and cand_vis >= cur["vis_score"] - 0.20):
                    cur["file"] = nf
                    cur["src_t0"] = round(cand_t0, 4)
                    cur["speed"] = 1.0
                    cur["vis_score"] = round(float(cand_vis), 3)
                    cur["sync_method"] = "bridge"
                    sim_idx = min(len(src_frames[nf]) - 1, max(0, int(round((cand_t0 + mid_off) * IDX_FPS))))
                    cur["tone"] = compute_tone_params(ref_frames[rim], src_frames[nf][sim_idx])
                    bridged += 1
    if bridged:
        print(f"match_shots: bridged {bridged} reaction/lead-in shot(s) continuously", flush=True)

    # Step 5 (general post-pass): Sub-shot audio jump-cut auto-splitter.
    # Catches invisible same-location jump cuts (trimmed pauses or skipped dialogue inside one scene)
    # that visual cut detectors cannot see. Splits long audio-locked shots whenever speech offset jumps > 0.25s.
    split_shots = []
    n_splits = 0
    for sh in out_shots:
        if sh["sync_method"] != "audio+visual" or sh["dur"] < 3.0:
            split_shots.append(sh)
            continue
        sf = sh["file"]
        sa = src_aud[sf]
        t_start, t_end = sh["ref_t0"], sh["ref_t1"]
        cur_off = sh["src_t0"] - t_start
        # Scan 1.8s windows every 1.0s
        win_obs = []
        wt = t_start
        while wt + 1.4 <= t_end:
            w = min(1.8, t_end - wt)
            nc, at = audio_ncc_search(ref_aud, sa, wt, w)
            win_obs.append((wt, w, nc, at - wt))
            wt += 1.0
        # Detect offset segments where high-confidence NCC jumps by > 0.25s
        segs = [(t_start, cur_off)]
        last_off = cur_off
        last_good_t = t_start
        for (wt, w, nc, off) in win_obs:
            if nc >= 0.55 and abs(off - last_off) > 0.25:
                # Refine split point between last_good_t and wt+w using 0.6s audio windows
                lo_t = max(t_start + 0.3, last_good_t)
                hi_t = min(t_end - 0.3, wt + w * 0.5)
                best_split = 0.5 * (lo_t + hi_t)
                best_diff = -1e9
                probe_t = lo_t
                while probe_t <= hi_t:
                    # Score: left matches last_off, right matches off
                    n_l, _ = audio_ncc_search(ref_aud, sa, max(t_start, probe_t - 0.6), 0.6, center_t=max(0.0, probe_t - 0.6 + last_off), window_s=0.08)
                    n_r, _ = audio_ncc_search(ref_aud, sa, probe_t, min(0.6, t_end - probe_t), center_t=max(0.0, probe_t + off), window_s=0.08)
                    if (n_l + n_r) > best_diff:
                        best_diff = n_l + n_r
                        best_split = probe_t
                    probe_t += 0.10
                if best_split - segs[-1][0] >= 0.45 and (t_end - best_split) >= 0.45:
                    segs.append((round(best_split, 4), off))
                    last_off = off
                    n_splits += 1
            if nc >= 0.55 and abs(off - last_off) <= 0.15:
                last_good_t = wt + w * 0.5
        if len(segs) == 1:
            split_shots.append(sh)
        else:
            for si_idx, (st0, soff) in enumerate(segs):
                st1 = segs[si_idx + 1][0] if si_idx + 1 < len(segs) else t_end
                sdur = st1 - st0
                ssrc = max(0.0, st0 + soff)
                mid_off = sdur * 0.50
                rim = min(len(ref_frames) - 1, max(0, int(round((st0 + mid_off) * IDX_FPS))))
                sim_idx = min(len(src_frames[sf]) - 1, max(0, int(round((ssrc + mid_off) * IDX_FPS))))
                rvm_s = frame_vec(ref_frames[rim])
                svis = sim_at(rvm_s, src_mats[sf], sim_idx)
                sncc, _ = audio_ncc_search(ref_aud, sa, st0, min(sdur, 2.0), center_t=ssrc, window_s=0.10)
                stone = compute_tone_params(ref_frames[rim], src_frames[sf][sim_idx])
                split_shots.append({
                    "idx": 0,
                    "ref_t0": round(st0, 4),
                    "ref_t1": round(st1, 4),
                    "dur": round(sdur, 4),
                    "file": sf,
                    "src_t0": round(ssrc, 4),
                    "speed": 1.0,
                    "vis_score": round(float(svis), 3),
                    "audio_ncc": round(float(sncc), 4),
                    "sync_method": "audio+visual",
                    "tone": stone,
                })
    if n_splits:
        print(f"match_shots: auto-split {n_splits} invisible audio jump-cut(s) -> {len(split_shots)} shots", flush=True)
    for k, s in enumerate(split_shots):
        s["idx"] = k
        if s.get("sync_method") == "flash_cont" and k > 0:
            prv = split_shots[k - 1]
            s["file"] = prv["file"]
            s["src_t0"] = round(prv["src_t0"] + prv["dur"] * prv["speed"], 4)
    out_shots = split_shots

    # Step 6: Repair low visual-confidence matches using local feature matching.
    from visual_repair import repair_low_visual

    def _repair_visual(s, p, ct):
        vals = []
        for q in (0.2, 0.5, 0.8):
            ri = min(len(ref_frames) - 1, max(0, int(round((s["ref_t0"] + q * s["dur"]) * IDX_FPS))))
            vals.append(sim_at(frame_vec(ref_frames[ri]), src_mats[p],
                               int(round((ct + q * s["dur"]) * IDX_FPS))))
        return float(np.mean(vals))

    if not has_seed:
        out_shots = repair_low_visual(out_shots, ref_frames, src_frames, IDX_FPS,
                                      compute_tone_params, _repair_visual)

    with open(args.out, "w") as f:
        json.dump(out_shots, f, indent=2)
    low = [s["idx"] for s in out_shots if s["vis_score"] < 0.50 and s["sync_method"] != "audio+visual"]
    aud_cnt = sum(1 for s in out_shots if s["sync_method"] == "audio+visual")
    print(f"match_shots: DONE {len(out_shots)} shots (audio+vis={aud_cnt}, low_vis_non_aud={len(low)} {low}) in {time.time()-t0_wall:.1f}s -> {args.out}")

if __name__ == "__main__":
    main()
