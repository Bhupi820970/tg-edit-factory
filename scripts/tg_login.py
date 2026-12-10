import os, re, sys, time, json, base64, asyncio, urllib.request, urllib.error
from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.errors import SessionPasswordNeededError
from nacl import public, encoding

API_ID = int(os.environ["TG_API_ID"]); API_HASH = os.environ["TG_API_HASH"]
PHONE = os.environ["TG_PHONE"]; PAT = os.environ["GH_PAT"]; REPO = os.environ["REPO"]
API = "https://api.github.com"

def gh(method, path, body=None):
    req = urllib.request.Request(API + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Bearer " + PAT, "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "tg-login"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, {}

def read_code():
    st, d = gh("GET", f"/repos/{REPO}/actions/variables/TG_CODE")
    if st == 200:
        v = str(d.get("value", "")).strip()
        if re.fullmatch(r"\d{5,6}", v):
            return v
    return None

def save_secret(name, value):
    st, k = gh("GET", f"/repos/{REPO}/actions/secrets/public-key")
    assert st == 200, "public key fetch failed"
    pk = public.PublicKey(k["key"].encode(), encoding.Base64Encoder())
    enc = base64.b64encode(public.SealedBox(pk).encrypt(value.encode())).decode()
    st, _ = gh("PUT", f"/repos/{REPO}/actions/secrets/{name}", {"encrypted_value": enc, "key_id": k["key_id"]})
    assert st in (201, 204), f"secret save failed {st}"

async def main():
    c = TelegramClient(StringSession(), API_ID, API_HASH)
    await c.connect()
    sent = await c.send_code_request(PHONE)
    print("CODE_SENT", flush=True)
    code = None
    for _ in range(144):  # 12 min
        code = read_code()
        if code:
            break
        await asyncio.sleep(5)
    if not code:
        print("TIMEOUT_NO_CODE"); sys.exit(1)
    print("::add-mask::" + code)
    try:
        me = await c.sign_in(PHONE, code, phone_code_hash=sent.phone_code_hash)
    except SessionPasswordNeededError:
        print("NEED_2FA"); gh("DELETE", f"/repos/{REPO}/actions/variables/TG_CODE"); sys.exit(1)
    s = c.session.save()
    print("::add-mask::" + s)
    save_secret("TG_SESSION", s)
    gh("DELETE", f"/repos/{REPO}/actions/variables/TG_CODE")
    print("LOGGED_IN", me.first_name or "")
    await c.disconnect()

asyncio.run(main())
