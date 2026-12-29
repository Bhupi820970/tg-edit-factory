#!/usr/bin/env python3
"""Reusable Movie Index Cache for Skywalker Clone Engine.
Builds and queries a lightweight per-movie index (16kHz mono int16 audio + 2fps perceptual
frame vectors with movie timestamps, ZERO video stored) under /workspace/pro_edit_new/movie_index/,
keyed by Telegram chat_id + msg_id + file_size.

Later Shorts from the same movie match shots against this index in seconds and output the exact
minimal movie time ranges (+padding) to fetch from Telegram.
"""
import argparse, json, os, subprocess, time
import cv2
import numpy as np

INDEX_DIR = os.environ.get("CLONE_INDEX_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "movie_index")
HDR_VF = (
    "zscale=t=linear:npl=100,format=gbrpf32le,"
    "zscale=p=bt709,tonemap=tonemap=hable:desat=0,"
    "zscale=t=bt709:m=bt709:r=tv"
)

def cache_key(chat_id: str, msg_id: int, file_size: int) -> str:
    clean_chat = str(chat_id).replace("-", "m")
    return f"chat_{clean_chat}_msg_{int(msg_id)}_sz_{int(file_size)}"

def probe_src(path: str):
    p = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration:stream=index,codec_type,width,height,color_transfer:stream_tags=language,title",
        "-of", "json", path
    ]).decode())
    v_st = next(s for s in p["streams"] if s["codec_type"] == "video")
    a_streams = [s for s in p["streams"] if s["codec_type"] == "audio"]
    eng_a = 0
    for i, ast in enumerate(a_streams):
        lang = (ast.get("tags") or {}).get("language", "").lower()
        title = (ast.get("tags") or {}).get("title", "").lower()
        if lang in ("eng", "en") or "english" in title:
            eng_a = i
            break
    ct = (v_st.get("color_transfer") or "").lower()
    return {
        "w": int(v_st["width"]), "h": int(v_st["height"]),
        "dur": float(p["format"]["duration"]),
        "is_hdr": ct in ("smpte2084", "arib-std-b67"),
        "eng_a": eng_a,
    }

def frame_vec_32(fr: np.ndarray) -> np.ndarray:
    small = cv2.resize(fr, (40, 40), interpolation=cv2.INTER_AREA)[4:36, 4:36].astype(np.float32)
    if small.mean() < 38.0:
        small = np.power(np.clip(small / 255.0, 0.0, 1.0), 0.55) * 255.0
    v = small.reshape(-1)
    v -= v.mean()
    return (v / (np.linalg.norm(v) + 1e-6)).astype(np.float16)

