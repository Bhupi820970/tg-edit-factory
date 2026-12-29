#!/usr/bin/env python3
"""Repair low-similarity matches with crop-invariant local feature matching.
Search is restricted to the nearby movie scene, where an audio match may follow a
different camera angle (L-cut/J-cut). A replacement must agree on several frames.
"""
import cv2
import numpy as np

def feature_engine():
    cv2.setNumThreads(2)
    return cv2.SIFT_create(nfeatures=300), cv2.BFMatcher(cv2.NORM_L2)

def features(sift, rgb, ref=False):
    if ref:
        im = cv2.resize(rgb, (192, 192), interpolation=cv2.INTER_CUBIC)
    else:
        h, w = rgb.shape[:2]
        im = cv2.resize(rgb, (int(round(w * 120 / h)), 120), interpolation=cv2.INTER_CUBIC)
    g = cv2.cvtColor(im, cv2.COLOR_RGB2GRAY)
    g = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4)).apply(g)
    return sift.detectAndCompute(g, None)

def feature_score(matcher, a, b):
    ka, da = a
    kb, db = b
    if da is None or db is None or len(da) < 6 or len(db) < 6:
        return 0
    pairs = matcher.knnMatch(da, db, k=2)
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < 0.72 * p[1].distance]
    if len(good) < 6:
        return 0
    src = np.float32([ka[m.queryIdx].pt for m in good])
    dst = np.float32([kb[m.trainIdx].pt for m in good])
    _, mask = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=5.0)
    return int(mask.sum()) if mask is not None else 0

def repair_low_visual(shots, ref_frames, src_frames, idx_fps, tone_fn, visual_fn):
    sift, matcher = feature_engine()
    src_cache, ref_cache = {}, {}

    def at(t, arr):
        return min(len(arr) - 1, max(0, int(round(t * idx_fps))))

    def sf(p, t):
        i = at(t, src_frames[p])
        key = (p, i)
        if key not in src_cache:
            src_cache[key] = features(sift, src_frames[p][i])
        return src_cache[key]

    def rf(t):
        i = at(t, ref_frames)
        if i not in ref_cache:
            ref_cache[i] = features(sift, ref_frames[i], ref=True)
        return ref_cache[i]

    repaired = 0
    for k, s in enumerate(shots):
        if s.get("sync_method") in ("flash_cont", "montage_hero"):
            continue
        if float(s.get("vis_score", 0)) >= 0.28 or s["dur"] < 0.45:
            continue
        p = s["file"]
        dur = float(s["dur"])
        qs = [dur * 0.2, dur * 0.5, dur * 0.8]
        refs = [rf(s["ref_t0"] + q) for q in qs]

        def scores(t):
            return [feature_score(matcher, refs[j], sf(p, t + qs[j])) for j in range(3)]

        current = scores(s["src_t0"])
        if min(current) >= 10:
            continue

        # Center the local search on the current match; also include neighboring
        # movie positions, which often bracket a skipped insert shot.
        lo = max(0.0, s["src_t0"] - 8.0)
        hi = min(len(src_frames[p]) / idx_fps - dur, s["src_t0"] + 8.0)
        for nb in (k - 1, k + 1):
            if 0 <= nb < len(shots) and shots[nb]["file"] == p:
                predicted = shots[nb]["src_t0"] + (s["ref_t0"] - shots[nb]["ref_t0"])
                if abs(predicted - s["src_t0"]) <= 20:
                    lo = max(0.0, min(lo, predicted - 1.0))
                    hi = min(len(src_frames[p]) / idx_fps - dur, max(hi, predicted + 1.0))

        coarse = []
        for t in np.arange(lo, hi + 1e-6, 0.4):
            sc = feature_score(matcher, refs[1], sf(p, float(t) + qs[1]))
            coarse.append((sc, float(t)))
        coarse.sort(reverse=True)

        best = None
        tested = set()
        for sc, t in coarse[:5]:
            if sc < 12:
                continue
            for d in (-0.2, -0.1, 0.0, 0.1, 0.2):
                ct = round(max(0.0, t + d), 4)
                if ct in tested:
                    continue
                tested.add(ct)
                cand = scores(ct)
                val = float(np.mean(cand))
                if min(cand) >= 10 and (best is None or val > best[0]):
                    best = (val, ct, cand)
        if best is None:
            continue
        val, ct, cand = best
        if val < 16 or val < max(8.0, float(np.mean(current)) * 2.5):
            continue

        # Never introduce a repeated section of the immediately preceding shot.
        if k > 0 and shots[k - 1]["file"] == p:
            prev = shots[k - 1]
            pe = prev["src_t0"] + prev["dur"] * prev.get("speed", 1.0)
            old_overlap = min(pe, s["src_t0"] + dur) - max(prev["src_t0"], s["src_t0"])
            new_overlap = min(pe, ct + dur) - max(prev["src_t0"], ct)
            if new_overlap > 0.08:
                continue

        new_vis = float(visual_fn(s, p, ct))
        if new_vis < float(s.get("vis_score", 0)) + 0.08:
            continue
        print(f"match_shots: visual repair shot #{s['idx']} "
              f"{s['src_t0']:.2f} -> {ct:.2f} (features {np.mean(current):.1f} -> {val:.1f})", flush=True)
        s["src_t0"] = round(ct, 4)
        s["speed"] = 1.0
        s["vis_score"] = round(new_vis, 3)
        s["sync_method"] = "visual_repair"
        rim = at(s["ref_t0"] + dur * 0.5, ref_frames)
        sim = at(ct + dur * 0.5, src_frames[p])
        s["tone"] = tone_fn(ref_frames[rim], src_frames[p][sim])
        repaired += 1

    if repaired:
        print(f"match_shots: repaired {repaired} low-visual shot(s)", flush=True)
    return shots
