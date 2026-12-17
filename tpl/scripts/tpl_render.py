"""Render a reference-style edit from a template (templates/*.json) and a shot map.
shot map item: {"src": path, "t": start_sec_in_src, "cx": 0..1 horizontal crop centre, "zoom": >=1} ; or {"src": ref_path, "t": ref_t, "ref": true}
Usage: tpl_render.py template.json shotmap.json audio.(wav|m4a) out.mp4"""
import json, os, re, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT_DIR = os.path.join(ROOT, "fonts")

def sh(cmd): subprocess.run(cmd, check=True)

def ass_c(hexrgb, a=0):
    h = hexrgb.lstrip("#"); return f"&H{a:02X}{h[4:6]}{h[2:4]}{h[0:2]}"

def ts(t):
    t = max(0, t); h = int(t // 3600); m = int(t % 3600 // 60); s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"

def esc(t): return t.replace("{", "(").replace("}", ")")

def grade_vf(g):
    vf = [f"eq=contrast={g.get('contrast',1.1)}:saturation={g.get('saturation',1)}:brightness={g.get('brightness',0)}"]
    tint = g.get("tint")
    if tint == "teal_orange": vf.append("colorbalance=rs=-0.06:bs=0.08:rh=0.08:bh=-0.06")
    elif tint == "warm": vf.append("colorbalance=rs=0.05:bs=-0.05:rm=0.04:bm=-0.03")
    vf.append("unsharp=5:5:0.6")
    if g.get("vignette"): vf.append("vignette=PI/4.5")
    return ",".join(vf)

def shot_vf(W, H, d, cx, zoom, push, shake, flash, whip, flip=False, cy=0.5):
    z0 = max(1.0, zoom); p = push or 0.0
    vf = (["hflip"] if flip else []) + [f"scale='max({W}*{z0},iw*{H}*{z0}/ih)':'max({H}*{z0},ih*{W}*{z0}/iw)':flags=lanczos,setsar=1"]
    if p: vf.append(f"scale=w='trunc(iw*(1+{p}*t/{d:.3f})/2)*2':h='trunc(ih*(1+{p}*t/{d:.3f})/2)*2':eval=frame:flags=bicubic")
    sx = "+18*sin(t*47)" if shake else ""; sy = "+12*cos(t*39)" if shake else ""
    vf.append(f"crop={W}:{H}:x='max(0,min(iw-{W},iw*{cx}-{W}/2{sx}))':y='max(0,min(ih-{H},(ih-{H})*{cy}{sy}))'")
    vf.append("setsar=1")
    if whip: vf.append("gblur=sigma=18:steps=1:enable='lt(t,0.12)'")
    if flash: vf.append("fade=t=in:st=0:d=0.14:color=white")
    return ",".join(vf)

def yavg(path, t, d, vf=""):
    """Mean luma (0-255) of 3 frames inside [t, t+d] (after optional filter)."""
    import re
    vals = []
    for k in (0.2, 0.5, 0.8):
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t + d * k:.3f}", "-i", path, "-frames:v", "1",
                            "-vf", (vf + "," if vf else "") + "scale=320:-2,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-",
                            "-f", "null", "-"], capture_output=True, text=True)
        m = re.search(r"YAVG=([\d.]+)", r.stdout)
        if m: vals.append(float(m.group(1)))
    return sum(vals) / len(vals) if vals else None

def match_eq(ref, s, m, d, gv):
    """Brightness/gamma so this shot looks as bright as the same shot in the reference (refs are already graded)."""
    if not ref or not os.path.exists(ref): return ""
    a = yavg(ref, s["t0"], d); b = yavg(m["src"], m["t"], d, gv)
    if a is None or b is None or b < 1: return ""
    g = max(0.6, min(2.2, (max(a, 4) / max(b, 4)) ** 0.85))          # gamma lifts shadows/mids without clipping highlights
    return f",eq=gamma={g:.3f}"

def word_steps(line):
    ws = line["text"].split(); return [ws[:k] + ["\x00"] + ws[k:] for k in range(1, len(ws) + 1)]

