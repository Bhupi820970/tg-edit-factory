#!/usr/bin/env python3
"""End-to-end Clone Engine orchestrator (data-only JSON config)."""
import argparse, json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))

def run_step(cmd):
    print(">>", " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True, help="Path to data-only JSON project config")
    args = ap.parse_args()
    with open(args.config) as f:
        cfg = json.load(f)

    work_dir = cfg["work_dir"]
    os.makedirs(work_dir, exist_ok=True)
    ref = cfg["ref"]
    sources = cfg["sources"]

    cuts_json = os.path.join(work_dir, "cuts.json")
    timeline_json = os.path.join(work_dir, "timeline_matched.json")
    whisper_json = cfg.get("whisper_json", os.path.join(work_dir, "whisper.json"))
    subs_json = os.path.join(work_dir, "subtitles.json")
    qc_dir = os.path.join(work_dir, "qc")

    # Stage (a): Detect cuts if no seed timeline
    if not cfg.get("seed_timeline"):
        run_step([sys.executable, os.path.join(HERE, "detect_cuts.py"), "--ref", ref, "--out", cuts_json])

    # Stage (b): Match shots + dual-lock audio sync + tone match
    m_cmd = [sys.executable, os.path.join(HERE, "match_shots.py"), "--ref", ref, "--out", timeline_json, "--sources", *sources]
    if cfg.get("seed_timeline"):
        m_cmd += ["--seed-timeline", cfg["seed_timeline"]]
    else:
        m_cmd += ["--cuts", cuts_json]
    run_step(m_cmd)

    # Stage (c & d): Transcribe + align subtitles
    t_cmd = [sys.executable, os.path.join(HERE, "transcribe_subs.py"), "--ref", ref, "--whisper-json", whisper_json, "--out", subs_json]
    if cfg.get("sub_corrections"):
        t_cmd += ["--corrections", cfg["sub_corrections"]]
    if cfg.get("whisper_prompt"):
        t_cmd += ["--prompt", cfg["whisper_prompt"]]
    run_step(t_cmd)

    # Stage (e): Render Skywalker 4K template
    r_cmd = [sys.executable, os.path.join(HERE, "template_skywalker.py"),
             "--ref", ref, "--timeline", timeline_json, "--subs", subs_json, "--out", cfg["out"]]
    if cfg.get("montage"):
        r_cmd += ["--montage", cfg["montage"]]
    if cfg.get("dur"):
        r_cmd += ["--dur", str(cfg["dur"])]
    run_step(r_cmd)

    # Stage (f): Automated QC
    run_step([sys.executable, os.path.join(HERE, "qc_verify.py"),
              "--ref", ref, "--out", cfg["out"], "--timeline", timeline_json, "--subs", subs_json, "--qc-dir", qc_dir])

if __name__ == "__main__":
    main()
