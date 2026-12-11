"""v3 render core: fixed video box + hook box on top, face-safe moderate crop, whisper-verified clips,
subtitle-text captions timed by whisper words, ducked music, QA. Plans are data only."""
import os, re, json, subprocess, statistics, difflib
import numpy as np
from common import log, note, run, norm, ROOT
import render as R

CW, CH, FPS = 2160, 3840, 60
WORK = R.WORK
SR = 48000
YUNET = os.path.join(ROOT, "models", "face_detection_yunet_2023mar.onnx")
QA = {"blocks": [], "sync": [], "faces": {}, "layout": {}, "audio": {}}

# ---------------- layout ----------------
def layout_for(mode):
    if mode == "zoom_crop":
        bw, bh = 1800, 2250                       # 4:5 box
    else:
        bw, bh = 2040, 1148                       # 16:9 box (no crop)
    bx = (CW - bw) // 2
    by = int(CH * 0.46 - bh / 2) // 2 * 2
    return {"bw": bw, "bh": bh, "bx": bx, "by": by}

# ---------------- audio / whisper ----------------
def pcm(src, start, dur, sr=16000, ch=1, af=None):
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{max(0, start):.3f}", "-i", src, "-t", f"{dur:.3f}", "-map", "0:a:0", "-vn"]
    if af: cmd += ["-af", af]
    cmd += ["-ac", str(ch), "-ar", str(sr), "-f", "f32le", "-"]
    a = np.frombuffer(subprocess.run(cmd, capture_output=True, timeout=300).stdout, np.float32)
    return a.reshape(-1, ch) if ch > 1 else a

_M = {}
def words_of(arr, model="small.en"):
    from faster_whisper import WhisperModel
    if model not in _M:
        _M[model] = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=os.cpu_count())
    segs, _ = _M[model].transcribe(arr, word_timestamps=True, vad_filter=True, beam_size=3, language="en",
                                   condition_on_previous_text=False, vad_parameters={"min_silence_duration_ms": 300})
    return [(float(w.start), float(w.end), norm(w.word)) for s in segs for w in (s.words or []) if norm(w.word)]

def toks(s):
    return [t for t in norm(s).split() if t]

def find_seq(exp, ws, last=False, lo=0):
    """best in-order fuzzy match of expected tokens inside whisper words -> (ratio, i_first, i_last)"""
    from rapidfuzz import fuzz
    best = (0.0, None, None)
    n = len(exp)
    for j in range(lo, len(ws)):
        k, got, first, lastm = j, 0, None, None
        for e in exp:
            for q in range(k, min(len(ws), k + 3)):
                if fuzz.ratio(e, ws[q][2]) >= 80:
                    got += 1; first = q if first is None else first; lastm = q; k = q + 1; break
        r = got / max(1, n)
        if first is not None and (r > best[0] + 1e-9 or (last and abs(r - best[0]) < 1e-9 and r > 0)):
            best = (r, first, lastm)
    return best

# ---------------- subtitle matching ----------------
def sub_cands(L, text, ap, win=240):
    from rapidfuzz import fuzz
    c = norm(text); out = {}
    for i, (a, b, t) in enumerate(L):
        if ap is not None and not (ap - win <= a <= ap + win): continue
        for k in (1, 2):
            if i + k > len(L): break
            if k == 2 and L[i + 1][0] - L[i][1] > 2.5: continue
            txt = norm(" ".join(x[2] for x in L[i:i + k]))
            sc = fuzz.ratio(c, txt)
            if len(txt) > len(c) and len(c) >= 6: sc = max(sc, fuzz.partial_ratio(c, txt) - 3)
            key = (i, i + k - 1)
            if sc >= 80 and sc > out.get(key, 0): out[key] = sc
    return [(sc, a, b) for (a, b), sc in out.items()]

