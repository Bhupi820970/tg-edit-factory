"""Speed check: cut 12 short windows spread across the biggest recent vault movie WITHOUT downloading it (tgstream)."""
import asyncio, os, sys, time, json, subprocess
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import tg_client, channels
import tgstream
async def main():
    c = await tg_client(); ch = await channels(c)
    best = None
    async for m in c.iter_messages(ch["Raw_Media_Vault"], limit=60):
        if m.file and (m.file.size or 0) > 300 * 2**20 and (not best or m.file.size > best.file.size): best = m
    if not best: print("no big file"); return
    dur = float(getattr(best.file, "duration", 0) or 6000)
    ext = os.path.splitext(best.file.name or "x.mkv")[1] or ".mkv"
    print("FILE", best.file.size // 2**20, "MB", int(dur), "s", ext, flush=True)
    jobs = [(dur * (0.05 + 0.075 * k), 2.5, f"w{k}.mp4") for k in range(12)]
    t0 = time.time(); made = await tgstream.cut_many(c, best, jobs, ext); dt = time.time() - t0
    print(f"RESULT {len(made)}/12 clips in {dt:.0f}s, pulled {tgstream.STATS['bytes'] // 2**20}MB of {best.file.size // 2**20}MB", flush=True)
    await c.disconnect()
asyncio.run(main())
