#!/usr/bin/env python3
"""GitHub Actions driver for the Skywalker clone engine (data-only; subprocess argument lists, no shell).

Reads workflow inputs from environment variables, fetches the reference Short and the raw movie
ranges from Telegram, runs run_clone.py, applies the Style 1 logo, runs QC (incl. logo overlap),
and writes ci_status.json for the Telegram pass/fail message.
"""
import glob, json, os, re, subprocess, sys, time, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WORK = os.path.join(ROOT, "clone_work")
OUT = os.path.join(WORK, "out")
INDEX_DIR = os.environ.get("CLONE_INDEX_DIR") or os.path.join(HERE, "movie_index")
PY = sys.executable
STATUS = {"stage": "start", "ok": False}

def env(name, default=""):
    return (os.environ.get(name) or default).strip()

def run(cmd, check=True, **kw):
    print(">>", " ".join(str(c) for c in cmd), flush=True)
    return subprocess.run([str(c) for c in cmd], check=check, **kw)

def save_status():
    with open(os.path.join(WORK, "ci_status.json"), "w") as f:
        json.dump(STATUS, f, indent=2)

def yt_id(url):
    u = urllib.parse.urlparse(url)
    host = (u.hostname or "").lower()
    if host not in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"):
        raise ValueError("Reference URL must be a YouTube link")
    if host == "youtu.be":
        vid = u.path.strip("/")
    elif u.path.startswith("/shorts/"):
        vid = u.path.split("/shorts/")[1].split("/")[0]
    else:
        vid = urllib.parse.parse_qs(u.query).get("v", [""])[0]
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,20}", vid or ""):
        raise ValueError("Could not read the YouTube video id")
    return vid

def probe_ok(path):
    if not os.path.isfile(path) or os.path.getsize(path) < 10000:
        return False
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_type", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    return p.returncode == 0 and "video" in p.stdout

def get_reference():
    ref = os.path.join(WORK, "ref.mp4")
    tg_ref = env("REF_TG")
    url = env("REF_URL")
    if tg_ref:
        m = re.fullmatch(r"(-?\d+)[:/ ]+(\d+)", tg_ref)
        if not m:
            raise ValueError("ref_tg must look like <chat id>:<message id>")
        run(["node", os.path.join(HERE, "tg_io.js"), "download", m.group(1), m.group(2), ref])
        STATUS["ref_source"] = "telegram"
    elif url:
        vid = yt_id(url)
        STATUS["ref_id"] = vid
        r = run([PY, "-m", "yt_dlp", "-q", "--no-playlist", "-f", "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b",
                 "--merge-output-format", "mp4", "-o", ref, "https://www.youtube.com/shorts/" + vid], check=False)
        if r.returncode == 0 and probe_ok(ref):
            STATUS["ref_source"] = "youtube"
        else:
            print("YouTube download failed; trying the saved copy in release assets", flush=True)
            for f in glob.glob(os.path.join(WORK, "ref*")):
                os.remove(f)
            r2 = run(["gh", "release", "download", "clone-refs", "-p", vid + ".mp4", "-O", ref], check=False,
                     env={**os.environ})
            if r2.returncode != 0 or not probe_ok(ref):
                raise RuntimeError("Reference download failed from YouTube and from release clone-refs")
            STATUS["ref_source"] = "release:clone-refs"
    else:
        raise ValueError("Give a reference URL or a Telegram reference message")
    if not probe_ok(ref):
        raise RuntimeError("Reference file is not a readable video")
    return ref

def fetch_ranges(chat, msg, ranges, tag):
    jobs = []
    for i, rg in enumerate(ranges):
        jobs.append({"t": float(rg["t"]), "d": float(rg["d"]), "out": os.path.join(WORK, "src", f"{tag}_{i}.mkv")})
    os.makedirs(os.path.join(WORK, "src"), exist_ok=True)
    jp = os.path.join(WORK, f"jobs_{tag}.json")
    with open(jp, "w") as f:
        json.dump(jobs, f, indent=2)
    run(["node", os.path.join(HERE, "tg_parallel_fetch.js"), str(msg), jp, "--chat", str(chat), "--concurrency", "6"])
    outs = [j["out"] for j in jobs]
    for o in outs:
        if not probe_ok(o):
            raise RuntimeError("Movie range fetch failed: " + os.path.basename(o))
    return jp, jobs

def find_index(chat, msg):
    pat = os.path.join(INDEX_DIR, f"chat_{str(chat).replace('-', 'm')}_msg_{int(msg)}_sz_*.json")
    metas = sorted(glob.glob(pat))
    return metas[0] if metas else None

