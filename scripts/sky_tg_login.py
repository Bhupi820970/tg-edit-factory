"""One-off: create a SEPARATE Telegram session for Skywalker and store it (plus API id/hash/bot names)
as encrypted secrets in Bhupi820970/skywalker-shorts. Does not touch this repo's own TG_SESSION."""
import os, re, sys, json, base64, asyncio, urllib.request, urllib.error
from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.errors import SessionPasswordNeededError, PhoneCodeInvalidError
from nacl import public, encoding

API_ID = int(os.environ["TG_API_ID"]); API_HASH = os.environ["TG_API_HASH"]
PHONE = os.environ["TG_PHONE"]; PAT = os.environ["GH_PAT"]; REPO = os.environ["REPO"]
TARGETS = [t.strip() for t in os.environ.get("TARGETS", "Bhupi820970/skywalker-shorts").split(",") if t.strip()]
DEVICE = os.environ.get("DEVICE") or "Skywalker"
SECRET_NAME = os.environ.get("SECRET_NAME") or "TG_SESSION"
API = "https://api.github.com"

def gh(method, path, body=None):
    req = urllib.request.Request(API + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": "Bearer " + PAT, "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "sky-tg-login"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read(); return r.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as e:
        return e.code, {}

def read_code():
    st, d = gh("GET", f"/repos/{REPO}/actions/variables/SKY_TG_CODE")
    if st == 200:
        v = str(d.get("value", "")).strip()
        if re.fullmatch(r"\d{5,6}", v): return v
    return None

def save_secret(name, value):
    for t in TARGETS: save_one(t, name, value)

def save_one(TARGET, name, value):
    st, k = gh("GET", f"/repos/{TARGET}/actions/secrets/public-key")
    assert st == 200, f"public key fetch failed {st}"
    pk = public.PublicKey(k["key"].encode(), encoding.Base64Encoder())
    enc = base64.b64encode(public.SealedBox(pk).encrypt(value.encode())).decode()
    st, _ = gh("PUT", f"/repos/{TARGET}/actions/secrets/{name}", {"encrypted_value": enc, "key_id": k["key_id"]})
    assert st in (201, 204), f"secret save failed {st}"
    print("SAVED", name, TARGET.split("/")[-1], flush=True)

async def main():
    for t in TARGETS:
        st, _ = gh("GET", f"/repos/{t}/actions/secrets/public-key")
        if st != 200: print("NO_TARGET_ACCESS", t, st); sys.exit(1)
    for n in ("TG_API_ID", "TG_API_HASH", "PRIMARY_FILTER_BOT", "FILTER_BOT"):
        if os.environ.get(n): save_secret(n, os.environ[n])
    c = TelegramClient(StringSession(), API_ID, API_HASH, device_model=DEVICE, app_version="1.0")
    await c.connect()
    sent = await c.send_code_request(PHONE)
    print("CODE_SENT", flush=True)
    done = False
    for attempt in range(3):
        code = None
        for _ in range(168):
            code = read_code()
            if code: break
            await asyncio.sleep(5)
        if not code: print("TIMEOUT_NO_CODE"); sys.exit(1)
        print("::add-mask::" + code)
        gh("DELETE", f"/repos/{REPO}/actions/variables/SKY_TG_CODE")
        try:
            await c.sign_in(PHONE, code, phone_code_hash=sent.phone_code_hash); done = True; break
        except PhoneCodeInvalidError:
            print("CODE_INVALID_RETRY", attempt, flush=True)
        except SessionPasswordNeededError:
            print("NEED_2FA"); sys.exit(1)
    if not done: print("CODE_FAILED"); sys.exit(1)
    s = c.session.save(); print("::add-mask::" + s)
    save_secret(SECRET_NAME, s)
    gh("DELETE", f"/repos/{REPO}/actions/variables/SKY_TG_CODE")
    print("LOGGED_IN"); await c.disconnect()

asyncio.run(main())
