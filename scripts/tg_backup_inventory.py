"""Read-only inventory for the Telegram backup. Public log: counts only. Details: sealed report artifact."""
import asyncio, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import write_report, note
from telethon import TelegramClient, functions
from telethon.sessions import StringSession
from telethon.tl.types import DocumentAttributeAudio, DocumentAttributeFilename, DocumentAttributeVideo

async def topics(c, ent):
    try:
        res = await c(functions.messages.GetForumTopicsRequest(peer=ent, offset_date=0, offset_id=0, offset_topic=0, limit=100))
        return [(t.id, getattr(t, "title", ""), getattr(t, "top_message", None)) for t in res.topics]
    except Exception as e:
        return [("err", type(e).__name__, None)]

def finfo(m):
    d = m.document
    if not d:
        return None
    name = ""; dur = None; kind = "doc"
    for a in d.attributes:
        if isinstance(a, DocumentAttributeFilename):
            name = a.file_name
        if isinstance(a, DocumentAttributeAudio):
            dur = a.duration; kind = "audio"
        if isinstance(a, DocumentAttributeVideo):
            dur = a.duration; kind = "video"
    return {"id": m.id, "name": name, "dur": dur, "kind": kind, "size": d.size, "mime": d.mime_type,
            "topic": getattr(getattr(m, "reply_to", None), "reply_to_top_id", None) or getattr(getattr(m, "reply_to", None), "reply_to_msg_id", None),
            "date": str(m.date), "caption": (m.message or "")[:120]}

async def main():
    c = TelegramClient(StringSession(os.environ["TG_SESSION"]), int(os.environ["TG_API_ID"]), os.environ["TG_API_HASH"])
    await c.connect()
    if not await c.is_user_authorized():
        print("INV:not_authorized"); return
    dl = []
    async for d in c.iter_dialogs(limit=None):
        e = d.entity
        if not (d.is_channel or d.is_group):
            continue
        item = {"title": d.name, "id": d.id, "forum": bool(getattr(e, "forum", False)), "broadcast": bool(getattr(e, "broadcast", False)),
                "megagroup": bool(getattr(e, "megagroup", False))}
        try:
            item["msgs"] = (await c.get_messages(e, limit=0)).total
        except Exception:
            item["msgs"] = None
        if item["forum"]:
            item["topics"] = await topics(c, e)
        t = (d.name or "").lower()
        if any(k in t for k in ("sky", "song", "vault", "raw", "4k", "data", "backup", "music", "stock")):
            files = []
            try:
                async for m in c.iter_messages(e, limit=3000):
                    f = finfo(m)
                    if f:
                        files.append(f)
            except Exception as ex:
                item["scan_err"] = type(ex).__name__
            item["files_n"] = len(files)
            item["bytes"] = sum(f["size"] or 0 for f in files)
            item["files"] = files
        dl.append(item)
    try:
        fl = await c(functions.messages.GetDialogFiltersRequest())
        filters = []
        for f in getattr(fl, "filters", fl):
            tt = getattr(f, "title", None)
            filters.append({"title": getattr(tt, "text", str(tt)) if tt else None, "n": len(getattr(f, "include_peers", []) or [])})
        note(filters=filters)
    except Exception as ex:
        note(filters_err=type(ex).__name__)
    note(dialogs=dl)
    print(f"INV:dialogs={len(dl)}:scanned={sum(1 for x in dl if 'files_n' in x)}", flush=True)
    write_report("inv_report.enc")
    await c.disconnect()

asyncio.run(main())