def parse_ranges(text):
    out = []
    for part in re.split(r"[,;\s]+", text.strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)", part)
        if not m or float(m.group(2)) <= float(m.group(1)):
            raise ValueError("movie_ranges must look like 4000-4470,4460-4770")
        out.append({"t": float(m.group(1)), "d": float(m.group(2)) - float(m.group(1))})
    return out

def main():
    t_all = time.time()
    os.makedirs(OUT, exist_ok=True)
    os.makedirs(INDEX_DIR, exist_ok=True)
    chat = env("TG_CHAT_ID", "-1005682528938")
    msg = env("TG_MSG_ID")
    if not re.fullmatch(r"-?\d+", chat) or not re.fullmatch(r"\d+", msg):
        raise ValueError("tg_chat_id and tg_msg_id must be numbers")
    logo = env("LOGO", "yes").lower() not in ("no", "false", "0")

    STATUS["stage"] = "reference"
    ref = get_reference()
    vid = STATUS.get("ref_id", "")

    STATUS["stage"] = "cuts"
    cuts = os.path.join(WORK, "cuts.json")
    run([PY, os.path.join(HERE, "detect_cuts.py"), "--ref", ref, "--out", cuts])

    STATUS["stage"] = "movie"
    ranges = parse_ranges(env("MOVIE_RANGES"))
    meta = find_index(chat, msg)
    if ranges:
        STATUS["ranges_from"] = "input"
    elif meta:
        q = os.path.join(WORK, "index_query.json")
        run([PY, os.path.join(HERE, "movie_index.py"), "query", "--meta", meta, "--ref", ref, "--cuts", cuts, "--out", q])
        ranges = json.load(open(q))["ranges"]
        STATUS["ranges_from"] = "movie index"
        if not ranges:
            raise RuntimeError("Movie index found no matching ranges")
    if ranges:
        jp, jobs = fetch_ranges(chat, msg, ranges, "r")
        sources = [j["out"] for j in jobs]
        offsets = [j["t"] for j in jobs]
    else:
        # No index yet: download the whole movie once, then build the index for later runs.
        STATUS["ranges_from"] = "full movie (no index yet)"
        jp, jobs = fetch_ranges(chat, msg, [{"t": 0, "d": 24 * 3600}], "full")
        sources = [jobs[0]["out"]]
        offsets = [0.0]
    if not meta:
        cmd = [PY, os.path.join(HERE, "movie_index.py"), "build", "--source-meta", jp + ".source.json"]
        for s, o in zip(sources, offsets):
            cmd += ["--chunk", f"{s}:{o}"]
        run(cmd, check=False)

    STATUS["stage"] = "clone"
    corr = env("SUB_CORRECTIONS")
    if corr:
        parsed = json.loads(corr)
        cp = os.path.join(WORK, "sub_corrections.json")
        with open(cp, "w") as f:
            json.dump(parsed, f)
    else:
        cp = None
        for p in sorted(glob.glob(os.path.join(HERE, "presets", f"*_{vid}_sub_corrections.json"))) if vid else []:
            cp = p
    clean = os.path.join(OUT, "clean_4k.mp4")
    cfg = {"ref": ref, "sources": sources, "work_dir": WORK, "out": clean}
    if cp:
        cfg["sub_corrections"] = cp
        STATUS["sub_corrections"] = os.path.basename(cp) if cp.startswith(HERE) else "input"
    cfgp = os.path.join(WORK, "project.json")
    with open(cfgp, "w") as f:
        json.dump(cfg, f, indent=2)
    run([PY, os.path.join(HERE, "run_clone.py"), "--config", cfgp])

    subs = os.path.join(WORK, "subtitles.json")
    final = clean
    if logo:
        STATUS["stage"] = "logo"
        logo_out = os.path.join(OUT, "skywalker_logo_4k.mp4")
        run([PY, os.path.join(ROOT, "logo_anim", "skywalker_logo.py"), "apply", clean, logo_out, "--subs", subs])
        STATUS["stage"] = "qc_logo"
        run([PY, os.path.join(HERE, "qc_verify.py"), "--ref", ref, "--out", clean,
             "--timeline", os.path.join(WORK, "timeline_matched.json"), "--subs", subs,
             "--qc-dir", os.path.join(WORK, "qc_logo"), "--logo-video", logo_out])
        final = logo_out
    STATUS["stage"] = "done"
    STATUS["ok"] = True
    STATUS["final"] = os.path.basename(final)
    STATUS["elapsed_s"] = round(time.time() - t_all, 1)
    save_status()
    print("CI_CLONE_DONE", json.dumps(STATUS), flush=True)

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        STATUS["ok"] = False
        STATUS["error"] = f"{type(e).__name__}: {e}"[:500]
        os.makedirs(WORK, exist_ok=True)
        save_status()
        print("CI_CLONE_FAILED", json.dumps(STATUS), flush=True)
        sys.exit(1)
