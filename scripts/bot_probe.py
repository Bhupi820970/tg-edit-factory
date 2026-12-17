"""One-off live check of the fallback filter bots (secret list). Public log = codes/counts only; details go to Saved Messages."""
import os, sys, re, asyncio, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import log, tg_client, norm

QUERIES = [q for q in (os.environ.get("PROBE_QUERIES") or "Firefly Wedding|Avengers Endgame 2019").split("|") if q.strip()][:2]

async def resolve(c, b):
    if not b.lower().startswith("name:"):
        return await c.get_entity(b.lstrip("@"))
    want = norm(b[5:]).split()
    async for d in c.iter_dialogs(limit=400):
        e = d.entity
        if getattr(e, "bot", False) and all(w in norm((d.name or "") + " " + (getattr(e, "username", "") or "")).replace(" ", "") for w in want):
            return e
    return None

def summarize(m):
    btns = [(getattr(b, "text", "") or "") for row in (m.buttons or []) for b in row]
    urls = sum(1 for row in (m.buttons or []) for b in row if "start=" in (getattr(b, "url", "") or ""))
    cbs = sum(1 for row in (m.buttons or []) for b in row if getattr(b, "data", None))
    ents = sum(1 for e in (m.entities or []) if "start=" in (getattr(e, "url", "") or ""))
    vid = 1 if (m.document and (m.document.mime_type or "").startswith("video")) else 0
    join = 1 if re.search(r"join|subscribe|channel", " ".join(btns) + " " + (m.message or ""), re.I) else 0
    fileish = sum(1 for t in btns if re.search(r"\d+(?:\.\d+)?\s*(?:GB|MB)|\b(?:mkv|mp4|1080p|2160p|4k)\b", t, re.I))
    nav = sum(1 for t in btns if re.search(r"next|page|language|quality|season|send all", t, re.I))
    return {"urls": urls + ents, "cbs": cbs, "vid": vid, "join": join, "fileish": fileish, "nav": nav, "btns": btns[:8], "text": (m.message or "")[:160]}

async def main():
    c = await tg_client(); out = []
    try:
        bots = [b.strip() for b in (os.environ.get("FALLBACK_FILTER_BOTS") or "").split(",") if b.strip()]
        for bi, b in enumerate(bots, start=2):
            try: e = await resolve(c, b)
            except Exception: e = None
            if e is None: log(f"P:b{bi}:nobot"); out.append(f"Bot {bi}: chat nahi mila"); continue
            for qi, q in enumerate(QUERIES):
                last = await c.get_messages(e, limit=1); base = last[0].id if last else 0
                await c.send_message(e, q); end = time.time() + 75; got = []
                while time.time() < end:
                    await asyncio.sleep(5)
                    got = [m async for m in c.iter_messages(e, min_id=base, limit=10) if not m.out]
                    if any(m.buttons or m.document or (m.entities and any("start=" in (getattr(x, "url", "") or "") for x in m.entities)) for m in got):
                        break
                if not got: log(f"P:b{bi}:q{qi}:noreply"); out.append(f"Bot {bi} ({getattr(e, 'username', '')}) q{qi}: koi reply nahi"); continue
                s = [summarize(m) for m in got]
                tot = {k: sum(x[k] for x in s) for k in ("urls", "cbs", "vid", "join", "fileish", "nav")}
                log(f"P:b{bi}:q{qi}:msgs={len(s)}:links={tot['urls']}:cb={tot['cbs']}:vid={tot['vid']}:join={tot['join']}:file={tot['fileish']}:nav={tot['nav']}")
                out.append(f"Bot {bi} ({getattr(e, 'username', '')}) '{q}': {len(s)} msgs, links {tot['urls']}, buttons {tot['cbs']}, video {tot['vid']}, join {tot['join']} | " +
                           " / ".join((x["text"][:80] + " " + ", ".join(x["btns"][:4])) for x in s[:2]))
                await asyncio.sleep(20)
        await c.send_message("me", ("Bot test (private):\n" + "\n".join(out))[:3900]); log("P:sent")
    finally:
        await c.disconnect()

asyncio.run(main())