def line_text(line, words_shown, H, base):
    fs = int(base * line["size"] * 1.25 * 2.1)  # 1080-wide frame
    font = line.get("font") or None
    ws = line["text"].split()
    fs = min(fs, int(1000 / (max(1, len(line["text"])) * 0.66)))   # whole line always fits inside the frame
    vis = " ".join(ws[:words_shown]); hid = " ".join(ws[words_shown:])
    head = (f"{{\\fn{font}}}" if font else "") + f"{{\\fs{fs}}}"
    body = esc(vis) + (f"{{\\alpha&HFF&}} {esc(hid)}" if hid else "")
    return head + body


FACE_MODEL = os.path.join(os.path.dirname(ROOT), "models", "face_detection_yunet_2023mar.onnx")

def _faces(video, t, VW, VH):
    """Face boxes (x0,y0,x1,y1) in picture-band pixels at time t (YuNet). Empty list if no model/frame."""
    try:
        import cv2, numpy as np
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{max(0, t):.3f}", "-i", video, "-frames:v", "1",
                              "-vf", f"scale={VW}:{VH}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True).stdout
        if len(raw) < VW * VH * 3: return []
        img = np.frombuffer(raw[:VW * VH * 3], np.uint8).reshape(VH, VW, 3)
        det = cv2.FaceDetectorYN.create(FACE_MODEL, "", (VW, VH), 0.6, 0.3, 50)
        _, f = det.detect(img)
        out = []
        for r in (f if f is not None else []):
            x, y, w, h = [float(v) for v in r[:4]]
            out.append((x - 0.15 * w, y - 0.25 * h, x + 1.15 * w, y + 1.2 * h))   # forehead..chin with margin
        return out
    except Exception:
        return []

def _font(fs):
    from PIL import ImageFont
    f = ImageFont.truetype(os.path.join(FONT_DIR, "PlayfairDisplay.ttf"), fs)
    try: f.set_variation_by_name("Bold")
    except Exception: pass
    return f

def text_w(txt, fs):
    """Real pixel width of an upper-case caption in the bold serif (+ glow/border/pop room)."""
    try: return _font(fs).getlength(txt.upper()) * 1.06 + 2 * 14
    except Exception: return 0.62 * fs * len(txt) + 28

def kw_chunks(words, fs, maxw):
    """2-4 word chunks, broken at punctuation when possible, each one measured to fit inside the picture."""
    out, cur = [], []
    for k, w in enumerate(words):
        cur.append(w)
        left = len(words) - k - 1
        brk = len(cur) >= 4 or (len(cur) >= 2 and re.search(r"[,.?!]$", w[0]) and left != 1) or \
              (len(cur) >= 3 and left in (2, 3) and len(cur) + left > 4)
        if brk and left: out.append(cur); cur = []
    if cur: out.append(cur)
    fin = []
    for c in out:          # still too wide (long words): split further, never clip
        while c:
            n = len(c)
            while n > 1 and text_w(" ".join(x[0] for x in c[:n]), fs) > maxw: n -= 1
            fin.append(c[:n]); c = c[n:]
    return fin

