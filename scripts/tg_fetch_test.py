import os, re, sys, json, time, random, asyncio, base64, logging
from telethon import TelegramClient, functions, types
from telethon.sessions import StringSession
from telethon.errors import FloodWaitError, ChatForwardsRestrictedError
from nacl import public, encoding

logging.disable(logging.CRITICAL)  # public repo: coded logs only
API_ID = int(os.environ["TG_API_ID"]); API_HASH = os.environ["TG_API_HASH"]
SESSION = os.environ["TG_SESSION"]; QUERY = os.environ["QUERY"].strip()
TG = json.loads(os.environ["TARGETS"])  # {"groups":[..],"bot":"..","leave":".."}
VAULTS = ["Raw_Media_Vault", "Music_Vault", "Final_4K_Outputs"]
MINSIZE = 300 * 1024 ** 2; MAXSIZE = 2 * 1024 ** 3
QRE = re.compile(r"(1080p|2160p|4k|uhd)", re.I)
BAD = re.compile(r"\b(cam|hdcam|hdts|ts|telesync|sample|trailer|screener|scr)\b", re.I)
report = {"query": QUERY, "steps": {}}
T0 = time.time(); JOINS = 0

def log(s): print(s, flush=True)
async def nap(lo=30, hi=90): await asyncio.sleep(random.uniform(lo, hi))

async def flood(fn):
    for _ in range(3):
        try: return await fn()
        except FloodWaitError as e:
            log(f"W:{e.seconds}"); await asyncio.sleep(e.seconds + 3)
    raise RuntimeError("flood")

def size_of(txt):
    m = re.search(r"(\d+(?:\.\d+)?)\s*(GB|MB)", txt, re.I)
    if not m: return None
    return int(float(m.group(1)) * (1024 ** 3 if m.group(2).upper() == "GB" else 1024 ** 2))

def info(m):
    d = m.document
    if not d: return None
    name = ""; h = w = 0; dur = 0
    for a in d.attributes:
        if isinstance(a, types.DocumentAttributeFilename): name = a.file_name or ""
        if isinstance(a, types.DocumentAttributeVideo): h, w, dur = a.h or 0, a.w or 0, a.duration or 0
    if not (d.mime_type or "").startswith("video") and not name.lower().endswith((".mkv", ".mp4", ".avi", ".mov", ".webm")):
        return None
    cap = m.message or ""
    q = (max(h, w) >= 1080 and min(h, w) >= 700) or bool(QRE.search(name) or QRE.search(cap))
    ok = q and MINSIZE <= d.size <= MAXSIZE and not BAD.search(name + " " + cap)
    return {"name": name, "caption": cap[:200], "size": d.size, "h": h, "w": w, "dur": dur, "ok": ok}

def score(i):
    t = i["name"] + i["caption"]
    res = max(i["h"], i["w"]) or (2160 if re.search(r"2160p|4k|uhd", t, re.I) else 1080)
    return (res, i["size"])

async def search_chat(c, ent):
    hits = []
    for flt in (types.InputMessagesFilterVideo(), types.InputMessagesFilterDocument()):
        try:
            async for m in c.iter_messages(ent, search=QUERY, filter=flt, limit=20):
                i = info(m)
                if i: hits.append((m, i))
        except FloodWaitError as e: await asyncio.sleep(e.seconds + 3)
        except Exception: pass
        await asyncio.sleep(random.uniform(1.5, 3))
    return hits

def norm(s): return re.sub(r"\s+", " ", (s or "").strip().lower())

async def join_by_title(c, title):
    global JOINS
    r = await flood(lambda: c(functions.contacts.SearchRequest(q=title, limit=15)))
    chans = [x for x in r.chats if isinstance(x, types.Channel)]
    exact = [x for x in chans if norm(x.title) == norm(title)]
    pick = (exact or [x for x in chans if norm(title) in norm(x.title)] or [None])[0]
    report["steps"].setdefault("resolve", {})[title] = [x.title for x in chans][:10]
    if not pick or JOINS >= 2: return None
    await nap()
    await flood(lambda: c(functions.channels.JoinChannelRequest(pick)))
    JOINS += 1; log(f"J:{JOINS}")
    return pick