def match_block(src, L, start_txt, end_txt, ap, pad, cap):
    """returns dict(st, en, words_clip, caption_tokens, verified, ...) or None. never pads with filler."""
    S = sub_cands(L, start_txt, ap); E = sub_cands(L, end_txt, ap) if end_txt else S
    pairs = []
    for s1, a1, b1 in S:
        for s2, a2, b2 in E:
            if b2 < a1: continue
            if L[b2][1] - L[a1][0] > cap + 4: continue
            dist = abs(L[a1][0] - ap) if ap is not None else 0
            pairs.append((-(s1 + s2), dist, a1, b1, a2, b2, s1, s2))
    pairs.sort()
    tried = []
    for p, (pa, pb) in [(p, w) for p in pairs[:4] for w in ((2.0, 2.0), (0.8, 1.0))]:
        _, _, a1, b1, a2, b2, s1, s2 = p
        t0, t1 = max(0.0, L[a1][0] - pa), L[b2][1] + pb
        arr = pcm(src, t0, t1 - t0)
        ws = words_of(arr)
        es, ee = toks(start_txt), toks(end_txt or start_txt)
        rs, i0, _ = find_seq(es, ws)
        if end_txt:
            re_, _, j1 = find_seq(ee, ws, last=True, lo=i0 or 0) if i0 is not None else (0, None, None)
        else:
            re_, j1 = rs, find_seq(es, ws)[2]
        ok = rs >= 0.6 and re_ >= 0.6 and i0 is not None and j1 is not None and j1 >= i0
        tried.append({"s1": s1, "s2": s2, "t": round(L[a1][0], 1), "wv_s": round(rs, 2), "wv_e": round(re_, 2)})
        if not ok: continue
        st = t0 + ws[i0][0] - float(pad[0]); en = t0 + ws[j1][1] + float(pad[-1])
        if en - st > cap: en = st + cap
        caption = []
        for x in L[a1:b2 + 1]:
            caption += [w for w in re.sub(r"^\s*-\s*|\s-\s", " ", x[2]).split() if norm(w)]
        heard = " ".join(w[2] for w in ws if t0 + w[0] >= st - 0.05 and t0 + w[1] <= en + 0.05)
        return {"st": st, "en": en, "ws": [(t0 + a - st, t0 + b - st, w) for a, b, w in ws], "caption": caption,
                "tried": tried, "verified": True, "matched": " / ".join(x[2] for x in L[a1:b2 + 1])[:300], "heard": heard[:300]}
    return {"verified": False, "tried": tried, "npairs": len(pairs)}

def align(caption, ws, dur):
    """subtitle words get whisper times (forced-alignment style), gaps interpolated."""
    a = [norm(w) for w in caption]; b = [w[2] for w in ws]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    t = [None] * len(a)
    for blk in sm.get_matching_blocks():
        for q in range(blk.size): t[blk.a + q] = (ws[blk.b + q][0], ws[blk.b + q][1])
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "replace" and i2 - i1 == j2 - j1:
            for q in range(i2 - i1): t[i1 + q] = (ws[j1 + q][0], ws[j1 + q][1])
    known = [i for i, x in enumerate(t) if x]
    n_interp = len(a) - len(known)
    if not known: return [], n_interp
    for i in range(len(a)):
        if t[i]: continue
        prv = max([k for k in known if k < i], default=None); nxt = min([k for k in known if k > i], default=None)
        if prv is not None and nxt is not None:
            g0, g1 = t[prv][1], t[nxt][0]; span = nxt - prv
            s = g0 + (g1 - g0) * (i - prv - 1 + 0.0) / max(1, span - 1) if span > 1 else g0
            t[i] = (s, s + max(0.12, (g1 - g0) / max(1, span - 1)))
        elif prv is not None:
            s = t[prv][1] + 0.05 * (i - prv); t[i] = (s, s + 0.25)
        else:
            s = t[nxt][0] - 0.3 * (nxt - i); t[i] = (s, s + 0.25)
    out = [(max(0, x[0]), min(dur, max(x[1], x[0] + 0.1)), w) for x, w in zip(t, caption) if -0.05 <= x[0] < dur - 0.05]
    return out, n_interp

def sync_check(src, st, d, caps):
    """independent second whisper pass (base.en, padded window) -> median |caption start - spoken start| in ms"""
    try:
        pre = min(1.5, st)
        ws = [(a - pre, b - pre, w) for a, b, w in words_of(pcm(src, st - pre, d + 3.0), "base.en") if -0.3 <= a - pre <= d]
        a = [norm(w) for _, _, w in caps]; b = [w[2] for w in ws]
        sm = difflib.SequenceMatcher(None, a, b, autojunk=False); d = []
        for blk in sm.get_matching_blocks():
            for q in range(blk.size): d.append(abs(caps[blk.a + q][0] - ws[blk.b + q][0]) * 1000)
        return (round(statistics.median(d)), len(d)) if d else (None, 0)
    except Exception as e:
        note(stage="sync", err=type(e).__name__); return (None, 0)

