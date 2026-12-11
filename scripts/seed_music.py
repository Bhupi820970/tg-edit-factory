"""Decrypt song pack -> upload to Music_Vault -> encrypted catalog with librosa beat-drop estimate."""
import os, sys, io, json, tarfile, asyncio, random
sys.path.insert(0, os.path.dirname(__file__))
from common import log, note, dec_bytes, load_enc, save_enc, write_report, tg_client, channels, nap

def beat_drop(path):
    import librosa, numpy as np
    y, sr = librosa.load(path, sr=22050, mono=True)
    tempo, bf = librosa.beat.beat_track(y=y, sr=sr)
    bt = librosa.frames_to_time(bf, sr=sr)
    rms = librosa.feature.rms(y=y, hop_length=512)[0]; t = librosa.frames_to_time(range(len(rms)), sr=sr, hop_length=512)
    win = int(2.0 * sr / 512)
    best, bt_drop = 0, 0.0
    for i in range(win, len(rms) - win):
        if t[i] < 6 or t[i] > min(90, t[-1] - 15): continue
        rise = rms[i:i + win].mean() - rms[i - win:i].mean()
        if rise > best: best, bt_drop = rise, t[i]
    if len(bt): bt_drop = float(bt[np.argmin(np.abs(bt - bt_drop))])
    return round(bt_drop, 2), round(float(np.atleast_1d(tempo)[0]), 1), round(len(y) / sr, 1)

async def main():
    raw = dec_bytes(open("pack.enc", "rb").read())
    os.makedirs("songs", exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(raw)) as tf:
        tf.extractall("songs", filter="data")
    man = json.load(open("songs/manifest.json"))
    cat = load_enc("data/songs_catalog.enc", {"songs": []})
    have = {s["id"] for s in cat["songs"]}
    c = await tg_client(); mv = (await channels(c))["Music_Vault"]
    n = 0
    for s in man:
        if s["id"] in have: continue
        p = os.path.join("songs", s["file"])
        drop, tempo, dur = beat_drop(p)
        if n: await asyncio.sleep(random.uniform(20, 45))
        m = await c.send_file(mv, p, caption="#" + s["id"])
        cat["songs"].append({"id": s["id"], "name": s["name"], "tg_message_id": m.id, "vibe": s["vibe"],
                             "beat_drop_sec": drop, "tempo": tempo, "duration": dur}); n += 1
        log(f"M:{n}")
    await c.disconnect()
    save_enc("data/songs_catalog.enc", cat); note(stage="seed", catalog=cat["songs"])
if __name__ == "__main__":
    try:
        asyncio.run(main()); rc = 0
    except Exception as e:
        note(stage="seed", error=f"{type(e).__name__}: {str(e)[:300]}"); log("E:seed"); rc = 1
    write_report("report_seed.enc"); sys.exit(rc)
