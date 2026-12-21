"""BiBi Dec 21: never use a movie / anime / webseries file that has burned-in (hardcoded) subtitles.
Two guards, both local (no API):
  1. filename_has_hardsub(name): unmistakable burned-in release markers in the file name / caption, token-bounded so
     soft-subtitle labels (ESub, MSubs, Eng.Sub, Multi.Sub, Dual.Audio) and codec words (HEVC, x265, H264) pass.
  2. metadata_has_hardsub(path_or_url): container / stream title + comment tags that say hardsub / farsi / zirnevis ...
Public repo: coded logs only."""
import re, json, subprocess

_B = r"(?<![a-z0-9])"
_E = r"(?![a-z0-9])"
_S = r"[\s._\-\[\]()]*"          # separators inside a release tag: ".", "_", "-", " ", brackets
_MARKERS = [
    r"hard" + _S + r"sub(?:s|bed)?",        # hardsub, hardsubs, hardsubbed, hard.sub, hard_sub
    r"h" + _S + r"sub(?:s|bed)?",           # hsub
    r"hard" + _S + r"coded",
    r"hc",                                  # standalone token only: Movie.2024.HC.HDRip
    r"kor" + _S + r"subs?",
    r"farsi" + _S + r"(?:subs?)?", r"persian" + _S + r"(?:subs?)?", r"zirnevis",
    r"arabic" + _S + r"subs?",
    r"urdu" + _S + r"subs?",
    r"chinese" + _S + r"subs?",
    r"ch" + _S + r"subs?",
    r"c" + _S + r"subs?",
    r"subs?" + _S + r"farsi",
    r"subbed" + _S + r"hc",
    r"burn(?:ed|t)?" + _S + r"(?:in)?" + _S + r"subs?",   # burnsub, burned subs, burnt-in subs
    r"burned",                                # burned / burned.in
]
HARDSUB_RE = re.compile("|".join(_B + "(?:" + m + ")" + _E for m in _MARKERS), re.I)


def filename_has_hardsub(name):
    """True when the file name / caption carries a burned-in subtitle release marker."""
    t = str(name or "")
    if not t.strip():
        return False
    return bool(HARDSUB_RE.search(t))


def metadata_text(src, timeout=60):
    """container + stream tags (title, comment, description, handler) of a local file or stream URL; '' on any error."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags:stream_tags", "-of", "json", str(src)],
                             capture_output=True, text=True, timeout=timeout).stdout
        j = json.loads(out or "{}")
    except Exception:
        return ""
    vals = []
    for d in [j.get("format") or {}] + list(j.get("streams") or []):
        for k, v in (d.get("tags") or {}).items():
            if k.lower() in ("title", "comment", "description", "synopsis", "handler_name"):
                vals.append(str(v))
    return " ".join(vals)


def metadata_has_hardsub(src, timeout=60):
    return filename_has_hardsub(metadata_text(src, timeout))