# ---------------- faces / shots / windows ----------------
_FD = None
def detect(img):
    global _FD
    import cv2
    h, w = img.shape[:2]
    if _FD is None: _FD = cv2.FaceDetectorYN.create(YUNET, "", (w, h), 0.6, 0.3, 5000)
    _FD.setInputSize((w, h))
    _, f = _FD.detect(img)
    return [] if f is None else [tuple(float(v) for v in r[:4]) for r in f if r[14] >= 0.6]

def content_rect(src, start, dur, sw, sh):
    r = subprocess.run(["ffmpeg", "-ss", f"{start:.2f}", "-i", src, "-t", f"{min(dur, 6):.2f}", "-vf", "cropdetect=limit=20:round=2:reset=0",
                        "-an", "-f", "null", "-"], capture_output=True, text=True, timeout=120).stderr
    m = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", r)
    if m:
        cw, ch, cx, cy = (int(x) for x in m[-1])
        if ch < sh - 12 and ch > sh * 0.5: return (sw, ch, 0, cy)
    return (sw, sh, 0, 0)

def analyse(src, start, dur, rect):
    """sample 5 fps: shot cuts + faces (in content coords)"""
    import cv2
    cw, ch, cx, cy = rect; aw = 640; ah = int(ch * aw / cw) // 2 * 2
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-i", src, "-t", f"{dur:.3f}", "-vf",
                          f"crop={cw}:{ch}:{cx}:{cy},fps=5,scale={aw}:{ah}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                         capture_output=True, timeout=300).stdout
    n = len(raw) // (aw * ah * 3); fr = np.frombuffer(raw[:n * aw * ah * 3], np.uint8).reshape(n, ah, aw, 3)
    sc = cw / aw; samples = []; cuts = [0.0]; prev = None
    for i in range(n):
        hsv = cv2.cvtColor(fr[i], cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], None, [32, 32], [0, 180, 0, 256]); cv2.normalize(hist, hist)
        if prev is not None and cv2.compareHist(prev, hist, cv2.HISTCMP_CORREL) < 0.55: cuts.append(i / 5.0)
        prev = hist
        samples.append((i / 5.0, [(x * sc, y * sc, w * sc, h * sc) for x, y, w, h in detect(fr[i])]))
    cuts = [c for k, c in enumerate(cuts) if k == 0 or c - cuts[k - 1] >= 0.6]
    shots = [(c, cuts[k + 1] if k + 1 < len(cuts) else dur) for k, c in enumerate(cuts)]
    return shots, samples

