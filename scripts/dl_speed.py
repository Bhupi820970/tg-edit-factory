"""Download speed check: biggest recent video in Raw_Media_Vault with the multi-connection downloader."""
import asyncio, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import tg_client, channels
import fastdl
async def main():
    c = await tg_client(); ch = await channels(c)
    best = None
    async for m in c.iter_messages(ch["Raw_Media_Vault"], limit=60):
        if m.file and (m.file.size or 0) > 300 * 2**20 and (not best or m.file.size > best.file.size): best = m
    if not best: print("no big file"); return
    t0 = time.time(); await fastdl.fast_download(c, best, "x.bin"); dt = time.time() - t0
    print(f"SPEED {best.file.size / 2**20:.0f}MB in {dt:.0f}s = {best.file.size / 2**20 / dt:.1f} MB/s"); os.remove("x.bin")
    await c.disconnect()
asyncio.run(main())
