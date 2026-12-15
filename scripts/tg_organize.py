import asyncio, os, sys
sys.path.insert(0, os.path.dirname(__file__))
from common import tg_client, log
from telethon.tl.functions.messages import UpdateDialogFilterRequest, GetDialogFiltersRequest
from telethon.tl.functions.channels import EditAdminRequest
from telethon.tl.types import DialogFilter, TextWithEntities, ChatAdminRights, Channel

FOLDERS = [
    ("Skywalker", ["Skywalker_Vault", "Skywalker_Data", "Vault Skywalker"]),
    ("Anime", ["Anime_Vault", "Anime_Data"]),
    ("Love", ["Love_Vault", "Love_Data"]),
    ("Family", ["Family_Vault", "Family_Data"]),
    ("Edit Factory", ["Final_4K_Outputs", "Raw_Media_Vault", "Music_Vault"]),
    ("Backups", ["Vault pro-edit", "Vault riyio", "gta6 backup 2026-12-11"]),
    ("Sources", ["MOVIE SERIES REQUEST GROUP", "Kakashi", "AUTO FILTER BOT", "BotFather"]),
]
SKIP = {"Telegram", "Saved Messages"}

async def main():
    c = await tg_client()
    dialogs = await c.get_dialogs()
    by = {}
    for d in dialogs:
        by.setdefault(d.name, d)
    used = set()
    old = await c(GetDialogFiltersRequest())
    for f in getattr(old, "filters", old):
        if isinstance(f, DialogFilter):
            await c(UpdateDialogFilterRequest(id=f.id))
    fid = 2
    for title, names in FOLDERS:
        peers = []
        for n in names:
            if n in by:
                peers.append(await c.get_input_entity(by[n].entity)); used.add(n)
            else:
                log("FO:miss")
        if not peers:
            continue
        await c(UpdateDialogFilterRequest(id=fid, filter=DialogFilter(
            id=fid, title=TextWithEntities(text=title, entities=[]),
            pinned_peers=[], include_peers=peers, exclude_peers=[])))
        log(f"FO:ok{fid}:{len(peers)}"); fid += 1
    rest = [d for d in dialogs if d.name not in used and d.name not in SKIP and d.id != (await c.get_me()).id]
    if rest:
        peers = [await c.get_input_entity(d.entity) for d in rest[:100]]
        await c(UpdateDialogFilterRequest(id=fid, filter=DialogFilter(
            id=fid, title=TextWithEntities(text="Personal", entities=[]),
            pinned_peers=[], include_peers=peers, exclude_peers=[])))
        log(f"FO:ok{fid}:{len(peers)}")
    adm = os.environ.get("ADMIN_USER", "").strip().lstrip("@")
    if adm:
        try:
            u = await c.get_input_entity(adm)
        except Exception:
            log("AD:nouser"); return
        rights = ChatAdminRights(change_info=True, post_messages=True, edit_messages=True,
            delete_messages=True, ban_users=True, invite_users=True, pin_messages=True,
            add_admins=True, manage_call=True, other=True, manage_topics=True,
            post_stories=True, edit_stories=True, delete_stories=True)
        for d in dialogs:
            e = d.entity
            if isinstance(e, Channel) and e.creator:
                try:
                    await c(EditAdminRequest(channel=e, user_id=u, admin_rights=rights, rank="admin2"))
                    log("AD:ok")
                except Exception as ex:
                    log("AD:x:" + type(ex).__name__)
    await c.disconnect()

asyncio.run(main())
