#!/usr/bin/env python3
"""Default subtitle style: approved Option A.
Normal words: Montserrat ExtraBold 64 px, white, dark stroke + shadow.
Keywords: Anton 80 px, blood-red #FF2A2A with red glow (automatic keyword rule).
"""
import os, re
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_W, OUT_H = 2160, 2160
SUB_BOTTOM_INK = 1506
WIN_Y0, WIN_Y1 = 600, 1560
SIDE_MARGIN = 140
SAFE_BOTTOM = WIN_Y1 - 40       # 1520: includes all effects and entrance animation
RISE_PX = 6
MAX_LINES = 2
_TEXT_BOUNDS = {}

def find_font(rel):
    candidates = [
        os.path.join(HERE, "fonts", os.path.basename(rel)),
        os.path.join("/usr/share/fonts/truetype/sand-box/google", rel),
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    raise FileNotFoundError(f"Required subtitle font not found: {rel}")

def vfont(path, size, name):
    f = ImageFont.truetype(path, size)
    f.set_variation_by_name(name)
    return f

@lru_cache(maxsize=None)
def normal_font(s):
    return vfont(find_font("Montserrat/Montserrat-VariableFont_wght.ttf"), s, "ExtraBold")

@lru_cache(maxsize=None)
def key_font(s):
    return ImageFont.truetype(find_font("Anton/Anton-Regular.ttf"), s)

# ---------- automatic keyword rule ----------
POWER_WORDS = {
    "KILL", "KILLED", "KILLING", "KILLS", "KILLER", "MURDER", "MURDERED", "MURDERER",
    "DEAD", "DEATH", "DIE", "DIED", "WAR", "BLOOD", "DOG", "REVENGE", "MONEY", "GOLD",
    "GUN", "BULLET", "ASSASSIN", "BOUNTY", "EXCOMMUNICADO", "MARKER", "OATH",
}
NAME_WORDS = {  # proper nouns / names (captions are ALL CAPS so case can't be used)
    "WICK", "JOHN", "JONATHAN", "BABA", "YAGA", "KILLA", "HARKAN", "HIMMEL", "HOLLE",
    "WINSTON", "CHARON", "MARQUIS", "BOWERY", "KING", "KOJI", "SHIMAZU", "CANE",
    "AKIRA", "SANTINO", "DANTON", "VIGGO", "TARASOV", "IOSFEF", "PERKINS", "ZERO",
    "CASSIAN", "SOFIA",
}
PHRASES = [("MR", "WICK"), ("MRS", "WICK"), ("BABA", "YAGA"), ("HIGH", "TABLE"),
           ("KILLA", "HARKAN"), ("HIMMEL", "UND", "HOLLE"), ("JOHN", "WICK"),
           ("THE", "BOWERY", "KING"), ("BOWERY", "KING"), ("CONTINENTAL",)]
TITLES = {"MR", "MRS", "MS", "MISS", "DR", "SIR"}

def norm(w):
    return re.sub(r"[^A-Z0-9']", "", w.upper())

# Keyword lists and rule live in keywords.py (extendable per movie). The names stay
# available here too, so existing imports of subtitle_style keep working.
try:
    from keywords import (POWER_WORDS, NAME_WORDS, PHRASES, TITLES, norm, keyword_flags,
                          add_movie_names, load_extra)
except ImportError:  # fallback: keep the local definitions above
    pass

def keyword_flags(words):
    # Possessive names/power words keep the same emphasis (WICK'S -> WICK).
    toks = [norm(w)[:-2] if norm(w).endswith("'S") and
            norm(w)[:-2] in (NAME_WORDS | POWER_WORDS) else norm(w) for w in words]
    flags = [t in POWER_WORDS or t in NAME_WORDS for t in toks]
    for ph in PHRASES:
        n = len(ph)
        for i in range(len(toks) - n + 1):
            if tuple(toks[i:i + n]) == ph:
                for j in range(i, i + n):
                    flags[j] = True
    # title + following Capitalised-style name (e.g. MR. X) -> both keyword
    for i in range(len(toks) - 1):
        if toks[i] in TITLES:
            # Standalone address ("YES, SIR, I DID.") is not a title + name.
            if toks[i] in {"SIR", "MISS"} and re.search(r"[,!?]$", words[i]):
                continue
            flags[i] = True
            flags[i + 1] = True
    return flags


STYLES = {
    "A": dict(normal=normal_font, key=key_font, nsize=64, ksize=80,
              kcolor=(255, 42, 42), glow=(255, 30, 30),
              nstroke=3, kstroke=4, ktrack=2),
}
WHITE = (255, 255, 255)
STROKE = (8, 10, 18)

def word_width(draw, text, font, track):
    if track == 0:
        bb = draw.textbbox((0, 0), text, font=font)
        return bb[2] - bb[0]
    w = 0
    for i, ch in enumerate(text):
        adv = font.getlength(ch)
        w += adv + (track if i < len(text) - 1 else 0)
    # add right side bearing approx
    bb = draw.textbbox((0, 0), text[-1], font=font)
    return w - font.getlength(text[-1]) + bb[2]

def draw_word(draw, x, baseline, text, font, track, fill, stroke_w, stroke_fill):
    if track == 0:
        bb = draw.textbbox((0, 0), text, font=font)
        draw.text((x - bb[0], baseline), text, font=font, fill=fill, anchor="ls",
                  stroke_width=stroke_w, stroke_fill=stroke_fill)
        return
    cx = x
    first_bb = draw.textbbox((0, 0), text[0], font=font)
    cx -= first_bb[0]
    for ch in text:
        draw.text((cx, baseline), ch, font=font, fill=fill, anchor="ls",
                  stroke_width=stroke_w, stroke_fill=stroke_fill)
        cx += font.getlength(ch) + track

def render_subs(canvas, lines, style_key):
    S = STYLES[style_key]
    fn = S["normal"](S["nsize"])
    fk = S["key"](S["ksize"])
    img = canvas.convert("RGBA")
    W, H = img.size
    lines = [ln for ln in lines if ln]
    all_words = [w for ln in lines for w in ln]
    flat = [w["w"] for w in all_words]
    flags = keyword_flags(flat)

    measure = ImageDraw.Draw(Image.new("L", (2, 2)))
    def span_width(aa, end):
        ww = 0.0
        for j in range(aa, end):
            k = flags[j]
            ww += word_width(measure, flat[j], fk if k else fn, S["ktrack"] if k else 0)
            if j:
                if j > aa:
                    ww += fn.getlength(" ") * (1.25 if (k or flags[j - 1]) else 1.0)
        return ww

    def balanced_two():
        if len(all_words) < 2:
            return [all_words]
        cut = min(range(1, len(all_words)),
                  key=lambda c: max(span_width(0, c), span_width(c, len(all_words))))
        return [all_words[:cut], all_words[cut:]]

    if len(lines) > MAX_LINES:
        lines = balanced_two()
    elif len(lines) == 1 and len(all_words) > 1:
        if span_width(0, len(all_words)) > W - 2 * SIDE_MARGIN - 100:
            lines = balanced_two()

    n_lines = len(lines)
    line_h = 86 if n_lines > 1 else 0

    meas = ImageDraw.Draw(Image.new("L", (4, 4)))
    space_n = fn.getlength(" ")

    # compute baseline of last line so its ink bottom == SUB_BOTTOM_INK
    # measure descent of last line
    def line_items(li_words, flag_slice):
        items = []
        for w, k in zip(li_words, flag_slice):
            f = fk if k else fn
            tr = S["ktrack"] if k else 0
            items.append((w, k, f, tr, word_width(meas, w, f, tr)))
        return items

    def line_width(items):
        return sum(it[4] for it in items) + sum(
            space_n * (1.25 if (items[i][1] or items[i + 1][1]) else 1.0)
            for i in range(len(items) - 1))

    # Keep approved sizes unless an unusually long line cannot fit.
    scale = 1.0
    tmp_idx = 0
    maxw = 0
    for ln in lines:
        ws = [w["w"] for w in ln]
        fl = flags[tmp_idx:tmp_idx + len(ws)]
        tmp_idx += len(ws)
        maxw = max(maxw, line_width(line_items(ws, fl)))
    # Reserve 50 px inside each side margin for glow and shadow.
    available = W - 2 * SIDE_MARGIN - 100
    if maxw > available:
        scale = available / float(maxw)
        fn = S["normal"](max(1, int(S["nsize"] * scale)))
        fk = S["key"](max(1, int(S["ksize"] * scale)))
        space_n = fn.getlength(" ")

    idx = 0
    line_data = []
    for ln in lines:
        ws = [w["w"] for w in ln]
        fl = flags[idx:idx + len(ws)]
        idx += len(ws)
        line_data.append(line_items(ws, fl))

    def ink_bottom_rel(items):
        # bottom of ink relative to baseline
        b = -999
        for (w, k, f, tr, ww) in items:
            sw = S["kstroke"] if k else S["nstroke"]
            bb = f.getbbox(w, stroke_width=sw)  # relative to anchor lt? use textbbox
            bb2 = meas.textbbox((0, 0), w, font=f, anchor="ls", stroke_width=sw)
            b = max(b, bb2[3])
        return b

    last_bottom_rel = ink_bottom_rel(line_data[-1])
    base_last = SUB_BOTTOM_INK - last_bottom_rel
    baselines = [base_last - (n_lines - 1 - i) * line_h for i in range(n_lines)]

    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    text = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd, gd, td = ImageDraw.Draw(shadow), ImageDraw.Draw(glow), ImageDraw.Draw(text)

    placed = []
    for li, items in enumerate(line_data):
        gaps = []
        for i in range(len(items) - 1):
            gaps.append(space_n * (1.25 if (items[i][1] or items[i + 1][1]) else 1.0))
        total = sum(it[4] for it in items) + sum(gaps)
        x = (W - total) / 2
        yb = baselines[li]
        for i, (w, k, f, tr, ww) in enumerate(items):
            if k:
                sw = S["kstroke"]
                draw_word(sd, x + 3, yb + 6, w, f, tr, (0, 0, 0, 235), sw, (0, 0, 0, 235))
                draw_word(gd, x, yb, w, f, tr, (*S["glow"], 230), sw + 3, (*S["glow"], 230))
                draw_word(td, x, yb, w, f, tr, (*S["kcolor"], 255), sw, (*STROKE, 255))
            else:
                sw = S["nstroke"]
                draw_word(sd, x + 3, yb + 6, w, f, tr, (0, 0, 0, 225), sw, (0, 0, 0, 225))
                draw_word(td, x, yb, w, f, tr, (*WHITE, 255), sw, (*STROKE, 255))
            placed.append((w, k, round(x), round(x + ww), yb))
            x += ww + (gaps[i] if i < len(gaps) else 0)

    shadow = shadow.filter(ImageFilter.GaussianBlur(7))
    glow = glow.filter(ImageFilter.GaussianBlur(16))
    glow2 = glow.filter(ImageFilter.GaussianBlur(4))

    effects = Image.alpha_composite(shadow, glow)
    effects = Image.alpha_composite(effects, glow2)
    ea = np.array(effects)
    alpha = ea[:, :, 3].astype(np.float32)

    # Fade only the lower decorative tail so even the first animation frame stays safe.
    local_limit = SAFE_BOTTOM - RISE_PX
    fade_start = SUB_BOTTOM_INK - 3
    rows = np.arange(H, dtype=np.float32)
    fy = np.clip((local_limit - 1 - rows) / float(local_limit - 1 - fade_start), 0.0, 1.0)
    # Keep the upper glow above the reserved logo area.
    # Reserve the area above 1288 px for the fixed logo.
    fy *= np.clip((rows - 1288.0) / 12.0, 0.0, 1.0)
    cols = np.arange(W, dtype=np.float32)
    dist = np.minimum(cols - SIDE_MARGIN, (W - 1 - SIDE_MARGIN) - cols)
    fx = np.clip(dist / 20.0, 0.0, 1.0)
    alpha *= fy[:, None] * fx[None, :]
    ea[:, :, 3] = np.uint8(np.clip(alpha, 0, 255))
    effects = Image.fromarray(ea, "RGBA")

    tb = text.getchannel("A").getbbox()
    _TEXT_BOUNDS["last"] = tb
    if tb and (tb[0] < SIDE_MARGIN or tb[2] > W - SIDE_MARGIN or tb[1] < 1288):
        raise ValueError(f"Subtitle text exceeds reserved safe area: {tb}")
    out = Image.alpha_composite(img, effects)
    out = Image.alpha_composite(out, text)
    return out, placed, flags, flat


def render_layer(lines):
    """Return a transparent RGBA subtitle layer and its text+stroke bounds."""
    if not lines or not any(lines):
        return Image.new("RGBA", (OUT_W, OUT_H), (0, 0, 0, 0)), []
    empty = Image.new("RGBA", (OUT_W, OUT_H), (0, 0, 0, 0))
    out, _, _, _ = render_subs(empty, lines, "A")
    bb = _TEXT_BOUNDS.get("last")
    if not bb:
        raise ValueError("Subtitle rendering produced no text.")
    fxbb = out.getchannel("A").getbbox()
    if fxbb:
        x0, y0, x1, y1 = fxbb
        if (x0 < SIDE_MARGIN or x1 > OUT_W - SIDE_MARGIN or
                y0 < WIN_Y0 or y1 + RISE_PX > SAFE_BOTTOM):
            raise ValueError(f"Subtitle exceeds safe movie-window bounds: {fxbb}")
    return out, list(bb)