def build_index(chat_id: str, msg_id: int, file_size: int, filename: str, chunks, fps: float = 2.0, index_dir: str = INDEX_DIR):
    """Build or update a movie index from one or more (path, movie_offset_s) chunks."""
    t0 = time.time()
    os.makedirs(index_dir, exist_ok=True)
    key = cache_key(chat_id, msg_id, file_size)
    npz_path = os.path.join(index_dir, key + ".npz")
    meta_path = os.path.join(index_dir, key + ".json")

    all_ts = []
    all_vecs = []
    audio_segs = {}
    ranges = []

    for idx, (path, offset_s) in enumerate(chunks):
        inf = probe_src(path)
        out_h = 64
        out_w = int(round(inf["w"] * (out_h / inf["h"])))
        out_w += out_w % 2
        vf = [f"fps={fps}", f"scale={out_w}:{out_h}"]
        if inf["is_hdr"]:
            vf.append(HDR_VF)
        raw_v = subprocess.check_output([
            "ffmpeg", "-v", "error", "-i", path, "-map", "0:v:0",
            "-vf", ",".join(vf), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"
        ])
        n = len(raw_v) // (out_w * out_h * 3)
        frs = np.frombuffer(raw_v[:n * out_w * out_h * 3], dtype=np.uint8).reshape((n, out_h, out_w, 3))
        x0 = max(0, (out_w - out_h) // 2)
        vecs = np.empty((n, 32 * 32 * 3), dtype=np.float16)
        ts = np.empty((n,), dtype=np.float32)
        for i in range(n):
            vecs[i] = frame_vec_32(frs[i, :, x0:x0 + min(out_h, out_w)])
            ts[i] = float(offset_s) + i / fps
        all_vecs.append(vecs)
        all_ts.append(ts)

        raw_a = subprocess.check_output([
            "ffmpeg", "-v", "error", "-i", path,
            "-map", f"0:a:{inf['eng_a']}", "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"
        ])
        audio_segs[f"aud_{idx}"] = np.frombuffer(raw_a, dtype=np.int16).copy()
        ranges.append({"idx": idx, "t0": round(float(offset_s), 2), "t1": round(float(offset_s + inf["dur"]), 2), "dur": round(inf["dur"], 2)})

    frame_vecs = np.concatenate(all_vecs, axis=0)
    frame_ts = np.concatenate(all_ts, axis=0)
    np.savez_compressed(npz_path, frame_vecs=frame_vecs, frame_ts=frame_ts, **audio_segs)

    meta = {
        "key": key, "chat_id": str(chat_id), "msg_id": int(msg_id),
        "file_size": int(file_size), "filename": filename,
        "fps": fps, "audio_sr": 16000, "n_frames": int(len(frame_ts)),
        "ranges": ranges, "npz": npz_path,
    }
    with open(meta_path, "w") as f:
        json.dump(meta, f, indent=2)
    sz_mb = os.path.getsize(npz_path) / 1048576.0
    print(f"movie_index: BUILT {key} ({len(frame_ts)} frames @ {fps}fps, {len(ranges)} audio segs, {sz_mb:.2f}MB) in {time.time()-t0:.1f}s")
    return meta_path

def query_index(meta_path: str, ref_path: str, cuts_path: str, pad_s: float = 4.0, merge_gap_s: float = 12.0):
    """Match a reference Short's cuts against a cached movie index in seconds -> minimal Telegram fetch ranges."""
    t0 = time.time()
    with open(meta_path) as f:
        meta = json.load(f)
    npz_path = meta.get("npz", "")
    if not npz_path or not os.path.isfile(npz_path):
        # Portable cache: the .npz sits next to its .json (e.g. restored by actions/cache on another machine).
        npz_path = os.path.join(os.path.dirname(os.path.abspath(meta_path)), meta["key"] + ".npz")
    data = np.load(npz_path)
    vecs = data["frame_vecs"].astype(np.float32)
    ts = data["frame_ts"]

    with open(cuts_path) as f:
        cuts = json.load(f)

    hits = []
    for sh in cuts:
        mid = 0.5 * (float(sh["ref_t0"]) + float(sh["ref_t1"]))
        raw = subprocess.check_output([
            "ffmpeg", "-v", "error", "-ss", f"{mid:.3f}", "-i", ref_path,
            "-frames:v", "1", "-vf", "scale=64:64", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"
        ])
        fr = np.frombuffer(raw, dtype=np.uint8).reshape((64, 64, 3))
        rv = frame_vec_32(fr).astype(np.float32)
        scores = vecs @ rv
        bi = int(np.argmax(scores))
        sc = float(scores[bi])
        mt = float(ts[bi])
        hits.append({"idx": sh["idx"], "movie_t": round(mt, 2), "score": round(sc, 3), "dur": sh["dur"]})

    # Merge matched timestamps into compact fetch ranges
    intervals = sorted([(max(0.0, h["movie_t"] - pad_s), h["movie_t"] + h["dur"] + pad_s) for h in hits if h["score"] >= 0.35])
    merged = []
    for a, b in intervals:
        if merged and a <= merged[-1][1] + merge_gap_s:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    total_s = sum(b - a for a, b in merged)
    print(f"movie_index: QUERIED {len(cuts)} cuts in {time.time()-t0:.2f}s -> {len(merged)} ranges ({total_s:.1f}s total to fetch)")
    return {"hits": hits, "ranges": [{"t": round(a, 2), "d": round(b - a, 2)} for a, b in merged]}

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--source-meta", help="Exact metadata written by tg_parallel_fetch.js to <jobs.json>.source.json")
    b.add_argument("--chat")
    b.add_argument("--msg", type=int)
    b.add_argument("--size", type=int)
    b.add_argument("--filename")
    b.add_argument("--fps", type=float, default=2.0)
    b.add_argument("--chunk", action="append", required=True, help="path:offset_s")

    q = sub.add_parser("query")
    q.add_argument("--meta", required=True)
    q.add_argument("--ref", required=True)
    q.add_argument("--cuts", required=True)
    q.add_argument("--out", required=True)

    args = ap.parse_args()
    if args.cmd == "build":
        if args.source_meta:
            with open(args.source_meta) as f:
                sm = json.load(f)
            args.chat = sm["chat_id"]
            args.msg = int(sm["msg_id"])
            args.size = int(sm["file_size"])
            args.filename = sm["filename"]
        if args.chat is None or args.msg is None or args.size is None or not args.filename:
            ap.error("build requires --source-meta or --chat, --msg, --size and --filename")
        chunks = [(c.rsplit(":", 1)[0], float(c.rsplit(":", 1)[1])) for c in args.chunk]
        build_index(args.chat, args.msg, args.size, args.filename, chunks, fps=args.fps)
    elif args.cmd == "query":
        res = query_index(args.meta, args.ref, args.cuts)
        with open(args.out, "w") as f:
            json.dump(res, f, indent=2)

if __name__ == "__main__":
    main()
