"""Edit_Data_Vault cache (data only): tiny JSON per title/source with subtitles + scene index (matched dialogue
blocks, montage shots). Read before a render so repeat edits skip re-scanning; written after a render.
Fail-safe: every error -> short coded warning (no titles/ids), never fails the edit."""
import io, json, re, random, hashlib
from common import log, norm

VAULT = "Edit_Data_Vault"
VER = 1

def src_key(plan, k):
    base = norm(plan.get("title") or "") + "|" + str(plan.get("year") or "") + "|" + str(plan.get("season") or "") + "|" + str(k)
    return hashlib.sha1(base.encode()).hexdigest()[:16]

def topic_title(plan):
    t = re.sub(r"\s+", " ", str(plan.get("title") or "untitled")).strip()[:90]
    return t + (f" ({plan['year']})" if plan.get("year") else "")

def block_key(start_txt, end_txt):
    return norm(start_txt or "")[:80] + "|" + norm(end_txt or "")[:80]

async def _vault(c):
    async for d in c.iter_dialogs():
        if d.name == VAULT and getattr(d, "is_channel", False):
            return d.entity
    return None

async def _topics(c, ch):
    from telethon import functions
    try:
        res = await c(functions.messages.GetForumTopicsRequest(peer=ch, offset_date=0, offset_id=0, offset_topic=0, limit=100))
    except Exception:
        res = await c(functions.channels.GetForumTopicsRequest(channel=ch, offset_date=0, offset_id=0, offset_topic=0, limit=100))
    return {getattr(t, "title", None): getattr(t, "id", None) for t in getattr(res, "topics", []) if getattr(t, "id", None)}

async def load(c, plan, keys):
    """-> {src_key_name: cache dict}; {} on any problem"""
    out = {}
    try:
        ch = await _vault(c)
        if ch is None: log("VC:w:novault"); return {}
        tid = (await _topics(c, ch)).get(topic_title(plan))
        if not tid: log("VC:miss"); return {}
        want = {f"tgef_cache_{src_key(plan, k)}.json": k for k in keys}
        async for m in c.iter_messages(ch, reply_to=tid, limit=200):
            fn = getattr(getattr(m, "file", None), "name", None)
            if fn in want and want[fn] not in out and (m.file.size or 0) < 8 * 2**20:
                b = io.BytesIO(); await c.download_media(m, file=b)
                d = json.loads(b.getvalue().decode())
                if isinstance(d, dict) and d.get("v") == VER: out[want[fn]] = d
        log(f"VC:hit:{len(out)}")
    except Exception as e:
        log(f"VC:w:load:{type(e).__name__}"); return {}
    return out

async def save(c, plan, caches):
    """caches: {k: dict}; one small JSON file per source into the title topic (created when missing)"""
    try:
        if not caches: return
        ch = await _vault(c)
        if ch is None: log("VC:w:novault"); return
        from telethon import functions
        tt = topic_title(plan); tid = (await _topics(c, ch)).get(tt)
        if not tid:
            upd = await c(functions.messages.CreateForumTopicRequest(peer=ch, title=tt, random_id=random.getrandbits(63)))
            for u in getattr(upd, "updates", []):
                msg = getattr(u, "message", None)
                if msg and getattr(msg, "id", None): tid = msg.id; break
            if not tid: tid = (await _topics(c, ch)).get(tt)
        if not tid: log("VC:w:notopic"); return
        for k, d in caches.items():
            d = {**d, "v": VER}
            b = io.BytesIO(json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode()); b.name = f"tgef_cache_{src_key(plan, k)}.json"
            await c.send_file(ch, b, reply_to=tid, force_document=True, caption="edit cache v1")
        log(f"VC:saved:{len(caches)}")
    except Exception as e:
        log(f"VC:w:save:{type(e).__name__}")

def merge(old, new):
    """keep old knowledge, newest wins per block; subs kept when the new run had none (streaming)"""
    o = dict(old or {}); n = dict(new or {})
    out = {"v": VER, "subs": n.get("subs") or o.get("subs") or [],
           "blocks": {**(o.get("blocks") or {}), **(n.get("blocks") or {})},
           "shots": sorted(set(round(float(x), 2) for x in (o.get("shots") or []) + (n.get("shots") or [])))[-400:],
           "duration": n.get("duration") or o.get("duration")}
    return out