async def bot_flow(c, bot, vault_best):
    """DM the bot once, read reply, pick a file. returns (msg, info) or None"""
    global JOINS
    last = (await c.get_messages(bot, limit=1))
    base = last[0].id if last else 0
    await asyncio.sleep(random.uniform(5, 12))
    await flood(lambda: c.send_message(bot, QUERY))
    log("B:dm")
    replies = []; seen = set(); best_btn = None
    end = time.time() + 90
    while time.time() < end:
        await asyncio.sleep(5)
        async for m in c.iter_messages(bot, min_id=base, limit=20):
            if m.out or m.id in seen: continue
            seen.add(m.id); replies.append(m)
            i = info(m)
            if i and i["ok"]:
                report["steps"]["bot_direct_file"] = i; return m, i
        if any(m.buttons for m in replies) and time.time() > end - 60: break
    rep = []
    cands = []
    for m in replies:
        rep.append({"text": (m.message or "")[:300], "buttons": [[(b.text, b.url or "", bool(b.data)) for b in row] for row in (m.buttons or [])][:15]})
        for row in (m.buttons or []):
            for b in row:
                t = b.text or ""
                if BAD.search(t): continue
                sz = size_of(t)
                if QRE.search(t) and (sz is None or MINSIZE <= sz <= MAXSIZE):
                    res = 2160 if re.search(r"2160p|4k|uhd", t, re.I) else 1080
                    cands.append(((res, sz or 0), b, m))
    report["steps"]["bot_replies"] = rep
    log(f"B:r{len(replies)}c{len(cands)}")
    if not cands: return None
    cands.sort(key=lambda x: x[0], reverse=True)
    _, b, m = cands[0]
    report["steps"]["bot_pick"] = b.text
    await asyncio.sleep(random.uniform(5, 12))
    base2 = max([x.id for x in replies] + [base])
    if b.url:
        mm = re.search(r"t\.me/[^?/]+\?start=([\w-]+)", b.url)
        if mm: await flood(lambda: c.send_message(bot, "/start " + mm.group(1)))
        else: return None
    else:
        try: await b.click()
        except Exception: pass
    log("B:click")
    end = time.time() + 90; unlocked = False
    while time.time() < end:
        await asyncio.sleep(5)
        async for x in c.iter_messages(bot, min_id=base2, limit=20):
            if x.out: continue
            i = info(x)
            if i: report["steps"]["bot_file"] = i; return x, i
            # force-subscribe gate: join at most that one channel
            if not unlocked and x.buttons:
                for row in x.buttons:
                    for bb in row:
                        if bb.url and re.search(r"t\.me/(\+|joinchat/|[A-Za-z]\w{4,})", bb.url) and "?start=" not in bb.url:
                            report["steps"]["unlock_url_text"] = bb.text
                            try:
                                await nap(); ent = await c.get_entity(bb.url) if False else None
                                if "+" in bb.url or "joinchat" in bb.url:
                                    h = bb.url.split("/")[-1].lstrip("+")
                                    await flood(lambda: c(functions.messages.ImportChatInviteRequest(h)))
                                else:
                                    ent = await c.get_entity(bb.url.split("/")[-1].split("?")[0])
                                    await flood(lambda: c(functions.channels.JoinChannelRequest(ent)))
                                unlocked = True; JOINS += 1; log("J:u")
                            except Exception as e:
                                report["steps"]["unlock_err"] = type(e).__name__
                                unlocked = True
                            break
                    if unlocked: break
                if unlocked and b.url and mm:
                    await asyncio.sleep(5); await flood(lambda: c.send_message(bot, "/start " + mm.group(1)))
    return None

