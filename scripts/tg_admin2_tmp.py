"""Temporary: check / add the second admin on repo-related channels. Public log: counts only. Details: sealed report."""
import asyncio, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import write_report, note
from telethon import TelegramClient, functions
from telethon.sessions import StringSession
from telethon.tl.types import (ChatAdminRights, Channel, Chat, ChannelParticipantAdmin, ChannelParticipantCreator,
                               ChannelParticipantsAdmins, ChatParticipantAdmin, ChatParticipantCreator)
from telethon.errors import FloodWaitError

MODE = os.environ.get("MODE", "check").strip().lower()
TARGET = os.environ.get("ADMIN_USER", "").strip().lstrip("@")
RIGHTS = dict(change_info=True, post_messages=True, edit_messages=True, delete_messages=True, ban_users=True,
              invite_users=True, pin_messages=True, add_admins=True, manage_call=True, other=True, manage_topics=True,
              post_stories=True, edit_stories=True, delete_stories=True)
KEYS = ("backup", "vault", "4k", "data", "song", "music", "raw", "failed plan", "gemi", "output", "gemini collab")

def related(title):
    t = (title or "").lower()
    return any(k in t for k in KEYS)

async def call(c, req):
    for _ in range(3):
        try:
            return await c(req)
        except FloodWaitError as e:
            if e.seconds > 300:
                raise
            await asyncio.sleep(e.seconds + 2)
    return await c(req)

def missing_rights(r):
    if r is None:
        return list(RIGHTS)
    return [k for k in RIGHTS if not getattr(r, k, False)]

async def inspect(c, d, tuid):
    e = d.entity
    info = {"title": d.name, "kind": "channel" if isinstance(e, Channel) and e.broadcast else
            ("forum" if isinstance(e, Channel) and getattr(e, "forum", False) else
             ("megagroup" if isinstance(e, Channel) else "basic_group")),
            "related": related(d.name), "admins": []}
    me_part = None
    if isinstance(e, Channel):
        info["me_creator"] = bool(e.creator)
        ar = getattr(e, "admin_rights", None)
        info["me_admin"] = bool(ar) or bool(e.creator)
        info["me_add_admins"] = bool(e.creator) or bool(ar and ar.add_admins)
        res = await call(c, functions.channels.GetParticipantsRequest(channel=e, filter=ChannelParticipantsAdmins(),
                                                                      offset=0, limit=100, hash=0))
        users = {u.id: u for u in res.users}
        for p in res.participants:
            u = users.get(p.user_id)
            a = {"username": getattr(u, "username", None), "bot": bool(getattr(u, "bot", False)),
                 "role": "creator" if isinstance(p, ChannelParticipantCreator) else "admin",
                 "rank": getattr(p, "rank", None), "is_target": p.user_id == tuid}
            if a["is_target"]:
                a["missing_rights"] = [] if isinstance(p, ChannelParticipantCreator) else missing_rights(getattr(p, "admin_rights", None))
            info["admins"].append(a)
    elif isinstance(e, Chat):
        full = await call(c, functions.messages.GetFullChatRequest(chat_id=e.id))
        info["me_creator"] = bool(e.creator)
        parts = getattr(full.full_chat.participants, "participants", []) or []
        users = {u.id: u for u in full.users}
        me = await c.get_me()
        info["me_admin"] = bool(e.creator)
        for p in parts:
            if p.user_id == me.id and isinstance(p, (ChatParticipantAdmin, ChatParticipantCreator)):
                info["me_admin"] = True
            if isinstance(p, (ChatParticipantAdmin, ChatParticipantCreator)):
                u = users.get(p.user_id)
                info["admins"].append({"username": getattr(u, "username", None), "bot": bool(getattr(u, "bot", False)),
                                       "role": "creator" if isinstance(p, ChatParticipantCreator) else "admin",
                                       "rank": None, "is_target": p.user_id == tuid})
        info["me_add_admins"] = info["me_admin"]  # basic groups: admins can add admins only if creator allows; try and report
    t = [a for a in info["admins"] if a["is_target"]]
    info["target_admin"] = bool(t)
    info["target_role"] = t[0]["role"] if t else None
    info["target_rank"] = t[0]["rank"] if t else None
    return info

