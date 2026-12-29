#!/usr/bin/env python3
"""Stage (c & d): Whisper word-level transcription -> exact lip-synced subtitles.json."""
import argparse, json, os, subprocess
import numpy as np
from scipy.io import wavfile

def extract_wav(ref_path: str, wav_path: str):
    subprocess.run([
        "ffmpeg", "-y", "-v", "error", "-i", ref_path,
        "-vn", "-ac", "1", "-ar", "16000", wav_path
    ], check=True)

def run_whisper(wav_path: str, model_name: str = "small.en", prompt: str = None):
    from faster_whisper import WhisperModel
    sr, data = wavfile.read(wav_path)
    audio = data.astype(np.float32) / 32768.0
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    kw = dict(word_timestamps=True, vad_filter=False, beam_size=5)
    if prompt:
        kw["initial_prompt"] = prompt
    segs, _ = model.transcribe(audio, **kw)
    out = []
    for s in segs:
        out.append({
            "t0": round(float(s.start), 3),
            "t1": round(float(s.end), 3),
            "text": s.text.strip(),
            "words": [
                {"w": w.word.strip(), "t0": round(float(w.start), 3), "t1": round(float(w.end), 3), "p": round(float(w.probability), 3)}
                for w in (s.words or []) if w.word.strip()
            ]
        })
    return out

def wrap_words(words, max_chars: int = 32):
    if not words:
        return []
    full = " ".join(w["w"] for w in words)
    if len(full) <= max_chars:
        return [words]
    best_split, best_diff = 1, 1e9
    for i in range(1, len(words)):
        l1 = len(" ".join(w["w"] for w in words[:i]))
        l2 = len(" ".join(w["w"] for w in words[i:]))
        if max(l1, l2) < best_diff:
            best_diff = max(l1, l2)
            best_split = i
    return [words[:best_split], words[best_split:]]

def redistribute_words(orig_words, new_text: str):
    """Map corrected text onto exact Whisper word span [orig_t0, orig_t1] with proportional word durations."""
    tokens = [tok.upper() for tok in new_text.strip().split() if tok.strip()]
    if not tokens or not orig_words:
        return []
    if len(tokens) == len(orig_words):
        return [{"w": tok, "t0": orig_words[i]["t0"], "t1": orig_words[i]["t1"]} for i, tok in enumerate(tokens)]
    t0 = float(orig_words[0]["t0"])
    t1 = float(orig_words[-1]["t1"])
    span = max(0.05, t1 - t0)
    weights = [max(1, len(tok)) for tok in tokens]
    total_w = float(sum(weights))
    out = []
    cur = t0
    for i, (tok, wt) in enumerate(zip(tokens, weights)):
        nxt = t1 if i == len(tokens) - 1 else round(cur + span * (wt / total_w), 3)
        out.append({"w": tok, "t0": round(cur, 3), "t1": round(max(cur + 0.02, nxt), 3)})
        cur = nxt
    return out

def build_subtitles(whisper_segs, corrections_cfg=None, tail_pad: float = 0.08):
    """Build final subtitle blocks with exact Whisper word timestamps."""
    blocks = []
    if isinstance(corrections_cfg, list):
        # Legacy curated word-array list
        for blk in corrections_cfg:
            words = blk["words"]
            if not words:
                continue
            t0 = round(float(words[0]["t0"]), 3)
            t1 = round(float(words[-1]["t1"]) + tail_pad, 3)
            blocks.append({
                "t0": t0, "t1": t1,
                "text": " ".join(w["w"] for w in words),
                "lines": wrap_words(words, max_chars=blk.get("max_chars", 32)),
                "words": words,
                "whisper_t0": t0,
                "whisper_t1": round(float(words[-1]["t1"]), 3),
            })
    else:
        # Optional dict corrections: {"by_index": {"1": "A LOT.", "11": "DELETE"}}
        by_idx = (corrections_cfg or {}).get("by_index", {})
        for idx, s in enumerate(whisper_segs):
            raw_words = [{"w": w["w"].upper(), "t0": w["t0"], "t1": w["t1"]} for w in s["words"]]
            if not raw_words:
                continue
            override = by_idx.get(str(idx))
            if override is not None:
                if override.strip() in ("", "DELETE"):
                    continue
                words = redistribute_words(raw_words, override)
            else:
                words = raw_words
            if not words:
                continue
            t0 = round(float(words[0]["t0"]), 3)
            t1 = round(float(words[-1]["t1"]) + tail_pad, 3)
            blocks.append({
                "t0": t0, "t1": t1,
                "text": " ".join(w["w"] for w in words),
                "lines": wrap_words(words, max_chars=32),
                "words": words,
                "whisper_t0": round(float(raw_words[0]["t0"]), 3),
                "whisper_t1": round(float(raw_words[-1]["t1"]), 3),
            })

    for i in range(len(blocks) - 1):
        if blocks[i]["t1"] > blocks[i + 1]["t0"] - 0.02:
            blocks[i]["t1"] = round(max(blocks[i]["t0"] + 0.05, blocks[i + 1]["t0"] - 0.02), 3)
    return blocks

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True)
    ap.add_argument("--whisper-json", required=True)
    ap.add_argument("--corrections", help="Optional data-only JSON with corrections")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="small.en")
    ap.add_argument("--prompt", default=None)
    args = ap.parse_args()

    if not os.path.exists(args.whisper_json):
        wav = args.whisper_json + ".wav"
        extract_wav(args.ref, wav)
        segs = run_whisper(wav, args.model, args.prompt)
        with open(args.whisper_json, "w") as f:
            json.dump(segs, f, indent=2)
    else:
        with open(args.whisper_json) as f:
            segs = json.load(f)

    corr = None
    if args.corrections and os.path.exists(args.corrections):
        with open(args.corrections) as f:
            corr = json.load(f)

    blocks = build_subtitles(segs, corr)
    with open(args.out, "w") as f:
        json.dump(blocks, f, indent=2)
    print(f"transcribe_subs: {len(blocks)} subtitle blocks -> {args.out}")

if __name__ == "__main__":
    main()