async def main():
    c = TelegramClient(StringSession(SESSION), API_ID, API_HASH)
    await c.connect()
    if not await c.is_user_authorized(): log("S0:x"); return 1
    log("S0:ok")
    dialogs = [d async for d in c.iter_dialogs()]
    report["steps"]["dialogs"] = [{"t": d.name, "archived": d.archived, "kind": ("bot" if isinstance(d.entity, types.User) and d.entity.bot else "user" if isinstance(d.entity, types.User) else "mega" if getattr(d.entity, "megagroup", False) else "chan" if isinstance(d.entity, types.Channel) else "grp")} for d in dialogs]
    log(f"S0:d{len(dialogs)}a{sum(1 for d in dialogs if d.archived)}")
    # leave irrelevant channel
    lv = norm(TG.get("leave", ""))
    if lv:
        for d in dialogs:
            if d.is_channel and norm(d.name) == lv:
                await flood(lambda: c(functions.channels.LeaveChannelRequest(d.entity)))
                report["steps"]["left"] = d.name; log("L:1"); await asyncio.sleep(random.uniform(5, 10)); break
        dialogs = [d for d in dialogs if not (d.is_channel and norm(d.name) == lv)]
    # vaults
    vaults = {}; created = []
    for v in VAULTS:
        for d in dialogs:
            if d.name == v and d.is_channel: vaults[v] = d.entity; break
        else:
            if created: await nap()
            r = await flood(lambda: c(functions.channels.CreateChannelRequest(title=v, about="", broadcast=True)))
            vaults[v] = r.chats[0]; created.append(v)
    log(f"S1:{len(created)}{len(VAULTS)-len(created)}")
    vault_ids = {getattr(e, "id", None) for e in vaults.values()}
    # find groups
    targets = []; not_found = []
    for g in TG["groups"]:
        d = next((d for d in dialogs if norm(d.name) == norm(g)), None)
        if d: targets.append(d.entity); continue
        report["steps"].setdefault("not_in_dialogs", []).append(g)
    hits = []
    for e in targets:
        for m, i in await search_chat(c, e): hits.append((m, i, getattr(e, "title", "")))
    good = [h for h in hits if h[1]["ok"]]
    # join missing groups one by one only if still nothing
    for g in report["steps"].get("not_in_dialogs", []):
        if good or JOINS >= 2: break
        ent = await join_by_title(c, g)
        if ent:
            report["steps"].setdefault("joined", []).append(ent.title)
            for m, i in await search_chat(c, ent): hits.append((m, i, ent.title))
            good = [h for h in hits if h[1]["ok"]]
    log(f"S2:h{len(hits)}q{len(good)}")
    report["steps"]["group_hits"] = [{"chat": h[2], **h[1]} for h in hits[:30]]
    chosen = None
    if good:
        good.sort(key=lambda h: score(h[1]), reverse=True)
        chosen = (good[0][0], good[0][1], good[0][2])
    else:
        # bot DM
        bname = norm(TG.get("bot", ""))
        bot = None
        for d in dialogs:
            if isinstance(d.entity, types.User) and d.entity.bot and (norm(d.name) == bname or bname in norm(d.name)):
                bot = d.entity; break
        if not bot:
            r = await flood(lambda: c(functions.contacts.SearchRequest(q=TG.get("bot", ""), limit=10)))
            us = [u for u in r.users if u.bot]
            report["steps"]["bot_search"] = [(u.first_name, u.username) for u in us]
            ex = [u for u in us if norm(u.first_name) == bname]
            bot = (ex or us or [None])[0]
        if bot:
            res = await bot_flow(c, bot, None)
            if res: chosen = (res[0], res[1], "bot")
        else:
            log("B:none")
    if not chosen:
        log("F:-"); report["result"] = "nothing"; return 0
    m, i, src = chosen
    report["best"] = {"src": src, **i}
    log("P:ok")
    vault = vaults["Raw_Media_Vault"]
    await nap()
    try:
        await flood(lambda: c.forward_messages(vault, m))
        report["method"] = "forward"; log("F:ok")
    except ChatForwardsRestrictedError:
        log("F:x"); await nap(5, 10)
        path = await c.download_media(m, file="dl_tmp.bin")
        log("D:ok"); await nap()
        await flood(lambda: c.send_file(vault, path, supports_streaming=True, caption=""))
        os.remove(path); report["method"] = "download+upload"; log("U:ok")
    vm = await c.get_messages(vault, limit=1)
    report["vault_last"] = {"has_doc": bool(vm and vm[0].document), "size": vm[0].document.size if vm and vm[0].document else 0}
    await c.disconnect()
    return 0

def finish(rc):
    report["seconds"] = int(time.time() - T0)
    pk = public.PublicKey(open("report_pubkey.txt").read().strip().encode(), encoding.Base64Encoder())
    open("report.enc", "wb").write(base64.b64encode(public.SealedBox(pk).encrypt(json.dumps(report, ensure_ascii=False).encode())))
    log(f"R:ok t={report['seconds']}"); sys.exit(rc)

try: rc = asyncio.run(main())
except BaseException as ex:
    report["error"] = type(ex).__name__ + ": " + str(ex)[:300]; log("E:1"); rc = 1
finish(rc)