def speech_align(audio, caps, end, log=print):
    """Re-time every caption word on the FINAL audio: vocals stem (demucs) -> faster-whisper word times ->
    snapped to the real voice onset/offset in the vocal energy. Unmatched words are interpolated."""
    import numpy as np, difflib, shutil
    tmp = tempfile.mkdtemp(prefix="sa"); wav = os.path.join(tmp, "a.wav")
    sh(["ffmpeg", "-y", "-v", "error", "-i", audio, "-t", f"{end:.3f}", "-ac", "2", "-ar", "44100", wav])
    voc = wav
    try:
        subprocess.run([sys.executable, "-m", "demucs", "--two-stems", "vocals", "-n", "htdemucs", "-o", tmp, wav],
                       check=True, capture_output=True, timeout=1500)
        voc = os.path.join(tmp, "htdemucs", "a", "vocals.wav")
    except Exception as e: log(f"SA:demucs-x {type(e).__name__}")
    v16 = os.path.join(tmp, "v16.wav"); sh(["ffmpeg", "-y", "-v", "error", "-i", voc, "-ac", "1", "-ar", "16000", v16])
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import tpl_sync as Y
    from tg_common import norm
    heard = Y.transcribe(v16)
    pcm = Y._pcm(v16); hop = 160; env = np.sqrt(np.convolve(pcm ** 2, np.ones(400) / 400, "same")[::hop] + 1e-12)
    floor = float(np.percentile(env, 20)); E = lambda t: env[max(0, min(len(env) - 1, int(t * 100)))]
    pk = float(np.percentile(env, 95)); gthr = max(floor * 5, 0.12 * pk)
    def onset(t):
        """voice start = the silence->voice rise nearest to the whisper time (+-0.3 s); inside running speech keep whisper."""
        i0, i1 = max(0, int((t - 0.3) * 100)), min(len(env) - 1, int((t + 0.25) * 100))
        seg = env[i0:i1 + 1] >= gthr
        rises = [i0 + j for j in range(1, len(seg)) if seg[j] and not seg[j - 1]]
        if not rises: return t
        k = min(rises, key=lambda x: abs(x / 100.0 - t))
        return k / 100.0 if abs(k / 100.0 - t) <= 0.3 else t
    def offset(t):
        i0, i1 = max(0, int((t - 0.2) * 100)), min(len(env) - 1, int((t + 0.25) * 100))
        seg = env[i0:i1 + 1]
        if len(seg) < 3: return t
        thr = max(floor * 4, 0.25 * float(seg.max()))
        for j in range(len(seg) - 1, -1, -1):
            if seg[j] >= thr: return (i0 + j + 1) / 100.0
        return t
    flat = [(ci, wi, norm(w[0])) for ci, c in enumerate(caps) for wi, w in enumerate(c["words"])]
    sm = difflib.SequenceMatcher(None, [x[2] for x in flat], [h[0] for h in heard], autojunk=False)
    got = {}
    for blk in sm.get_matching_blocks():
        for j in range(blk.size):
            ci, wi, _ = flat[blk.a + j]; h = heard[blk.b + j]
            # only trust a match close to where the template expected it (same line, not a repeat elsewhere)
            c_ = caps[ci]
            if abs(h[1] - c_["words"][wi][1]) < 0.7 and c_["t0"] - 0.6 <= h[1] <= c_["t1"] + 0.6: got[(ci, wi)] = (h[1], h[2])
    for ci, c in enumerate(caps):
        ws = c["words"]; n = len(ws)
        t = [got.get((ci, wi)) for wi in range(n)]
        for wi in range(n):
            if t[wi]: continue
            pa = next(((k, t[k]) for k in range(wi - 1, -1, -1) if t[k]), None)
            nb = next(((k, t[k]) for k in range(wi + 1, n) if t[k]), None)
            if pa and nb:
                a0, a1 = pa[1][1], nb[1][0]; f = (wi - pa[0]) / (nb[0] - pa[0]); x = a0 + (a1 - a0) * f
                t[wi] = (x, x + max(0.12, (a1 - a0) / (nb[0] - pa[0])))
            elif pa or nb:
                d = 0.32; k, (x0, x1) = pa or nb; x = x1 + (wi - k - 1) * d if pa else x0 - (k - wi) * d
                t[wi] = (x, x + d * 0.9)
            else:
                t[wi] = (ws[wi][1], ws[wi][2])
        for wi in range(n):
            a_, b_ = t[wi]
            gap = wi == 0 or a_ - t[wi - 1][1] > 0.12          # voice starts after a pause: snap to the real rise
            a2 = onset(a_) if gap else a_; b2 = offset(b_)
            if b2 <= a2 + 0.08: b2 = a2 + max(0.12, b_ - a_)
            ws[wi] = [ws[wi][0], round(a2, 3), round(b2, 3), ws[wi][3]]
        for wi in range(1, n):   # monotonic
            if ws[wi][1] < ws[wi - 1][1] + 0.05: ws[wi][1] = round(ws[wi - 1][1] + 0.05, 3)
        c["t0"], c["t1"] = ws[0][1], ws[-1][2]
    log(f"SA:words {len(flat)} matched {len(got)}")
    shutil.rmtree(tmp, ignore_errors=True)
    return caps

def _pic_rows(cat, VH):
    """Rows that really hold picture (2.39:1 films sit inside the 16:9 band with black bars): captions go inside them."""
    try:
        import cv2, numpy as np
        cap = cv2.VideoCapture(cat); n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1; acc = None
        for k in range(12):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * (k + 0.5) / 12)); ok, f = cap.read()
            if not ok: continue
            r = f.astype(float).mean(axis=2).std(axis=1); acc = r if acc is None else np.maximum(acc, r)   # bars are flat (even after the grade)
        ys = np.where(acc > 6)[0]
        return (int(ys.min()), int(ys.max()) + 1) if len(ys) else (0, VH)
    except Exception:
        return (0, VH)

