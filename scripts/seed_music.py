"""Decrypt song pack -> upload to Music_Vault -> encrypted catalog with librosa beat-drop estimate.
Drive mode (DRIVE_FILE_ID set): download one plain audio file from Google Drive with the read-only service account,
give it the next free catalog id, upload it to Music_Vault and add it to the encrypted catalog."""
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

def norm_n(s): return "".join(ch for ch in (s or "").lower() if ch.isalnum())

def next_id(cat):
    nums = [int(s["id"][1:]) for s in cat["songs"] if str(s.get("id", ""))[1:].isdigit()]
    return "m%02d" % (1 + max(nums or [0]))

def drive_download(fid, dest):
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaIoBaseDownload
    sa = os.environ.get("GDRIVE_SA_JSON")
    if not sa: raise RuntimeError("drive credentials missing")
    creds = service_account.Credentials.from_service_account_info(json.loads(sa), scopes=["https://www.googleapis.com/auth/drive.readonly"])
    d = build("drive", "v3", credentials=creds, cache_discovery=False)
    req = d.files().get_media(fileId=fid, supportsAllDrives=True)
    with io.FileIO(dest, "wb") as fh:
        dl = MediaIoBaseDownload(fh, req)
        done = False
        while not done:
            _, done = dl.next_chunk()
    return dest

async def main_drive():
    fid = os.environ["DRIVE_FILE_ID"].strip()
    name = os.environ.get("SONG_NAME", "").strip()
    mood = os.environ.get("SONG_MOOD", "").strip() or "plan"
    if not name: raise RuntimeError("song name missing")
    os.makedirs("songs", exist_ok=True)
    p = drive_download(fid, os.path.join("songs", "drive_song.mp3"))
    log("DL:drive")
    cat = load_enc("data/songs_catalog.enc", {"songs": []})
    if any(norm_n(s.get("name")) == norm_n(name) for s in cat["songs"]):
        log("M:dup"); note(stage="seed", drive="duplicate"); return
    sid = next_id(cat)
    drop, tempo, dur = beat_drop(p)
    c = await tg_client(); mv = (await channels(c))["Music_Vault"]
    m = await c.send_file(mv, p, caption="#" + sid)
    await c.disconnect()
    cat["songs"].append({"id": sid, "name": name[:150], "tg_message_id": m.id, "vibe": mood,
                         "beat_drop_sec": drop, "tempo": tempo, "duration": dur, "source": "drive"})
    save_enc("data/songs_catalog.enc", cat); note(stage="seed", catalog=cat["songs"], added=sid)
    log("M:1")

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
        asyncio.run(main_drive() if os.environ.get("DRIVE_FILE_ID", "").strip() else main()); rc = 0
    except Exception as e:
        note(stage="seed", error=f"{type(e).__name__}: {str(e)[:300]}"); log("E:seed"); rc = 1
    write_report("report_seed.enc"); sys.exit(rc)
