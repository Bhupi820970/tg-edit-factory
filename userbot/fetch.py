"""Get the plan's media into Raw_Media_Vault (vault first, else AUTO FILTER BOT), then dispatch render."""
import os, sys, re, json, time, random, asyncio, datetime
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
from common import log, note, load_enc, save_enc, enc_bytes, write_report, norm, nap, flood, tg_client, channels, gh_dispatch
from telethon import types, functions
from telethon.errors import ChatForwardsRestrictedError
from telethon.helpers import add_surrogate, del_surrogate

BOT = os.environ.get("FILTER_BOT", "")          # bot username (secret)
MIN, MAX = 300 * 1024 ** 2, 2 * 1024 ** 3
QRE = re.compile(r"(1080p|2160p|4k|uhd)", re.I)
BAD = re.compile(r"\b(cam|hdcam|hdts|ts|telesync|sample|trailer|screener|scr|480p|720p)\b", re.I)
DM_MAX, JOIN_MAX = 5, 6

def ep_tag(plan, ep):
    return f"S{int(plan.get('season') or 1):02d}E{int(ep):02d}"

def vinfo(m):
    d = m.document
    if not d: return None
    name = next((a.file_name for a in d.attributes if isinstance(a, types.DocumentAttributeFilename)), "") or ""
    if not ((d.mime_type or "").startswith("video") or name.lower().endswith((".mkv", ".mp4", ".avi", ".mov", ".webm"))): return None
    return {"name": name, "size": d.size, "caption": (m.message or "")[:200]}

def matches(plan, name, ep):
    n = norm(name)
    if not all(t in n.split() or t in n for t in norm(plan["title"]).split()): return False
    if plan.get("year") and str(plan["year"]) not in n and plan["content_type"] == "movie": return False
    if ep is not None and ep_tag(plan, ep).lower() not in n.replace(" ", ""): return False
    return True

def rank(line):
    res = 2160 if re.search(r"2160p|4k|uhd", line, re.I) else 1080
    codec = 0 if re.search(r"\bav1\b", line, re.I) else 1
    m = re.search(r"(\d+(?:\.\d+)?)\s*(GB|MB)", line, re.I)
    sz = int(float(m.group(1)) * (1024 ** 3 if m.group(2).upper() == "GB" else 1024 ** 2)) if m else 0
    return (res, codec, sz), sz

async def from_vault(c, vault, plan, ep, state):
    key = norm(plan["title"]) + "|" + str(plan.get("year") or "") + "|" + (ep_tag(plan, ep) if ep is not None else "")
    idx = state.setdefault("vault_index", {})
    if key in idx: return idx[key], key
    async for m in c.iter_messages(vault, limit=300):
        i = vinfo(m)
        if i and matches(plan, i["name"] + " " + i["caption"], ep):
            idx[key] = m.id; return m.id, key
    return None, key

async def from_bot(c, vault, plan, ep, state):
    if state["dms"] >= DM_MAX: log("B:cap"); return None
    bot = await c.get_entity(BOT)
    q = plan["title"] + (f" {plan['year']}" if plan.get("year") and plan["content_type"] == "movie" else "") + (f" {ep_tag(plan, ep)}" if ep is not None else "")
    last = await c.get_messages(bot, limit=1); base = last[0].id if last else 0
    await asyncio.sleep(random.uniform(5, 12))
    await flood(lambda: c.send_message(bot, q)); state["dms"] += 1; log("B:dm")
    reply = None; end = time.time() + 90
    while time.time() < end and reply is None:
        await asyncio.sleep(5)
        async for m in c.iter_messages(bot, min_id=base, limit=10):
            if not m.out and m.entities: reply = m; break
    if reply is None: log("B:noreply"); return None
    sg = add_surrogate(reply.message or ""); cands = []
    for e in reply.entities:
        if isinstance(e, types.MessageEntityTextUrl) and "start=" in e.url:
            ls = sg.rfind("\n", 0, e.offset) + 1; le = sg.find("\n", e.offset); le = len(sg) if le < 0 else le
            line = del_surrogate(sg[ls:le])
            if BAD.search(line) or not QRE.search(line): continue
            if not matches(plan, line, ep): continue
            k, sz = rank(line)
            if sz and not (MIN <= sz <= MAX): continue
            cands.append((k, line, e.url))
    note(stage="fetch", bot_lines=len(cands))
    if not cands: log("B:c0"); return None
    cands.sort(key=lambda x: x[0], reverse=True)
    _, line, url = cands[0]; note(stage="fetch", pick=line)
    payload = re.search(r"start=([\w-]+)", url).group(1)
    base2 = reply.id
    await asyncio.sleep(random.uniform(5, 12))
    await flood(lambda: c.send_message(bot, "/start " + payload)); log("B:st")
    end = time.time() + 120; msg = None
    while time.time() < end and msg is None:
        await asyncio.sleep(5)
        async for m in c.iter_messages(bot, min_id=base2, limit=10):
            if not m.out and vinfo(m): msg = m; break
    if msg is None: log("B:nofile"); return None
    await nap()
    try:
        r = await flood(lambda: c.forward_messages(vault, msg)); log("F:ok")
        return (r[0] if isinstance(r, list) else r).id
    except ChatForwardsRestrictedError:
        log("F:x"); path = await msg.download_media(file="dl_tmp.bin"); log("D:ok"); await nap()
        r = await flood(lambda: c.send_file(vault, path, supports_streaming=True, caption=""))
        os.remove(path); log("U:ok"); return r.id

async def main():
    plan = json.load(open("plan.json"))
    state = load_enc("data/state.enc", {})
    today = datetime.date.today().isoformat()
    if state.get("day") != today: state.update(day=today, dms=0, joins=0)
    c = await tg_client(); ch = await channels(c); vault = ch["Raw_Media_Vault"]
    eps = plan.get("episodes") or [None] if plan["content_type"] != "movie" else [None]
    ids = {}
    for ep in eps:
        mid, key = await from_vault(c, vault, plan, ep, state)
        if mid: log("V:hit")
        else:
            log("V:miss"); mid = await from_bot(c, vault, plan, ep, state)
            if mid: state["vault_index"][key] = mid
        if not mid:
            save_enc("data/state.enc", state); log("E:nomedia"); await c.disconnect(); return 1
        ids[str(ep) if ep is not None else "main"] = mid
    save_enc("data/state.enc", state)
    await c.disconnect()
    blob = enc_bytes(json.dumps({"plan": plan, "vault_ids": ids, "artifact": os.environ.get("WANT_ARTIFACT") == "1"}).encode()).decode()
    if os.environ.get("INLINE_RENDER") == "1":      # queue runner renders next, in the same job (no dispatch)
        open("render_blob.txt", "w").write(blob); log("R:inline")
    else:
        st = gh_dispatch("media_ready", {"blob": blob}); log(f"R:{st}")
    return 0

try:
    rc = asyncio.run(main())
except Exception as e:
    note(stage="fetch", error=f"{type(e).__name__}: {str(e)[:300]}"); log("E:fetch"); rc = 1
write_report("report_fetch.enc"); sys.exit(rc)