def kw_place(cat, c, VW, VH, fs, tw, py=None):
    """Pick a caption spot INSIDE the picture that never covers a face: try bottom, top, then sides."""
    th = fs * 1.4; M = 60
    faces = []
    for k in (0.15, 0.5, 0.85):
        faces += _faces(cat, c["t0"] + (c["t1"] - c["t0"]) * k, VW, VH)
    p0, p1 = py or (0, VH); lo, hi = p1 - 26 - th / 2, p0 + 26 + th / 2      # inside the real picture, never on the black bars
    cands = [(VW / 2, lo), (VW / 2, hi), (VW * 0.27, lo), (VW * 0.73, lo),
             (VW * 0.27, hi), (VW * 0.73, hi), (VW / 2, p0 + (p1 - p0) * 0.62)]
    best, bo = None, 1e18
    for (x, y) in cands:
        x = min(max(x, M + tw / 2), VW - M - tw / 2)          # whole text always inside the picture
        a = (x - tw / 2, y - th / 2, x + tw / 2, y + th / 2)
        ov = sum(max(0, min(a[2], f[2]) - max(a[0], f[0])) * max(0, min(a[3], f[3]) - max(a[1], f[1])) for f in faces)
        if ov <= 0: return x, y
        if ov < bo: best, bo = (x, y), ov
    return best

def kw_events(tpl, cat, W, top, VW, VH, audio=None, end=None):
    """BiBi Dec 17: big serif words, keywords in their own colour + soft glow, white fillers.
    2-4 word chunks measured to fit the picture; every word appears on its real voice onset in the final audio,
    the chunk leaves right after the voice stops; always inside the picture, never on a face."""
    ev = []; fn = tpl.get("font", "Playfair Display"); fs = int(tpl.get("kw_size", 52)); M = 60
    caps = json.loads(json.dumps(tpl["kw_captions"]))
    if audio and os.environ.get("KW_ALIGN", "1") != "0" and not tpl.get("kw_locked"):   # locked = word times already exact on this audio
        try: caps = speech_align(audio, caps, end or tpl["duration"])
        except Exception as e: print(f"SA:err {type(e).__name__} {str(e)[:120]}")
    py = _pic_rows(cat, VH) if cat else (0, VH); print(f"KW:pic {py}")
    chunks = []
    for c in caps:
        for ch in kw_chunks(c["words"], fs, VW - 2 * M): chunks.append(ch)
    rows = []
    for n, ws in enumerate(chunks):
        a0 = ws[0][1]; e = ws[-1][2] + 0.15
        if n + 1 < len(chunks): e = min(e, chunks[n + 1][0][1] - 0.02)
        if e <= a0 + 0.1: e = a0 + 0.1
        txt = " ".join(w[0] for w in ws); tw = text_w(txt, fs)
        x, y = kw_place(cat, {"t0": a0, "t1": e}, VW, VH, fs, tw, py) if cat else (VW / 2, VH - 80)
        rows.append({"text": txt.upper(), "t0": round(a0, 3), "t1": round(e, 3), "x": round(x), "w": round(tw),
                     "words": [[w[0], w[1], w[2]] for w in ws]})
        for k in range(len(ws)):
            a = ws[k][1]; b = ws[k + 1][1] if k + 1 < len(ws) else e
            if b <= a: continue
            parts = []
            for j, (wd, _, _, col) in enumerate(ws):
                t = esc(wd.upper())
                if j > k: parts.append("{\\alpha&HFF&}" + t); continue
                pop = "{\\fscx112\\fscy112\\t(0,90,\\fscx100\\fscy100)}" if j == k else ""
                parts.append(pop + "{\\alpha&H00&\\1c" + ass_c(col) + "\\3c" + ass_c(col if col != "#FFFFFF" else "#202020") + "}" + t + "{\\fscx100\\fscy100}")
            body = " ".join(parts)
            pos = f"{{\\an5\\pos({x:.0f},{top + y:.0f})\\fn{fn}\\b1\\fs{fs}\\q2}}"
            ev.append(f"Dialogue: 1,{ts(a)},{ts(b)},Txt,,0,0,0,,{pos}{{\\bord6\\blur9\\shad0}}{body}")          # soft glow
            body2 = re.sub(r"\\3c&H[0-9A-F]+&", "", body)
            ev.append(f"Dialogue: 2,{ts(a)},{ts(b)},Txt,,0,0,0,,{pos}{{\\bord1.6\\shad3\\4c&H000000&\\3c&H101010&}}{body2}")  # crisp + drop shadow
    tpl["_kw_rows"] = rows
    return ev