def window(faces, cw, ch, mode, focus, box_aspect):
    """moderate crop window (x, w) at full content height that keeps every face (+ears/hair) with >=12% margin."""
    if mode != "zoom_crop": return 0, cw, "full"
    if not faces:
        w = min(cw, int(ch * box_aspect)) // 2 * 2
        x = {"left": 0, "right": cw - w}.get(focus, (cw - w) // 2); return x, w, "noface"
    lo = min(f[0] - 0.25 * f[2] for f in faces); hi = max(f[0] + 1.25 * f[2] for f in faces)
    for asp in (box_aspect, 0.9, 1.0, 1.15, 1.3, 1.5, 99):
        w = min(cw, int(ch * asp)) // 2 * 2
        m = 0.12 * w
        if hi - lo + 2 * m <= w or w >= cw:
            c = (lo + hi) / 2
            if focus == "left": c = lo - m + w / 2
            elif focus == "right": c = hi + m - w / 2
            x = int(min(max(c - w / 2, 0), cw - w)) // 2 * 2
            return x, w, ("4:5" if asp == box_aspect else f"{asp:.2f}" if w < cw else "full")
    return 0, cw, "full"

def box_segment(src, start, dur, sw, sh, mode, focus, L, grade, sharp, out, tag):
    """render one source span into the fixed box (bw x bh); per shot window; blur fill inside the box only."""
    bw, bh = L["bw"], L["bh"]; asp = bw / bh
    rect = content_rect(src, start, dur, sw, sh); cw, ch, cx, cy = rect
    shots, samples = analyse(src, start, dur, rect)
    parts, info = [], []
    for k, (a, b) in enumerate(shots):
        fs = [f for t, ff in samples if a <= t < b for f in ff]
        x, w, kind = window(fs, cw, ch, mode, focus, asp)
        sc = min(bw / w, bh / ch); fw_, fh_ = w * sc, ch * sc; ox, oy = (bw - fw_) / 2, (bh - fh_) / 2
        viol = sum(1 for f in fs if f[0] - 0.05 * f[2] < x or f[0] + 1.05 * f[2] > x + w)
        info.append({"t0": a, "t1": b, "x": x, "w": w, "kind": kind, "faces": len(fs), "cut_faces": viol,
                     "map": (x, sc, ox, oy), "samples": [(t, ff) for t, ff in samples if a <= t < b]})
        p = os.path.join(WORK, f"{tag}_{k}.mp4"); parts.append(p)
        vf = (f"crop={cw}:{ch}:{cx}:{cy},crop={w}:{ch}:{x}:0,setsar=1,split[a][b];"
              f"[a]scale={bw // 4}:{bh // 4}:force_original_aspect_ratio=increase,crop={bw // 4}:{bh // 4},boxblur=12:2,eq=brightness=-0.10,scale={bw}:{bh}[bg];"
              f"[b]scale={int(fw_) // 2 * 2}:{int(fh_) // 2 * 2}:flags=lanczos[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2{grade},"
              f"unsharp=5:5:{sharp:.2f}:5:5:0.0,fps={FPS},format=yuv420p")
        run(["ffmpeg", "-y", "-v", "error", "-ss", f"{start + a:.3f}", "-i", src, "-t", f"{b - a:.3f}", "-filter_complex", vf,
             "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", out if len(shots) == 1 else p])
    if len(shots) > 1:
        R.assemble(parts, out)
        for p in parts: os.remove(p)
    return info

# ---------------- main build ----------------
def build(srcs, song, plan, cat_entry, out_path):
    QA.update({"blocks": [], "sync": [], "faces": {}, "layout": {}, "audio": {}})
    audio = plan.get("audio") or {}
    dlg_db = float(audio.get("dialogue_db", -18)); mon_db = float(audio.get("montage_db", -3))
    effects = set(plan.get("effects") or [])
    mode = plan.get("frame_mode") if plan.get("frame_mode") == "zoom_crop" else "letterbox"
    L = layout_for(mode); bw, bh, bx, by = L["bw"], L["bh"], L["bx"], L["by"]
    QA["layout"] = {"mode": mode, "box": [bx, by, bw, bh]}
    infos, subs = {}, {}
    for k, p in srcs.items():
        info, w, h = R.probe(p)
        if not (h >= 1080 or w >= 1920): log("Q:low"); raise RuntimeError("low res")
        infos[k] = (info, w, h)
    log("Q:ok")
    def key(ep): return str(ep) if (ep is not None and str(ep) in srcs) else ("main" if "main" in srcs else next(iter(srcs)))
    def subs_of(k):
        if k not in subs: subs[k] = R.get_subs(srcs[k], infos[k][0], plan)
        return subs[k]
    grade = plan.get("grade") or ""
    sharp = min(1.5, max(0.0, float(plan.get("sharpen", 0.6))))
    # ---- dialogue blocks
    clips = []
    for s in sorted(plan["scenes"], key=lambda s: s["order"]):
        k = key(s.get("episode")); Ls = subs_of(k)
        ap = R.ts(s["approx_time"]) if s.get("approx_time") else None
        cap = float(s.get("max_clip_sec") or 15)
        m = match_block(srcs[k], Ls, s["dialogue_start_text"], s.get("dialogue_end_text"), ap, s.get("pad") or [0.2, 0.35], cap)
        q = {"order": s["order"], "expected": (s["dialogue_start_text"] + " ... " + (s.get("dialogue_end_text") or ""))[:200],
             "verified": m["verified"], "tried": m.get("tried")}
        if not m["verified"]:
            q["result"] = "FAILED_NO_MATCH"; QA["blocks"].append(q); log("M:x"); continue
        q.update({"matched": m["matched"], "heard": m["heard"], "src_t": round(m["st"], 2), "dur": round(m["en"] - m["st"], 2)})
        QA["blocks"].append(q)
        clips.append((k, s, m))
    log(f"M:{len(clips)}")
    if not clips: raise RuntimeError("no block verified")
    # ---- music + montage grid
    S = sum(m["en"] - m["st"] for _, _, m in clips)
    fb = plan.get("flashback") or {}
    Mdur = float(fb.get("duration_sec") or 10)
    total = S + Mdur
    tempo, beats, song_len = R.beats_of(song)
    song_p = plan.get("song") or {}
    drop = float(song_p.get("beat_drop_sec") if song_p.get("beat_drop_sec") is not None else (cat_entry.get("beat_drop_sec") or 0))
    offset = drop - S if fb.get("start_at") == "beat_drop" or song_p.get("start_sec") is None else float(song_p["start_sec"])
    note(stage="music", drop=drop, offset=round(offset, 2), tempo=round(tempo, 1))
    tl_beats = [b - offset for b in beats if S - 0.01 <= b - offset <= total]
    grid = tl_beats[::1 if tempo < 100 else 2] if len(tl_beats) > 2 else [S + i for i in range(int(Mdur) + 1)]
    if not grid or grid[0] > S + 0.3: grid = [S] + grid
    grid = [g for g in grid if g < total - 0.35] + [total]
    # ---- render dialogue boxes + captions + audio stems
    segs, words, shots_tl, faces_tl, dlg_windows, flashes = [], [], [], [], [], []
    dlg = np.zeros((int(total * SR) + SR, 2), np.float32)
    tpos = 0.0
    def put_audio(src, st, dur, at):
        a = pcm(src, st, dur, SR, 2, "loudnorm=I=-14:TP=-1.5:LRA=11,acompressor=threshold=-20dB:ratio=2.5:attack=10:release=150")
        a = np.array(a, np.float32)
        fr = a[: len(a) // 480 * 480].reshape(-1, 480, 2); e = np.sqrt((fr ** 2).mean(axis=(1, 2)))
        act = e[e > 10 ** (-45 / 20)]
        if len(act):
            g = 10 ** (-18 / 20) / float(np.sqrt((act ** 2).mean()))     # speech active RMS -> -18 dBFS (~-14 LUFS speech)
            a *= min(g, 0.98 / max(1e-6, float(np.abs(a).max())))
        i = int(at * SR); n = min(len(a), len(dlg) - i)
        if n > 0: dlg[i:i + n] += a[:n]
    def add_shots(info, t0, sw, sh):
        for sh_ in info:
            shots_tl.append((t0 + sh_["t0"], t0 + sh_["t1"]))
            x, sc, ox, oy = sh_["map"]
            for t, ff in sh_["samples"]:
                faces_tl.append((t0 + t, [((bx + ox + (f[0] - x) * sc) / 2, (by + oy + f[1] * sc) / 2, f[2] * sc / 2, f[3] * sc / 2) for f in ff]))
    for i, (k, s, m) in enumerate(clips):
        d = m["en"] - m["st"]; p = os.path.join(WORK, f"d{i}.mp4")
        md = "zoom_crop" if (s.get("frame_mode") or plan.get("frame_mode")) == "zoom_crop" else "letterbox"
        info = box_segment(srcs[k], m["st"], d, infos[k][1], infos[k][2], md, s.get("crop_focus") or "auto_face", L, grade, sharp, p, f"d{i}")
        segs.append(p); add_shots(info, tpos, infos[k][1], infos[k][2])
        QA["faces"][f"block{s['order']}"] = [{"kind": x["kind"], "w": x["w"], "faces": x["faces"], "cut": x["cut_faces"]} for x in info]
        caps, n_interp = align(m["caption"], m["ws"], d)
        med, nm = sync_check(srcs[k], m["st"], d, caps)
        QA["sync"].append({"block": s["order"], "median_ms": med, "n": nm, "interp": n_interp, "words": len(caps)})
        hl = {norm(x) for x in (plan.get("caption") or {}).get("highlight_words", [])}
        words += [{"t0": tpos + a, "t1": tpos + b, "word": (w.upper() if norm(w) in hl else w)} for a, b, w in caps]
        put_audio(srcs[k], m["st"], d, tpos)
        dlg_windows.append((tpos, tpos + d, 1.0))
        if s.get("transition_out") == "white_flash": flashes.append(tpos + d - 0.06)
        tpos += d
    mon_start = tpos
    # ---- montage
    moments = []
    for mm in (fb.get("moments") or []):
        if mm.get("dialogue"): continue
        t = R.ts(mm["timestamp_or_dialogue"])
        if t is not None: moments.append((key(mm.get("episode")), t))
    if not moments: moments = [(k, m["st"]) for k, _, m in clips]
    for j in range(len(grid) - 1):
        d = grid[j + 1] - grid[j]
        if d < 0.2: continue
        k, t = moments[j % len(moments)]; t += (j // len(moments)) * 2.5
        p = os.path.join(WORK, f"m{j}.mp4")
        info = box_segment(srcs[k], t, d, infos[k][1], infos[k][2], mode, "auto_face", L, grade, sharp, p, f"m{j}")
        segs.append(p); add_shots(info, tpos, infos[k][1], infos[k][2])
        QA["faces"].setdefault("montage", []).extend({"kind": x["kind"], "w": x["w"], "faces": x["faces"], "cut": x["cut_faces"]} for x in info)
        tpos += d
    total = tpos
    # ---- voiceover cues over the montage
    cue_q = []
    for c in [mm for mm in (fb.get("moments") or []) if mm.get("dialogue")]:
        k = key(c.get("episode")); Ls = subs_of(k)
        ap = R.ts(c.get("timestamp_or_dialogue") or "") if c.get("timestamp_or_dialogue") else None
        m = match_block(srcs[k], Ls, c["dialogue"], None, ap, [0.08, 0.15], 6)
        q = {"cue": c["dialogue"][:80], "verified": m["verified"], "tried": m.get("tried")}
        if m["verified"]:
            d = m["en"] - m["st"]
            at = min(max(mon_start + 0.5, (tl_beats[1] if len(tl_beats) > 1 else mon_start + 1.0)), max(mon_start, total - d - 0.3))
            put_audio(srcs[k], m["st"], d, at)
            caps, _ = align(m["caption"], m["ws"], d)
            words += [{"t0": at + a, "t1": at + b, "word": w.upper()} for a, b, w in caps]
            dlg_windows.append((at, at + d, 0.6)); q.update({"heard": m["heard"], "at": round(at, 2)})
            log("VO:ok")
        else:
            log("VO:x")
        cue_q.append(q)
    QA["voiceover"] = cue_q
    tl = os.path.join(WORK, "box_tl.mp4"); R.assemble(segs, tl); log("C:ok")
    for p in segs: os.remove(p)
    # ---- audio mix (numpy): music envelope with 150 ms ramps
    n = int(total * SR); dlg_ = dlg[:n]
    mus = pcm(song, max(0, offset), total + 1, SR, 2)
    if offset < 0: mus = np.concatenate([np.zeros((int(-offset * SR), 2), np.float32), mus])
    mus = np.array(mus[:n], np.float32)
    if len(mus) < n: mus = np.concatenate([mus, np.zeros((n - len(mus), 2), np.float32)])
    t = np.arange(n) / SR; wgt = np.zeros(n, np.float32); rp = 0.15
    for a, b, kk in dlg_windows:
        r = np.clip(np.minimum((t - (a - rp)) / rp, ((b + rp) - t) / rp), 0, 1) * kk
        wgt = np.maximum(wgt, r)
    gdb = mon_db + (dlg_db - mon_db) * wgt
    env = (10 ** (gdb / 20)).astype(np.float32)
    env *= np.clip(t / 0.4, 0, 1) * np.clip((total - t) / 1.2, 0, 1)
    dm0 = wgt >= 0.999
    if dm0.any():   # guarantee speech sits >= 12 dB above the ducked music
        sp = dlg_[dm0]; frs = sp[: len(sp) // 480 * 480].reshape(-1, 480, 2); ee = np.sqrt((frs ** 2).mean(axis=(1, 2)))
        act = ee[ee > 10 ** (-45 / 20)]
        if len(act):
            d_db = 20 * np.log10(float(np.sqrt((act ** 2).mean())) + 1e-9)
            m_db = 20 * np.log10(float(np.sqrt(((mus[dm0] * env[dm0, None]) ** 2).mean())) + 1e-9)
            extra = min(0.0, (d_db - 12) - m_db)
            env *= (10 ** (extra * wgt / 20)).astype(np.float32)
            QA["audio_fix_db"] = round(extra, 1)
    mus *= env[:, None]
    def rms_db(x):
        if len(x) >= 480:
            fr = x[: len(x) // 480 * 480].reshape(-1, 480, x.shape[1]); e = np.sqrt((fr ** 2).mean(axis=(1, 2)))
            e = e[e > 10 ** (-60 / 20)]
            if len(e): return round(float(20 * np.log10(np.sqrt((e ** 2).mean()) + 1e-9)), 1)
        return -99.0
    dm = np.zeros(n, bool)
    for a, b, kk in dlg_windows:
        if kk >= 1: dm[int(a * SR):int(b * SR)] = True
    mm_ = ~dm
    QA["audio"] = {"dialogue_rms_db": rms_db(dlg_[dm]), "music_under_dialogue_rms_db": rms_db(mus[dm]),
                   "music_montage_rms_db": rms_db(mus[mm_]) if mm_.any() else None}
    QA["audio"]["dialogue_minus_music_db"] = round(QA["audio"]["dialogue_rms_db"] - QA["audio"]["music_under_dialogue_rms_db"], 1)
    mix = dlg_ + mus
    wav = os.path.join(WORK, "mix.f32")
    mix.astype(np.float32).tofile(wav)
    # ---- captions (Skywalker look) in the lower part of the box / just below it, never over faces
    ass = os.path.join(WORK, "caps.ass"); sky = False
    lay = {"plate_x": bx // 2, "plate_y": (by + int(bh * 0.70)) // 2, "plate_w": bw // 2, "plate_h": (int(bh * 0.30) + 300) // 2}
    def faces_at(tt):
        best = min(faces_tl, key=lambda z: abs(z[0] - tt), default=(0, []))
        return best[1] if abs(best[0] - tt) < 0.5 else []
    try:
        import sys
        sys.path.insert(0, os.path.join(ROOT, "skycaps"))
        import dialogue_caps as DC
        from pathlib import Path
        import caption_rotation as CRot
        sty = CRot.STYLES.get((plan.get("caption") or {}).get("sky_style") or "P07") or CRot.STYLES["P07"]
        rr = DC.build(words, total, lay, faces_at=faces_at, out_ass=Path(ass), shots=shots_tl, style=sty)
        sky = bool(rr); log("CAP:sky" if sky else "CAP:none")
        if sky:   # readable size on the 4K canvas (same look, bigger)
            txt = open(ass).read()
            txt = re.sub(r"\\fs(\d+)", lambda m_: "\\fs" + str(round(int(m_.group(1)) * 1.7)), txt)
            txt = re.sub(r"^(Style: [^,]+,[^,]+,)(\d+)", lambda m_: m_.group(1) + str(round(int(m_.group(2)) * 1.7)), txt, flags=re.M)
            open(ass, "w").write(txt)
    except Exception as e:
        note(stage="skycaps", err=f"{type(e).__name__}: {str(e)[:300]}")
    if not sky:
        R.make_ass([(w["t0"], w["t1"], w["word"]) for w in words], "", [], "glow", bh, ass, False); log("CAP:fb")
    # ---- hook box touching the top of the video box
    th = plan.get("top_hook"); hook_in = []; hook_f = ""
    if th and th.get("text"):
        import top_hook
        png, hx, hy, hh = top_hook.make_box(th["text"], th.get("style") or "white_box_above_video", bx, by, bw, os.path.join(WORK, "tophook.png"))
        dd = th.get("duration"); en = "" if dd in (None, "full_video") else f":enable='lte(t,{float(dd):.2f})'"
        hook_in = ["-loop", "1", "-i", png]; hook_f = f"[c2][2:v]overlay={hx}:{hy}{en}:shortest=1[c3];"
        QA["layout"]["hook"] = [hx, hy, bw, hh, "gap_px", by - (hy + hh)]; log("TH:ok")
    # ---- box effects (content only): punch zoom + shake + flash on montage beats; bg/hook stay still
    fx = [b for b in tl_beats if mon_start + 0.05 <= b <= total][:60]
    zen = "+".join(f"between(t,{b:.3f},{b + 0.16:.3f})" for b in fx) or "0"
    fl = "+".join(f"between(t,{b:.3f},{b + 0.07:.3f})" for b in (fx if "beat_flash" in effects else []) + flashes) or "0"
    zw, zh = int(bw * 1.07) // 2 * 2, int(bh * 1.07) // 2 * 2
    if "zoom_on_beat" in effects and fx:
        boxfx = (f"[0:v]split=3[v0][v1][v2];[v1]scale={zw}:{zh}[vz];[v0][vz]overlay=x='-{(zw - bw) // 2}+14*sin(90*t)':y='-{(zh - bh) // 2}+10*cos(77*t)':enable='{zen}'[bx0];")
    else:
        boxfx = "[0:v]split=2[bx0][v2];"
    boxfx += f"[bx0]drawbox=c=white@0.35:t=fill:enable='{fl}'[box];"
    bg = (f"[v2]scale=540:960:force_original_aspect_ratio=increase,crop=540:960,boxblur=20:3,eq=brightness=-0.22:saturation=0.75,scale={CW}:{CH},setsar=1[bg];"
          if (plan.get("background") or "blur") != "black" else f"[v2]scale={CW}:{CH},drawbox=c=black:t=fill[bg];")
    fc = (boxfx + bg + f"[bg][box]overlay={bx}:{by}[c2];" + (hook_f if hook_f else "[c2]null[c3];") +
          f"[c3]ass={ass}:fontsdir=skycaps/remotion/public/fonts,fps={FPS},format=yuv420p[vout];"
          f"[1:a]alimiter=limit=0.95[aout]")
    run(["ffmpeg", "-y", "-v", "error", "-i", tl, "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", wav, *hook_in,
         "-filter_complex", fc, "-map", "[vout]", "-map", "[aout]", "-t", f"{total:.3f}",
         "-c:v", "libx264", "-preset", "fast", "-profile:v", "high", "-level", "5.2", "-b:v", "35M", "-maxrate", "40M", "-bufsize", "70M",
         "-g", "120", "-c:a", "aac", "-b:a", "320k", "-movflags", "+faststart", out_path])
    log("X:ok"); os.remove(tl); os.remove(wav)
    qa_frames(out_path, total, L)
    note(stage="qa", **QA)
    note(stage="render", total=round(total, 2), blocks=len(clips), montage_cuts=len(grid) - 1, tempo=round(tempo, 1))
    return total

def qa_frames(path, total, L):
    """visual QA: faces touching the box edges on frames every 2 s + contact sheet"""
    try:
        import cv2
        bw, bh, bx, by = L["bw"], L["bh"], L["bx"], L["by"]
        cut = 0; seen = 0; t = 1.0
        while t < total:
            raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1", "-vf",
                                  f"crop={bw}:{bh}:{bx}:{by},scale={bw // 2}:{bh // 2}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                                 capture_output=True).stdout
            w2, h2 = bw // 2, bh // 2
            if len(raw) >= w2 * h2 * 3:
                img = np.frombuffer(raw[:w2 * h2 * 3], np.uint8).reshape(h2, w2, 3)
                for x, y, w, h in detect(img):
                    seen += 1
                    if x < 3 or x + w > w2 - 3: cut += 1
            t += 2.0
        QA["faces"]["visual"] = {"faces_seen": seen, "touching_box_edge": cut}
        n = int(total // 2) + 1; rows = (n + 5) // 6
        run(["ffmpeg", "-y", "-v", "error", "-i", path, "-vf", f"fps=0.5,scale=360:640,tile=6x{rows}", "-frames:v", "1", "contact.png"])
    except Exception as e:
        note(stage="qa_frames", err=f"{type(e).__name__}: {str(e)[:200]}")