async def main():
    c = TelegramClient(StringSession(os.environ["TG_SESSION"]), int(os.environ["TG_API_ID"]), os.environ["TG_API_HASH"])
    await c.connect()
    if not await c.is_user_authorized():
        print("ADM:not_authorized"); return
    if not TARGET:
        print("ADM:no_target"); return
    tu = await c.get_entity(TARGET)
    tuid = tu.id
    me = await c.get_me()
    note(mode=MODE, me_is_target=(me.id == tuid))
    dialogs = []
    async for d in c.iter_dialogs(limit=None):
        if d.is_channel or d.is_group:
            dialogs.append(d)
    before = []
    for d in dialogs:
        try:
            before.append((d, await inspect(c, d, tuid)))
        except Exception as ex:
            before.append((d, {"title": d.name, "related": related(d.name), "error": type(ex).__name__}))
    note(before=[i for _, i in before])
    counts = {"dialogs": len(before), "related": sum(1 for _, i in before if i.get("related")),
              "related_target_admin": sum(1 for _, i in before if i.get("related") and i.get("target_admin"))}
    if MODE == "add":
        actions = []
        rights = ChatAdminRights(**RIGHTS)
        for d, i in before:
            if not i.get("related") or "error" in i or i.get("target_admin"):
                continue
            a = {"title": i["title"]}
            if not i.get("me_add_admins"):
                a["result"] = "skipped_no_add_admin_rights"; actions.append(a); continue
            e = d.entity
            try:
                if isinstance(e, Channel):
                    await call(c, functions.channels.EditAdminRequest(channel=e, user_id=tu, admin_rights=rights, rank="admin2"))
                else:
                    await call(c, functions.messages.EditChatAdminRequest(chat_id=e.id, user_id=tu, is_admin=True))
                a["result"] = "added"
            except Exception as ex:
                a["result"] = "failed"; a["error"] = type(ex).__name__; a["error_msg"] = str(ex)[:160]
                # if not a participant, try the normal invite once, then promote
                if type(ex).__name__ in ("UserNotParticipantError", "ParticipantIdInvalidError") or "PARTICIPANT" in str(ex).upper():
                    try:
                        if isinstance(e, Channel):
                            await call(c, functions.channels.InviteToChannelRequest(channel=e, users=[tu]))
                        else:
                            await call(c, functions.messages.AddChatUserRequest(chat_id=e.id, user_id=tu, fwd_limit=0))
                        a["invited"] = True
                        if isinstance(e, Channel):
                            await call(c, functions.channels.EditAdminRequest(channel=e, user_id=tu, admin_rights=rights, rank="admin2"))
                        else:
                            await call(c, functions.messages.EditChatAdminRequest(chat_id=e.id, user_id=tu, is_admin=True))
                        a["result"] = "invited_and_added"
                    except Exception as ex2:
                        a["result"] = "failed"; a["error2"] = type(ex2).__name__; a["error2_msg"] = str(ex2)[:160]
            actions.append(a)
            await asyncio.sleep(2)
        note(actions=actions)
        counts["added"] = sum(1 for a in actions if a["result"] in ("added", "invited_and_added"))
        counts["failed"] = sum(1 for a in actions if a["result"] not in ("added", "invited_and_added"))
        after = []
        async for d in c.iter_dialogs(limit=None):
            if d.is_channel or d.is_group:
                try:
                    after.append(await inspect(c, d, tuid))
                except Exception as ex:
                    after.append({"title": d.name, "related": related(d.name), "error": type(ex).__name__})
        note(after=after)
        counts["after_related_target_admin"] = sum(1 for i in after if i.get("related") and i.get("target_admin"))
    try:
        fl = await c(functions.messages.GetDialogFiltersRequest())
        note(folders=[{"title": getattr(getattr(f, "title", None), "text", None), "n": len(getattr(f, "include_peers", []) or [])}
                      for f in getattr(fl, "filters", fl)])
    except Exception as ex:
        note(folders_err=type(ex).__name__)
    note(counts=counts)
    print("ADM:" + ":".join(f"{k}={v}" for k, v in counts.items()), flush=True)
    write_report("admin_report.enc")
    await c.disconnect()

asyncio.run(main())