def build_ass(tpl, path, cat=None, band=None, audio=None, end=None):
    W, H = tpl["size"]; base = tpl.get("cap_size", 32) * 1.0
    font = tpl.get("font", "Montserrat")
    hdr = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Glow,{font},40,&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,&H00000000,1,0,0,0,100,100,2,0,1,7,0,5,40,40,0,1
Style: Txt,{font},40,&H00F2F2F2,&H00F2F2F2,&H00101010,&H80000000,1,0,0,0,100,100,2,0,1,2.2,1.5,5,40,40,0,1
Style: Bar,Poppins,40,&H00000000,&H00000000,&H00FFFFFF,&H00FFFFFF,1,1,0,0,100,100,0,0,3,0,0,8,0,0,6,1
Style: Big,{font},120,&H00FFFFFF,&H00FFFFFF,&H00FFFFFF,&H00000000,1,0,0,0,100,100,4,0,1,8,0,5,20,20,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    def emit(t0, t1, lines, y, layer_glow=1, layer_txt=2):
        # each line positioned; glow layer (blurred coloured outline) + crisp text layer
        n = len(lines); gap = 0.066 * 1350
        for i, (ln, shown) in enumerate(lines):
            yy = y * H + (i - (n - 1) / 2) * gap * max(1.0, ln["size"])
            txt = line_text(ln, shown, H, base)
            pos = f"{{\\an5\\pos({W/2:.0f},{yy:.0f})}}"
            g = ln.get("glow") or ln["color"]
            ev.append(f"Dialogue: {layer_txt},{ts(t0)},{ts(t1)},Txt,,0,0,0,,{pos}{{\\1c{ass_c(ln['color'] if ln['color']!='#FFFFFF' else '#FFFFFF')}\\3c&H101010&}}{txt}")
    if tpl.get("kw_captions") and band: ev += kw_events(tpl, cat, W, *band, audio=audio, end=end)
    sc = tpl.get("speech_captions") if tpl.get("_landscape") and not tpl.get("kw_captions") else None
    if sc:   # BiBi Dec 16: small white words inside the picture bottom, each word appears when it is spoken
        cx, cy = W / 2, tpl["_cap_bottom"]; fs = 46
        for c in sc:
            ws = []
            for w, a, b in c["words"]:
                if b - a > 1.0: a = b - 0.7          # a word stretched over a pause: start it when it is actually said
                ws.append((esc(w.upper()), a, b))
            t1 = c["t1"]
            for k, (w, a, b) in enumerate(ws):
                # BiBi Dec 16: words only while the character speaks; gone in pauses
                e = min(ws[k + 1][1], b + 0.3) if k + 1 < len(ws) else min(t1, b + 0.35)
                if e <= a: continue
                vis = " ".join(x[0] for x in ws[:k + 1]); hid = " ".join(x[0] for x in ws[k + 1:])
                body = vis + (f"{{\\alpha&HFF&}} {hid}" if hid else "")
                ev.append(f"Dialogue: 2,{ts(a)},{ts(e)},Txt,,0,0,0,,{{\\an2\\pos({cx:.0f},{cy:.0f})\\fs{fs}\\bord3\\shad1\\1c&HFFFFFF&\\3c&H000000&\\q0}}{body}")
    for c in ([] if (sc or tpl.get("kw_captions")) else tpl["captions"]):
        t0, t1, lines = c["t0"], c["t1"], c["lines"]
        if c.get("reveal", "word") == "none":
            emit(t0, t1, [(l, 99) for l in lines], c["y"]); continue
        if c.get("reveal") == "line":
            step = min(0.45, (t1 - t0) * 0.5 / max(1, len(lines)))
            for k in range(1, len(lines) + 1):
                a = t0 + (k - 1) * step; b = t0 + k * step if k < len(lines) else t1
                emit(a, b, [(l, 99 if j < k else 0) for j, l in enumerate(lines)], c["y"])
            continue
        allw = [(li, wi) for li, l in enumerate(lines) for wi in range(len(l["text"].split()))]
        reveal_t = min((t1 - t0) * 0.85, 0.42 * len(allw)); step = reveal_t / max(1, len(allw))
        for k in range(1, len(allw) + 1):
            a = t0 + (k - 1) * step; b = t0 + k * step if k < len(allw) else t1
            shown = []
            for li, l in enumerate(lines):
                cnt = sum(1 for (x, _) in allw[:k] if x == li); shown.append((l, cnt))
            emit(a, b, shown, c["y"])
    bt = None if tpl.get("_landscape") else tpl.get("big_title")
    if bt:
        btxt = esc(bt['text']).replace(' THE ', ' THE\\N', 1)
        fs = int(175 * 0.8); by = tpl.get("_big_y", 0.42) * H
        ev.append(f"Dialogue: 4,{ts(bt['t0'])},{ts(bt['t1'])},Big,,0,0,0,,{{\\an5\\pos({W/2:.0f},{by:.0f})\\fs{fs}\\bord2\\1c{ass_c(bt['color'])}\\3c&H000000&\\fad(120,200)}}{btxt}")
    tb = tpl.get("title_bar")
    if tb:
        fs = int(tb["h"] * 1350 * 0.62)
        ev.append(f"Dialogue: 5,{ts(0)},{ts(tpl['outro']['t0'])},Bar,,0,0,0,,{{\\an5\\pos({W/2:.0f},{tpl.get('_bar_top',0)+tb['h']*1350*0.5:.0f})\\fn{tb.get('font','Montserrat')}\\fs{fs}\\i0\\bord0\\1c&H000000&}}{esc(tb['text'])}")
    o = tpl["outro"]
    if not tpl.get("_landscape"): col = o.get("color", "#D8D8D8")
    fs = int((70 if o["style"] == "smoke_metal" else 60) * H / 1350)
    if not tpl.get("_landscape"): ev.append(f"Dialogue: 6,{ts(o['t0'])},{ts(tpl['duration'])},Glow,,0,0,0,,{{\\an5\\pos({W/2:.0f},{H*0.48:.0f})\\fs{fs}\\blur12\\3c{ass_c(col)}\\1c{ass_c(col)}\\fad(250,300)}}{o['text']}")
    if not tpl.get("_landscape"): ev.append(f"Dialogue: 7,{ts(o['t0'])},{ts(tpl['duration'])},Txt,,0,0,0,,{{\\an5\\pos({W/2:.0f},{H*0.48:.0f})\\fs{fs}\\1c&HFFFFFF&\\bord1\\fad(250,300)}}{o['text']}")
    open(path, "w").write(hdr + "\n".join(ev) + "\n")

