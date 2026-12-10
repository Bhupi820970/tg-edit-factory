import os, re, sys, json, time, random, asyncio, base64, logging
from telethon import TelegramClient, functions, types
from telethon.sessions import StringSession
from telethon.errors import FloodWaitError, ChatForwardsRestrictedError
from nacl import public, encoding

logging.disable(logging.CRITICAL)  # public repo: keep logs generic
API_ID = int(os.environ["TG_API_ID"]); API_HASH = os.environ["TG_API_HASH"]
SESSION = os.environ["TG_SESSION"]; QUERY = os.environ.get("QUERY", "Interstellar").strip()
VAULTS = ["Raw_Media_Vault", "Music_Vault", "Final_4K_Outputs"]
MAXSIZE = 2 * 1024 ** 3
QRE = re.compile(r"(1080p|2160p|4k|uhd)", re.I)
report = {"query": QUERY, "steps": {}}
T0 = time.time()

def log(s): print(s, flush=True)

async def nap(lo=30, hi=90):
    await asyncio.sleep(random.uniform(lo, hi))

async def flood(coro_fn):
    for _ in range(3):
        try:
            return await coro_fn()
        except FloodWaitError as e:
            log(f"FLOODWAIT={e.seconds}s")
            await asyncio.sleep(e.seconds + 3)
    raise RuntimeError("flood")

def info(m):
    d = m.document
    if not d: return None
    name = ""; h = w = 0
    for a in d.attributes:
        if isinstance(a, types.DocumentAttributeFilename): name = a.file_name or ""
        if isinstance(a, types.DocumentAttributeVideo): h, w = a.h or 0, a.w or 0
    if not (d.mime_type or "").startswith("video") and not name.lower().endswith((".mkv", ".mp4", ".avi", ".mov", ".webm")):
        return None
    cap = m.message or ""
    q1080 = h >= 1080 or w >= 1920 or bool(QRE.search(name) or QRE.search(cap))
    return {"name": name, "caption": cap[:200], "size": d.size, "h": h, "w": w, "ok": q1080 and d.size <= MAXSIZE}

def score(i):
    return (i["h"] or (2160 if re.search(r"2160p|4k|uhd", i["name"] + i["caption"], re.I) else 1080), -i["size"])

async def search_chat(c, ent):
    hits = []
    for flt in (types.InputMessagesFilterVideo(), types.InputMessagesFilterDocument()):
        try:
            async for m in c.iter_messages(ent, search=QUERY, filter=flt, limit=15):
                i = info(m)
                if i: hits.append((m, i))
        except FloodWaitError as e:
            await asyncio.sleep(e.seconds + 3)
        except Exception:
            pass
        await asyncio.sleep(random.uniform(1.5, 3))
    return hits

async def main():
    c = TelegramClient(StringSession(SESSION), API_ID, API_HASH)
    await c.connect()
    if not await c.is_user_authorized():
        log("NOT_AUTHORIZED"); return 1
    log("CONNECTED")
    dialogs = [d async for d in c.iter_dialogs(limit=200)]
    # 1 vaults
    vaults = {}; created = []
    for v in VAULTS:
        for d in dialogs:
            if d.title == v and d.is_channel:
                vaults[v] = d.entity; break
        else:
            if created: await nap()
            r = await flood(lambda: c(functions.channels.CreateChannelRequest(title=v, about="", broadcast=True)))
            vaults[v] = r.chats[0]; created.append(v)
    report["steps"]["vaults"] = {"existing": [v for v in VAULTS if v not in created], "created": created}
    log(f"VAULT_OK created={len(created)} existing={len(VAULTS)-len(created)}")
    vault_ids = {getattr(e, "id", None) for e in vaults.values()}
    # 2 search
    hits = []; searched = 0
    for d in dialogs:
        e = d.entity
        if getattr(e, "id", None) in vault_ids: continue
        if isinstance(e, types.User) and not e.bot: continue
        if searched >= 60: break
        searched += 1
        for m, i in await search_chat(c, e):
            hits.append((m, i, d.name))
    good = [h for h in hits if h[1]["ok"]]
    log(f"SEARCH_HITS={len(hits)} QUALIFIED={len(good)} DIALOGS_SEARCHED={searched}")
    report["steps"]["dialog_search"] = {"dialogs": searched, "hits": [{"chat": h[2], "name": h[1]["name"], "size": h[1]["size"], "h": h[1]["h"]} for h in hits[:30]]}
    joined = False
    if not good:
        # 3 public channel search (max 1 join)
        r = await flood(lambda: c(functions.contacts.SearchRequest(q=QUERY, limit=10)))
        cands = [ch for ch in r.chats if isinstance(ch, types.Channel) and ch.username and not ch.megagroup]
        log(f"PUBLIC_CANDIDATES={len(cands)}")
        report["steps"]["public_search"] = {"candidates": [x.title for x in cands]}
        if cands:
            await nap()
            ch = cands[0]
            await flood(lambda: c(functions.channels.JoinChannelRequest(ch)))
            joined = True; report["steps"]["joined"] = ch.title
            log("JOINED=1")
            for m, i in await search_chat(c, ch):
                hits.append((m, i, ch.title))
            good = [h for h in hits if h[1]["ok"]]
            log(f"SEARCH_HITS_AFTER_JOIN={len(hits)} QUALIFIED={len(good)}")
    report["joined"] = joined
    if not good:
        log("NO_QUALIFIED_FILE"); return 0
    good.sort(key=lambda h: score(h[1]), reverse=True)
    m, i, chatname = good[0]
    report["best"] = {"chat": chatname, **i}
    log(f"BEST size={i['size']/1024**3:.2f}GB height={i['h']}")
    # 4 forward / fallback
    vault = vaults["Raw_Media_Vault"]
    await nap()
    try:
        await flood(lambda: c.forward_messages(vault, m))
        report["method"] = "forward"; log("FORWARD_OK")
    except ChatForwardsRestrictedError:
        log("FORWARD_BLOCKED")
        await nap(5, 10)
        path = await c.download_media(m, file="dl_tmp.bin")
        log(f"DOWNLOAD_OK size={os.path.getsize(path)/1024**3:.2f}GB height={i['h']}")
        await nap()
        await flood(lambda: c.send_file(vault, path, supports_streaming=True, caption=""))
        os.remove(path)
        report["method"] = "download+upload"; log("UPLOAD_OK")
    except Exception as ex:
        if "forward" in str(ex).lower() and "restrict" in str(ex).lower():
            log("FORWARD_BLOCKED(other)")
        raise
    await c.disconnect()
    return 0

def finish(rc):
    report["seconds"] = int(time.time() - T0)
    pk = public.PublicKey(open("report_pubkey.txt").read().strip().encode(), encoding.Base64Encoder())
    enc = public.SealedBox(pk).encrypt(json.dumps(report, ensure_ascii=False).encode())
    open("report.enc", "wb").write(base64.b64encode(enc))
    log(f"REPORT_ENCRYPTED total={report['seconds']}s")
    sys.exit(rc)

try:
    rc = asyncio.run(main())
except BaseException as ex:
    report["error"] = type(ex).__name__ + ": " + str(ex)[:300]
    log("ERROR " + type(ex).__name__)
    rc = 1
finish(rc)
