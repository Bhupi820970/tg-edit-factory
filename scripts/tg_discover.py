"""Find public Telegram channels/groups/bots for given keywords. Output only to an encrypted file (public repo: no plain logs)."""
import os, sys, json, asyncio
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import log, tg_client
from telethon import functions, types

async def main():
    kws = [k.strip() for k in os.environ.get("KEYWORDS", "").split("|") if k.strip()]
    c = await tg_client(); out = {}
    for q in kws:
        try:
            r = await c(functions.contacts.SearchRequest(q=q, limit=40))
        except Exception as e:
            out[q] = {"error": str(e)[:120]}; continue
        rows = []
        for ch in r.chats:
            rows.append({"t": "group" if getattr(ch, "megagroup", False) else "channel", "title": getattr(ch, "title", ""),
                         "user": getattr(ch, "username", None), "members": getattr(ch, "participants_count", None)})
        for u in r.users:
            if getattr(u, "bot", False):
                rows.append({"t": "bot", "title": (u.first_name or ""), "user": u.username})
        out[q] = rows; log("S:ok"); await asyncio.sleep(4)
    await c.disconnect()
    json.dump(out, open("discover.json", "w"), indent=1, ensure_ascii=False)

asyncio.run(main())