LAND = os.environ.get("TPL_LANDSCAPE", "1") != "0"   # BiBi Dec 15: full landscape picture like Skywalker, nothing cut

def lift_eq(m, d):
    """Light touch only: lift a genuinely dark source a little, never darken."""
    b = yavg(m["src"], m["t"], d)
    if b is None or b >= 92: return ""
    return f",eq=gamma={min(1.6, (92 / max(b, 8)) ** 0.55):.3f}"

def main(tpl_p, map_p, audio, out, ref=None):
    tpl = json.load(open(tpl_p)); smap = json.load(open(map_p))
    if LAND:
        W, H = 1080, 1920; VW, VH = 1080, 608; top = (H - VH) // 2       # 16:9 band in the middle of a 9:16 frame
        end = tpl["outro"]["t0"]                                          # no "SKYWALKER" outro card
        bar_h = int(tpl["title_bar"]["h"] * 1350) if tpl.get("title_bar") else 0
        cap_y = (top + VH + 150) / H                                       # captions in the black area under the picture
        for c in tpl["captions"]: c["y"] = cap_y
        tpl.update(size=[W, H], _landscape=True, _big_y=(top - bar_h - 120) / H, _bar_top=top - bar_h, _cap_bottom=top + VH - 34)
        # BiBi Dec 16: bright HDR-style look, rich colour, open shadows - never dark
        gvf = ("eq=contrast=1.07:saturation=1.22:gamma=1.06,"
               "curves=master='0/0 0.12/0.15 0.5/0.56 0.85/0.9 1/1',unsharp=5:5:0.5")
        if (tpl.get("style") or {}).get("grade") == "teal_orange":   # BiBi Dec 17: cinematic teal shadows / orange skin, still bright
            gvf = ("eq=contrast=1.08:saturation=1.12:gamma=1.04,"
                   "colorbalance=rs=-0.06:gs=-0.01:bs=0.08:rm=0.02:bm=-0.02:rh=0.07:gh=0.01:bh=-0.06,unsharp=5:5:0.5")
    else:
        W, H = tpl["size"]; VW, VH = W, H; top = 0; end = tpl["duration"]; bar_h = 0
        gvf = grade_vf(tpl.get("grade", {}))
    tmp = tempfile.mkdtemp(prefix="tpl"); parts = []
    mfrom = tpl.get("montage_from", 1e9); flashes = set(round(x, 2) for x in tpl.get("flash_at", []))
    fx = tpl.get("montage_fx", {})
    for i, (s, m) in enumerate(zip(tpl["shots"], smap)):
        d = s["t1"] - s["t0"]; p = os.path.join(tmp, f"s{i:03d}.mp4")
        if s["t0"] >= tpl["outro"]["t0"] - 0.01:
            if LAND: continue
            sh(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=0x0b0d10:s={W}x{H}:d={d:.3f}:r=30",
                "-vf", "noise=alls=18:allf=t,gblur=sigma=40,eq=brightness=0.04,vignette", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", p])
            parts.append(p); continue
        mont = s["t0"] >= mfrom - 0.01
        if LAND:   # hard cuts only: no push-in, shake, white flash or whip blur
            vf = (("hflip," if m.get("flip") else "") + f"scale={VW}:{VH}:force_original_aspect_ratio=decrease:flags=lanczos,"
                  f"pad={VW}:{VH}:(ow-iw)/2:(oh-ih)/2:black,setsar=1")      # whole picture, never cropped
        else:
            vf = shot_vf(W, H, d, m.get("cx", 0.5), m.get("zoom", 1.0),
                         0.0 if mont or m.get("ref") else tpl.get("push_in", 0.05),
                         mont and fx.get("shake"), (mont and fx.get("flash") and i % 2 == 0) or round(s["t0"], 2) in flashes,
                         mont and fx.get("whip"), m.get("flip", False), m.get("cy", 0.5))
        gv = gvf if not m.get("ref") else "unsharp=5:5:0.4"
        if LAND and not m.get("ref"): gv += lift_eq(m, d)
        nfr = max(1, int(round(s["t1"] * 30)) - int(round(s["t0"] * 30)))   # frame-exact: cuts never drift against the audio
        sh(["ffmpeg", "-y", "-v", "error", "-ss", f"{m['t']:.3f}", "-i", m["src"], "-t", f"{d + 0.2:.3f}", "-an",
            "-vf", f"{vf},{gv},fps=30,format=yuv420p", "-frames:v", str(nfr), "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", p])
        parts.append(p)
    lst = os.path.join(tmp, "l.txt"); open(lst, "w").write("".join(f"file '{p}'\n" for p in parts))
    cat = os.path.join(tmp, "cat.mp4"); sh(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", cat])
    ass = os.path.join(tmp, "c.ass"); build_ass(tpl, ass, cat=cat, band=(top, VW, VH) if LAND else None, audio=audio, end=end)
    if tpl.get("_kw_rows"): json.dump(tpl["_kw_rows"], open(os.path.splitext(out)[0] + ".caps.json", "w"), indent=1)
    v = "[0:v]" + (f"pad={W}:{H}:0:{top}:black," if LAND else "")
    if tpl.get("title_bar"):
        v += f"drawbox=x=0:y={top - bar_h if LAND else 0}:w=iw:h={bar_h if LAND else int(tpl['title_bar']['h']*H)}:color=white:t=fill:enable='lt(t,{tpl['outro']['t0']})',"
    v += f"subtitles='{ass}':fontsdir='{FONT_DIR}'[v]"
    af = f"afade=t=out:st={max(0, end - 1.2):.3f}:d=1.2"
    sh(["ffmpeg", "-y", "-v", "error", "-i", cat, "-i", audio, "-filter_complex", v + f";[1:a]{af}[a]",
        "-map", "[v]", "-map", "[a]", "-t", f"{end:.3f}",
        "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out])
    print("OK", out)

if __name__ == "__main__":
    main(*sys.argv[1:5])
