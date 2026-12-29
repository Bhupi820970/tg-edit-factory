#!/usr/bin/env python3
"""Automatic keyword rule for the approved Option A subtitle style.

Keywords (names + power words) are drawn in Anton 80 px blood-red #FF2A2A with a red glow;
every other word is Montserrat ExtraBold 64 px white.

Rule:
- POWER_WORDS: dramatic / action words (kill, dead, blood, war, dog, ...).
- NAME_WORDS: character / place names (captions are ALL CAPS, so letter case cannot be used).
- PHRASES: multi-word names (MR WICK, BABA YAGA, HIGH TABLE, JOHN WICK, ...).
- TITLES: MR / MRS / MS / MISS / DR / SIR mark themselves and the next word, except a
  standalone address such as "YES, SIR, I DID.".
- Possessives keep the emphasis (WICK'S -> WICK).

Per-movie extension:
- keywords_extra.json next to this file (data only), e.g.
    {"names": ["NEO"], "power": ["MATRIX"], "phrases": [["AGENT", "SMITH"]],
     "movies": {"john_wick": {"names": ["PYOTR"]}}}
- environment variable CLONE_KEYWORDS_MOVIE selects a movie section (optional).
- add_movie_names("john_wick", ["PYOTR"]) at runtime.
"""
import json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
EXTRA_FILE = os.path.join(HERE, "keywords_extra.json")

POWER_WORDS = {
    "KILL", "KILLED", "KILLING", "KILLS", "KILLER", "MURDER", "MURDERED", "MURDERER",
    "DEAD", "DEATH", "DIE", "DIED", "WAR", "BLOOD", "DOG", "REVENGE", "MONEY", "GOLD",
    "GUN", "BULLET", "ASSASSIN", "BOUNTY", "EXCOMMUNICADO", "MARKER", "OATH",
}
NAME_WORDS = {
    "WICK", "JOHN", "JONATHAN", "BABA", "YAGA", "KILLA", "HARKAN", "HIMMEL", "HOLLE",
    "WINSTON", "CHARON", "MARQUIS", "BOWERY", "KING", "KOJI", "SHIMAZU", "CANE",
    "AKIRA", "SANTINO", "DANTON", "VIGGO", "TARASOV", "IOSFEF", "PERKINS", "ZERO",
    "CASSIAN", "SOFIA",
}
PHRASES = [("MR", "WICK"), ("MRS", "WICK"), ("BABA", "YAGA"), ("HIGH", "TABLE"),
           ("KILLA", "HARKAN"), ("HIMMEL", "UND", "HOLLE"), ("JOHN", "WICK"),
           ("THE", "BOWERY", "KING"), ("BOWERY", "KING"), ("CONTINENTAL",)]
TITLES = {"MR", "MRS", "MS", "MISS", "DR", "SIR"}

MOVIE_NAMES = {
    "john_wick": {"WICK", "JOHN", "BABA", "YAGA"},
}


def _merge(section):
    if not isinstance(section, dict):
        return
    NAME_WORDS.update(str(x).upper() for x in section.get("names", []))
    POWER_WORDS.update(str(x).upper() for x in section.get("power", []))
    for ph in section.get("phrases", []):
        t = tuple(str(x).upper() for x in ph)
        if t and t not in PHRASES:
            PHRASES.append(t)


def load_extra(path=EXTRA_FILE, movie=None):
    """Merge optional data-only keyword extensions. A missing file is fine."""
    for names in MOVIE_NAMES.values():
        NAME_WORDS.update(names)
    if not os.path.isfile(path):
        return
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return
    _merge(data)
    movie = movie or os.environ.get("CLONE_KEYWORDS_MOVIE")
    if movie and isinstance(data.get("movies"), dict):
        _merge(data["movies"].get(movie))


def add_movie_names(movie, names):
    MOVIE_NAMES.setdefault(movie, set()).update(str(n).upper() for n in names)
    NAME_WORDS.update(str(n).upper() for n in names)


def norm(w):
    return re.sub(r"[^A-Z0-9']", "", w.upper())


def keyword_flags(words):
    toks = [norm(w)[:-2] if norm(w).endswith("'S") and
            norm(w)[:-2] in (NAME_WORDS | POWER_WORDS) else norm(w) for w in words]
    flags = [t in POWER_WORDS or t in NAME_WORDS for t in toks]
    for ph in PHRASES:
        n = len(ph)
        for i in range(len(toks) - n + 1):
            if tuple(toks[i:i + n]) == ph:
                for j in range(i, i + n):
                    flags[j] = True
    for i in range(len(toks) - 1):
        if toks[i] in TITLES:
            if toks[i] in {"SIR", "MISS"} and re.search(r"[,!?]$", words[i]):
                continue
            flags[i] = True
            flags[i + 1] = True
    return flags


load_extra()
