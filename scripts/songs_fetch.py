"""Get listed songs (yt-dlp best audio, full track) -> Music_Vault -> encrypted catalog. Missing ones are reported, never substituted."""
import os, sys, json, glob, asyncio, random, subprocess
sys.path.insert(0, os.path.dirname(__file__))
from common import log, note, dec_bytes, load_enc, save_enc, write_report, tg_client, channels
from seed_music import beat_drop

def ytdl(q, out):
    r = subprocess.run(["yt-dlp", "-q", "--no-playlist", "-f", "bestaudio", "-x", "--audio-format", "mp3", "--audio-quality", "0",
                        "--match-filter", "duration > 60 & duration < 600", "-o", out + ".%(ext)s", f"ytsearch1:{q}"],
                       capture_output=True, text=True, timeout=300)
    f = glob.glob(out + ".mp3")
    return f[0] if f else None, r.stderr[-300:]

async def main():
    b = os.environ["LIST_BLOB"].strip()
    items = json.loads(b) if b.startswith("[") else json.loads(dec_bytes(b.encode()))
    cat = load_enc("data/songs_catalog.enc", {"songs": []})
    have = {norm_n(s["name"]) for s in cat["songs"]}
    os.makedirs("songs_dl", exist_ok=True)
    c = await tg_client(); mv = (await channels(c))["Music_Vault"]
    n = len(cat["songs"]); missing = []; got = 0
    for it in items:
        if norm_n(it["name"]) in have: continue
        p, err = ytdl(it["name"], os.path.join("songs_dl", f"t{got}"))
        if not p:
            missing.append(it["name"]); note(stage="song", miss=it["name"], err=err); log("SG:x"); continue
        drop, tempo, dur = beat_drop(p)
        n += 1; sid = f"m{n:02d}"
        await asyncio.sleep(random.uniform(15, 35))
        m = await c.send_file(mv, p, caption="#" + sid)
        cat["songs"].append({"id": sid, "name": it["name"], "tg_message_id": m.id, "vibe": it["mood"],
                             "beat_drop_sec": drop, "tempo": tempo, "duration": dur, "source": "yt-dlp"})
        os.remove(p); got += 1; log(f"SG:{got}")
        save_enc("data/songs_catalog.enc", cat)
    await c.disconnect()
    note(stage="songs", missing=missing, got=got)
    log(f"SG:done{got}/{len(items)}")

def norm_n(s): return "".join(ch for ch in s.lower() if ch.isalnum())

try:
    asyncio.run(main()); rc = 0
except Exception as e:
    note(stage="songs", error=f"{type(e).__name__}: {str(e)[:300]}"); log("E:songs"); rc = 1
write_report("report_songs.enc"); sys.exit(rc)
