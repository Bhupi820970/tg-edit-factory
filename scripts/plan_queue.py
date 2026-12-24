"""Plan queue. Public repo: logs are coded only (no titles/ids/names).
  check : cheap, no Telegram. Lists Drive 'EditPlans', decides if a worker run is needed (writes work=0/1 to GITHUB_OUTPUT).
  run   : worker. Processes ALL unprocessed plans one by one, oldest first (fetch -> render inline), marks each done/failed.
Tracking = data/state.enc (encrypted): plans[drive_file_id] = {mt: modifiedTime, status, attempts, reason}.
Plans are data only: parsed + schema-validated, never executed."""
import time
import os, sys, json, time, fnmatch, datetime, subprocess, urllib.request, hashlib, re, io, asyncio
sys.path.insert(0, os.path.dirname(__file__))

MAX_ATTEMPTS = 3
JOB_BUDGET = 240 * 60          # s: stop cleanly after 4 h so large 15-20 file batches hand off safely to next cron
AUTH_BACKOFF = 3600            # s: after a Telegram auth failure cron stops retrying for 1 h (manual run ignores it)
DEFAULT_FLOOR = "2026-12-10T18:30:00Z"
FINAL = ("done", "dup", "invalid", "skipped")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def log(c): print(c, flush=True)

# ---------------- pure logic (unit-testable) ----------------
SKIP_NAMES = ("readme", "catalog", "music", "songs", "example", "template", "prompt", "notes", "instructions")
def wanted(name, mime):
    n = (name or "").strip().lower()
    if not n or n.startswith("."): return False
    if any(n.startswith(x) for x in SKIP_NAMES): return False
    return n.endswith(".json") or mime in ("application/vnd.google-apps.document", "text/plain", "application/json")

def migrate(state, files):
    """First run on the new schema: old 'processed' id list -> done; older leftovers (never picked by the old newest-first
    logic) are baselined as skipped so they are not rendered by surprise."""
    if "plans" in state: return state
    old = set(state.get("processed", []))
    cts = [f["ct"] for f in files if f["id"] in old]
    floor = max(cts) if cts else DEFAULT_FLOOR
    plans = {}
    for f in files:
        if f["id"] in old: plans[f["id"]] = {"mt": f["mt"], "status": "done", "attempts": 1}
        elif f["ct"] <= floor: plans[f["id"]] = {"mt": f["mt"], "status": "skipped", "attempts": 0, "reason": "baseline"}
    state["plans"] = plans
    return state

def unprocessed(state, files, retry_failed=False):
    """Files still to do, oldest first. Same id + same modifiedTime that is final/failed(max attempts) is skipped."""
    plans = state.get("plans", {})
    out = []
    for f in files:
        e = plans.get(f["id"])
        if e is None: out.append(f); continue
        if os.environ.get("ONLY_NAME") and os.environ["ONLY_NAME"].lower() in f.get("name", "").lower():
            out.append(f); continue                          # explicitly named plan -> (re)make it even if done before
        same = e.get("mt") is None or e.get("mt") == f["mt"]
        if not same: out.append(f); continue                 # edited / re-uploaded -> new version
        if retry_failed and e.get("status") == "invalid": out.append(f); continue   # cheap local re-check (was often a network hiccup)
        if e.get("status") in FINAL: continue
        if e.get("status") == "failed":
            if retry_failed and e.get("reason") in ("fetch", "cap", "render"):
                out.append(f)
            continue
        if e.get("attempts", 0) >= MAX_ATTEMPTS: continue    # retry/running but out of attempts
        out.append(f)
    out.sort(key=lambda f: (f["mt"], f["ct"]))
    return out

def attempts_for(state, f, retry_failed=False):
    e = state.get("plans", {}).get(f["id"])
    if e is None or (e.get("mt") not in (None, f["mt"])): return 0
    if retry_failed and (e.get("status") == "invalid" or (e.get("status") == "failed" and e.get("reason") in ("fetch", "cap", "render"))): return 0
    return e.get("attempts", 0)

# ---------------- content fingerprint + failed-plan log ----------------
HASH_STATUSES = ("done", "dup", "failed", "invalid")

def sha_of(raw):
    if raw is None: return None
    b = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
    return hashlib.sha256(b).hexdigest()

def content_dup(state, f, sha):
    """Another Drive id with the same file name AND the same bytes that already ended as done/dup/failed/invalid."""
    if not sha: return False
    for oid, e in state.get("plans", {}).items():
        if oid == f["id"]: continue
        if e.get("sha256") == sha and e.get("name") == f.get("name") and e.get("status") in HASH_STATUSES:
            return True
    return False

FP_ENV = ("FAILED_PLANS_CHAT_ID", "TG_SESSION", "TG_API_ID", "TG_API_HASH")
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))

def fp_configured():
    return all(os.environ.get(k, "").strip() for k in FP_ENV)

def _safe_name(name):
    n = re.sub(r'[\\/\r\n"]+', "_", str(name or "plan")).strip() or "plan"
    return n[:150]

def failed_caption(name, status, reason, attempts):
    why = WHY_MSG.get(reason or "", "")
    r = f"{reason} ({why})" if (reason and why) else (reason or why or "-")
    ts = datetime.datetime.now(IST).strftime("%Y-%m-%d %H:%M IST")
    return f"Failed plan: {name}\nstatus: {status}\nreason: {r}\nattempts: {attempts}\ntime: {ts}"[:1024]

def fp_topic_id():
    try:
        t = int(os.environ.get("FAILED_PLANS_TOPIC_TGEF", "").strip() or 0)
    except ValueError:
        return None
    return t if t > 0 else None

async def _fp_entity(c, chat_id):
    """Resolve the target chat; a fresh session may not know a private supergroup until dialogs are loaded."""
    try:
        return await c.get_entity(chat_id)
    except Exception:
        pass
    dialogs = await c.get_dialogs()
    try:
        return await c.get_entity(chat_id)
    except Exception:
        pass
    from telethon import utils
    for d in dialogs or []:
        ent = getattr(d, "entity", d)
        try:
            if utils.get_peer_id(ent) == chat_id: return ent
        except Exception:
            continue
    raise ValueError("failed-plans chat not found")

async def _fp_send(chat_id, topic_id, fname, data, caption):
    from common import tg_client                       # same Telethon session setup as the rest of this repo
    c = None
    try:
        c = await tg_client()
        ent = await _fp_entity(c, chat_id)
        bio = io.BytesIO(data); bio.name = fname
        await c.send_file(ent, bio, caption=caption, reply_to=topic_id, force_document=True)
        return True
    finally:
        if c is not None:
            try: await c.disconnect()
            except Exception: pass

def upload_failed_plan(name, raw_bytes, status, reason, attempts):
    """Post the failed plan file to the failed-plans forum topic with this repo's own Telegram session.
    Missing config -> False (nothing sent, no crash). Logs coded tags only."""
    if not fp_configured():
        log("FP:off"); return False
    try:
        chat_id = int(os.environ["FAILED_PLANS_CHAT_ID"].strip())
        topic_id = fp_topic_id()
        data = raw_bytes.encode("utf-8") if isinstance(raw_bytes, str) else (bytes(raw_bytes) if raw_bytes else b"")
        fname = _safe_name(name or "plan.json")
        if not data:
            base = fname.rsplit(".", 1)[0] if "." in fname else fname
            fname = base + "_failed.txt"
            data = failed_caption(name, status, reason, attempts).encode("utf-8")
        ok = bool(asyncio.run(asyncio.wait_for(
            _fp_send(chat_id, topic_id, fname, data, failed_caption(name, status, reason, attempts)), 180)))
        log("FP:ok" if ok else "FP:x"); return ok
    except Exception:
        log("FP:x"); return False

def mark_final_failure(fid, name, raw, status, reason, attempts=None):
    """Record a final failure (+fingerprint) and try the one-time upload; fp_sent only when Telegram accepted it."""
    kw = {"status": status, "reason": reason, "name": name}
    sha = sha_of(raw)
    if sha: kw["sha256"] = sha
    if attempts is not None: kw["attempts"] = attempts
    prev = failed_entry(fid)
    if prev.get("fp_sent"):
        kw.update(fp_pending=False)                  # already posted once (manual retry failed again) -> never post twice
    else:
        kw.update(fp_pending=True, fp_v=int(prev.get("fp_v", 0)) + 1)
    mark(fid, **kw)
    try_failed_upload(fid, raw)

def failed_entry(fid):
    from common import load_enc
    return dict(load_enc("data/state.enc", {}).get("plans", {}).get(fid, {}))

def try_failed_upload(fid, raw=None, d=None, f=None):
    from common import load_enc
    e = load_enc("data/state.enc", {}).get("plans", {}).get(fid, {})
    if e.get("fp_sent") or not e.get("fp_pending"): return
    if not fp_configured(): log("FP:off"); return
    if raw is None and d is not None and f is not None:
        try: raw = read_text(d, f)
        except Exception: raw = None
    if upload_failed_plan(e.get("name") or (f or {}).get("name") or "plan.json", raw,
                          e.get("status"), e.get("reason"), e.get("attempts", 0)):
        cur = failed_entry(fid)
        if cur.get("fp_v") == e.get("fp_v"):
            mark(fid, fp_sent=True, fp_pending=False)
        else:
            log("FP:stale")                          # a newer failure was recorded meanwhile -> post that one next run

def sweep_failed_uploads(d, files):
    """Flip 'running' entries that used all attempts to failed; retry ONLY the upload for final failures not yet posted."""
    from common import load_enc
    plans = load_enc("data/state.enc", {}).get("plans", {})
    byid = {f["id"]: f for f in (files or [])}
    for fid, e in list(plans.items()):
        if e.get("status") == "running" and e.get("attempts", 0) >= MAX_ATTEMPTS:
            kw = {"status": "failed", "reason": e.get("reason") or "interrupted"}
            if fid in byid: kw.setdefault("name", byid[fid]["name"])
            if not e.get("fp_sent"): kw["fp_pending"] = True
            mark(fid, **kw); log("Q:stuck->failed")
    plans = load_enc("data/state.enc", {}).get("plans", {})
    todo = [fid for fid, e in plans.items() if e.get("fp_pending") and not e.get("fp_sent")]
    if not todo: return
    if not fp_configured(): log("FP:off"); return
    for fid in todo:
        try_failed_upload(fid, None, d, byid.get(fid))
    push_state()

def pending_failed_uploads(state):
    plans = state.get("plans", {})
    if any(e.get("fp_pending") and not e.get("fp_sent") for e in plans.values()): return True
    return any(e.get("status") == "running" and e.get("attempts", 0) >= MAX_ATTEMPTS for e in plans.values())

# ---------------- Drive ----------------
def drive_service():
    """A fresh Drive client (new HTTPS connection)."""
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    creds = service_account.Credentials.from_service_account_info(json.loads(os.environ["GDRIVE_SA_JSON"]), scopes=["https://www.googleapis.com/auth/drive.readonly"])
    return build("drive", "v3", credentials=creds, cache_discovery=False)

def read_plan_text(d, f, tries=4, sleep=time.sleep, new_service=None):
    """Read one plan file. BiBi Dec 21 (Drive read fails): the Drive client opened at the start of the batch sat idle
    through a 30-60 min render, the server closed its connection, and all 4 retries reused that dead connection
    (SSL UNEXPECTED_EOF every time). Each retry now opens a fresh client. -> (text, client, error)"""
    new_service = new_service or drive_service
    err = None
    for i in range(tries):
        try:
            return read_text(d, f), d, None
        except Exception as e:
            err = e; log(f"Q:readretry:{i + 1}")
            sleep(3 * (i + 1))
            try: d = new_service()
            except Exception as e2: err = e2
    return None, d, err

def list_drive():
    sa, folder = os.environ.get("GDRIVE_SA_JSON"), os.environ.get("EDITPLANS_FOLDER_ID")
    if not sa or not folder:
        log("Q:nosa"); return None, None
    d = drive_service()
    files, tok = [], None
    while True:
        r = d.files().list(q=f"'{folder}' in parents and trashed = false", pageSize=100, pageToken=tok,
                           fields="nextPageToken,files(id,name,mimeType,createdTime,modifiedTime)",
                           supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
        for f in r.get("files", []):
            if wanted(f["name"], f["mimeType"]):
                files.append({"id": f["id"], "name": f["name"], "mime": f["mimeType"], "mt": f["modifiedTime"], "ct": f["createdTime"]})
        tok = r.get("nextPageToken")
        if not tok: break
    return d, files

def read_text(d, f):
    if f["mime"] == "application/vnd.google-apps.document":
        return d.files().export(fileId=f["id"], mimeType="text/plain").execute().decode("utf-8", "ignore")
    return d.files().get_media(fileId=f["id"], supportsAllDrives=True).execute().decode("utf-8", "ignore")

# ---------------- check ----------------
QUEUED_STALE_SEC = 2 * 3600    # a run still 'queued' after 2 h never got a runner (zombie) -> does not count as busy

def _run_age_sec(x, now=None):
    try:
        t = datetime.datetime.fromisoformat(str(x.get("created_at", "")).replace("Z", "+00:00"))
        return (now if now is not None else time.time()) - t.timestamp()
    except Exception:
        return 0.0                                     # unknown age -> treat as recent (busy)

QUEUED_NOJOBS_SEC = 15 * 60     # a queued run that still has 0 jobs after 15 min never started on GitHub's side

def _queued_without_jobs(x):
    """True if GitHub reports no jobs at all for this run (stuck before queueing; cannot be cancelled)."""
    try:
        repo, tok = os.environ["GITHUB_REPOSITORY"], os.environ.get("GH_TOKEN", "")
        req = urllib.request.Request(f"https://api.github.com/repos/{repo}/actions/runs/{x.get('id')}/jobs?per_page=1",
                                     headers={"Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json", "User-Agent": "tgef"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return int(json.load(r).get("total_count", 1)) == 0
    except Exception:
        return False                                   # can't tell -> keep the age rule only

def run_counts_busy(x, me, status, now=None):
    if str(x.get("id")) == str(me): return False
    if status == "queued":
        age = _run_age_sec(x, now)
        if age > QUEUED_STALE_SEC: return False
        if age > QUEUED_NOJOBS_SEC and _queued_without_jobs(x): return False
    return True

WATCH_WORKFLOW = "drive-watch.yml"      # the Drive watcher never touches Telegram -> never counts as busy

def is_worker_run(x):
    """Only runs that can use the shared Telegram session count as busy (not the Drive watcher itself)."""
    return not str(x.get("path", "")).endswith("/" + WATCH_WORKFLOW)

def other_active_runs():
    repo, tok, me = os.environ["GITHUB_REPOSITORY"], os.environ.get("GH_TOKEN", ""), str(os.environ.get("GITHUB_RUN_ID", ""))
    n = 0
    for st in ("in_progress", "queued", "waiting"):
        req = urllib.request.Request(f"https://api.github.com/repos/{repo}/actions/runs?status={st}&per_page=50",
                                     headers={"Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json", "User-Agent": "tgef"})
        with urllib.request.urlopen(req, timeout=20) as r:
            n += sum(1 for x in json.load(r).get("workflow_runs", []) if is_worker_run(x) and run_counts_busy(x, me, st))
    return n

def set_output(v):
    p = os.environ.get("GITHUB_OUTPUT")
    if p: open(p, "a").write(f"work={v}\n")
    log(f"Q:work={v}")

def check():
    from common import load_enc
    manual = os.environ.get("EVENT_NAME") == "workflow_dispatch"
    if os.environ.get("PLAN_BLOB", "").strip(): return set_output(1)
    state = load_enc("data/state.enc", {})
    retry_failed = os.environ.get("RETRY_FAILED") == "1"
    today = datetime.date.today().isoformat()
    if not manual:
        if time.time() - state.get("auth_fail", 0) < AUTH_BACKOFF: log("Q:halt"); return set_output(0)
        used_today = int(state.get("dms") or 0) if state.get("day") == today else 0
        if state.get("cap_day") == today and used_today >= 200: log("Q:capday"); return set_output(0)
        try:
            if other_active_runs(): log("Q:busy"); return set_output(0)
        except Exception: log("Q:busy?")        # can't tell -> the shared concurrency group still keeps it serial
    d, files = list_drive()
    if files is None: return set_output(0)
    state = migrate(state, files)
    todo = unprocessed(state, files, retry_failed=retry_failed)
    pend = pending_failed_uploads(state)
    if pend: log("Q:fp_pending")
    log(f"Q:todo={len(todo)}")
    set_output(1 if (todo or pend) else 0)

# ---------------- Drive watcher (backup for late/dropped GitHub schedules) ----------------
WATCH_TOTAL_SEC = 345 * 60     # one watcher run keeps checking for ~5.75 h
WATCH_TICK_SEC = 10 * 60       # ...every 10 min
INTAKE_WORKFLOW = "intake.yml"

def intake_runs_active():
    """Intake runs that are running or freshly queued (stale queued zombies ignored, same rule as the busy check)."""
    repo, tok = os.environ["GITHUB_REPOSITORY"], os.environ.get("GH_TOKEN", "")
    n = 0
    for st in ("in_progress", "queued", "waiting", "pending", "requested"):
        q = "queued" if st in ("pending", "requested") else st
        req = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/actions/workflows/{INTAKE_WORKFLOW}/runs?status={st}&per_page=50",
            headers={"Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json", "User-Agent": "tgef"})
        with urllib.request.urlopen(req, timeout=20) as r:
            n += sum(1 for x in json.load(r).get("workflow_runs", []) if run_counts_busy(x, "", q))
    return n

def dispatch_intake():
    return dispatch_workflow(INTAKE_WORKFLOW)

def watch_tick():
    """One check: if Drive has unprocessed plans and no intake run is active, start one intake run."""
    from common import load_enc
    state = load_enc("data/state.enc", {})
    today = datetime.date.today().isoformat()
    if time.time() - state.get("auth_fail", 0) < AUTH_BACKOFF: log("W:halt"); return "halt"
    used_today = int(state.get("dms") or 0) if state.get("day") == today else 0
    if state.get("cap_day") == today and used_today >= 200: log("W:capday"); return "capday"
    d, files = list_drive()
    if files is None: return "nodrive"
    state = migrate(state, files)
    todo = unprocessed(state, files)
    pend = pending_failed_uploads(state)
    log(f"W:todo={len(todo)}")
    if not (todo or pend): return "idle"
    if intake_runs_active(): log("W:active"); return "active"
    code = dispatch_intake()
    log(f"W:dispatch:{code}")
    return "dispatch"

def watch():
    t_end = time.time() + WATCH_TOTAL_SEC
    while True:
        try:
            res = watch_tick()
        except Exception as e:
            res = "err"; log(f"W:err:{type(e).__name__}")
        if res == "dispatch":
            time.sleep(120)                  # let the new intake run register before the next tick
        if time.time() + WATCH_TICK_SEC > t_end: break
        time.sleep(WATCH_TICK_SEC)
    if os.environ.get("WATCH_CHAIN", "1") == "1":
        try:
            log(f"W:chain:{dispatch_workflow(WATCH_WORKFLOW)}")   # keep watching without waiting for a GitHub schedule
        except Exception as e:
            log(f"W:chainerr:{type(e).__name__}")

def dispatch_workflow(wf):
    repo, tok = os.environ["GITHUB_REPOSITORY"], os.environ.get("GH_TOKEN", "")
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/actions/workflows/{wf}/dispatches",
                                 data=json.dumps({"ref": "main"}).encode(), method="POST",
                                 headers={"Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json",
                                          "User-Agent": "tgef", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.status

# ---------------- run ----------------
def git(*a):
    return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True)

def push_state():
    git("config", "user.name", "tgef-bot"); git("config", "user.email", "tgef-bot@users.noreply.github.com")
    git("add", "data/state.enc", "data/history.enc", "data/songs_catalog.enc")
    if git("diff", "--cached", "--quiet").returncode != 0:
        git("commit", "-qm", "state")
        for _ in range(3):
            if git("pull", "-q", "--rebase", "origin", "main").returncode != 0:
                git("rebase", "--abort")
                git("fetch", "-q", "origin", "main")
                git("reset", "--soft", "origin/main")
                git("commit", "-qm", "state")
            if git("push", "-q", "origin", "HEAD:main").returncode == 0: return
        log("Q:pushfail")

def mark(fid, **kw):
    if not fid: return
    from common import load_enc, save_enc
    st = load_enc("data/state.enc", {})
    st.setdefault("plans", {}).setdefault(fid, {}).update(kw)
    save_enc("data/state.enc", st)

def step(script, extra_env, n):
    """Run a repo script as a child process (fixed path, no shell); echo its coded output; report whether auth failed."""
    env = {**os.environ, **extra_env}
    p = subprocess.Popen([sys.executable, "-u", os.path.join(ROOT, script)], cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    auth = False; cap = False; global LAST_E
    for line in p.stdout:
        print(line, end="", flush=True)
        ls = line.strip()
        if ls == "E:auth": auth = True
        elif ls == "E:cap": cap = True
        if ls.startswith("E:"): LAST_E = ls[2:]
    rc = p.wait()
    for src in ("report_fetch.enc", "report_render.enc", "final.enc", "contact.enc"):
        if os.path.exists(os.path.join(ROOT, src)):
            os.replace(os.path.join(ROOT, src), os.path.join(ROOT, src.replace(".enc", f"_{n}.enc")))
    return rc, auth, cap

LAST_E = ""
# BiBi Dec 18: a failed job is skipped, he gets a short Hinglish note in Saved Messages, and the batch goes on.
WHY_MSG = {"nomedia": "teeno bots pe file nahi mili (ya English audio wali file nahi mili)",
           "nomedia_any": "teeno bots pe file nahi mili",
           "noeng": "file mein asli English audio nahi mila (sirf Hindi/Japanese tha; anime ke liye Japanese audio + English subtitles bhi file ke andar nahi the)",
           "noengsrc": "bot ne file di, lekin har file mein sirf Japanese/Hindi audio tha (English audio wali file kisi bot pe nahi mili)",
           "dlgplan": "plan file ki dialogue line is movie/episode ke subtitles mein hai hi nahi (plan ki line galat hai), isliye edit nahi bana",
           "short": "plan ka scene + montage 25 second se chhota ban raha tha aur usi scene ka aage/peeche ka hissa bhi nahi mila",
           "qa": "final video auto-check pass nahi kar paya, isliye galat video upload nahi kiya",
           "fetch": "file laate waqt error aaya", "dlg": "dialogue match nahi hua, isliye galat scene upload nahi kiya",
           "lowres": "file ki quality kam thi", "song": "song Music_Vault mein nahi mila",
           "render": "edit banate waqt error aaya", "auth": "Telegram login issue", "cap": "aaj ki bot search limit khatam"}

MAX_FILE_RETRIES = 2   # on noeng/dlg/lowres/hsub, skip the bad file and try up to 2 alternate files/bots

def _lang_free(plan):
    try:
        from common import is_language_free
        return is_language_free(plan)
    except Exception:
        return (plan or {}).get("mode") == "music_only"

def tell_fail(plan, why):
    """Private note to the owner's own Saved Messages (never in public logs)."""
    if why == "nomedia" and _lang_free(plan): why = "nomedia_any"
    t = plan.get("title") or "Edit"
    eps = plan.get("episodes") or []
    if eps: t += f" S{int(plan.get('season') or 1):02d}E{int(eps[0]):02d}"
    msg = f"❌ Skip: {t} — {WHY_MSG.get(why, WHY_MSG['render'])}. Agla edit chal raha hai."
    subprocess.run([sys.executable, os.path.join(ROOT, "scripts/notify.py"), msg], cwd=ROOT)

def cleanup():
    subprocess.run(["rm", "-rf", "work", "final.mp4", "plan.json", "render_blob.txt", "dl_tmp.bin", "contact.png", "fail_code.txt", "fail_src_ids.json", "last_pick.json"], cwd=ROOT)

def _blacklist_vault_ids(key, bad_ids):
    if not bad_ids: return
    try:
        from common import load_enc, save_enc
        st = load_enc("data/state.enc", {})
        cur = set(st.get(key) or [])
        cur.update(int(x) for x in bad_ids)
        st[key] = sorted(cur)[-500:]
        save_enc("data/state.enc", st)
    except Exception:
        pass

def process(plan, fid, n, state_marks=True):
    """fetch -> render for one validated plan, with automatic alternate-file retry on noeng/dlg/lowres.
    returns (ok, reason, auth_failed, cap_hit)."""
    global LAST_E
    skip_vault_ids = set()
    skip_pick_hashes = set()
    last_code = "render"
    for try_idx in range(MAX_FILE_RETRIES + 1):
        cleanup()
        try:
            from common import is_anime
            if is_anime(plan): plan["allow_jpn_esub"] = True    # BiBi Dec 21: anime -> Japanese audio + ESUB allowed
        except Exception:
            pass
        json.dump(plan, open(os.path.join(ROOT, "plan.json"), "w"))
        LAST_E = ""
        fetch_env = {"INLINE_RENDER": "1"}
        if skip_vault_ids:
            fetch_env["SKIP_VAULT_IDS"] = ",".join(str(x) for x in sorted(skip_vault_ids))
        if skip_pick_hashes:
            fetch_env["SKIP_PICK_HASHES"] = ",".join(sorted(skip_pick_hashes))
        rc, auth, cap = step("userbot/fetch.py", fetch_env, n)
        if rc != 0 or not os.path.exists(os.path.join(ROOT, "render_blob.txt")):
            cleanup()
            if try_idx > 0 and LAST_E in ("nomedia", "noengsrc") and last_code in WHY_MSG:
                return False, last_code, auth, cap
            return False, ("auth" if auth else "cap" if cap else LAST_E if LAST_E in ("nomedia", "noengsrc") else "fetch"), auth, cap
        blob = open(os.path.join(ROOT, "render_blob.txt")).read(); os.remove(os.path.join(ROOT, "render_blob.txt"))
        rc, auth, cap = step("scripts/render.py", {"RENDER_BLOB": blob}, n)
        if rc == 0:
            cleanup()
            return True, "", auth, False
        fc = os.path.join(ROOT, "fail_code.txt")
        code = open(fc).read().strip() if os.path.exists(fc) else ""
        last_code = code if code in WHY_MSG else "render"
        bad_ids = []
        try:
            fids_p = os.path.join(ROOT, "fail_src_ids.json")
            if os.path.exists(fids_p):
                bad_ids = [int(x) for x in json.load(open(fids_p))]
        except Exception:
            bad_ids = []
        if code == "lowres":
            _blacklist_vault_ids("vault_lowres", bad_ids)
        elif code == "noeng":
            _blacklist_vault_ids("vault_noeng", bad_ids)
            if plan.get("allow_jpn_esub"):   # anime: the render found no Japanese audio + English soft subtitles either
                _blacklist_vault_ids("vault_noesub", bad_ids)
        elif code == "hsub":
            _blacklist_vault_ids("vault_hsub", bad_ids)   # burned-in subtitles: never picked again
        # On file-specific failure (noeng/dlg/lowres), skip this file and retry with the next candidate/bot
        if not auth and code in ("noeng", "dlg", "lowres", "hsub") and try_idx < MAX_FILE_RETRIES:
            skip_vault_ids.update(bad_ids)
            try:
                lp = os.path.join(ROOT, "last_pick.json")
                if os.path.exists(lp):
                    ph = json.load(open(lp)).get("pick_hash")
                    if ph: skip_pick_hashes.add(str(ph))
            except Exception:
                pass
            log(f"Q:retry:{code}:{try_idx + 1}")
            continue
        cleanup()
        return False, ("auth" if auth else last_code), auth, False
    cleanup()
    return False, last_code, False, False

def run():
    from common import load_enc, save_enc, note, write_report, dec_bytes
    from plan_tools import extract_json, validate, is_duplicate
    summary = {"done": 0, "failed": 0, "dup": 0, "invalid": 0}
    n = 0; halted = False; fail_notes = []   # blob batches never filled this -> UnboundLocalError turned the run red
    blob = os.environ.get("PLAN_BLOB", "").strip()
    if blob:                                           # manual: one encrypted plan, no Drive
        data = json.loads(dec_bytes(blob.encode()))
        batch = data if isinstance(data, list) else [data]       # several plans in one blob -> strictly one after another
        for pl in batch[:8]:
            n += 1
            try: plan = validate(pl)
            except Exception as e:
                note(stage="queue", invalid=str(e)[:300]); summary["invalid"] += 1; log(f"Q:{n}:invalid"); continue
            ok, why, auth, cap = process(plan, None, n)
            log(f"Q:{n}:{'done' if ok else 'fail:' + why}"); summary["done" if ok else "failed"] += 1
            if not ok: tell_fail(plan, why)
            if auth or cap: halted = True; break
    else:
        retry_failed = os.environ.get("RETRY_FAILED") == "1"
        d, files = list_drive()
        if files is None: return 0
        st = load_enc("data/state.enc", {}); st = migrate(st, files); save_enc("data/state.enc", st)
        tried = set(); t_start = time.time(); fail_notes = []
        sweep_failed_uploads(d, files)
        while not halted:
            if n and int(os.environ.get("MAX_ITEMS") or 0) and n >= int(os.environ.get("MAX_ITEMS")):
                log("Q:max"); break
            if n and (time.time() - t_start) > JOB_BUDGET:
                log("Q:budget"); break
            st = load_enc("data/state.enc", {})
            todo = [f for f in unprocessed(st, files, retry_failed=retry_failed) if (f["id"], f["mt"]) not in tried
                    and (not os.environ.get("ONLY_NAME") or os.environ["ONLY_NAME"].lower() in f["name"].lower())]
            if not todo:                               # plans dropped while we were busy -> pick them up too
                d, files = list_drive()
                todo = [f for f in unprocessed(st, files, retry_failed=retry_failed) if (f["id"], f["mt"]) not in tried
                    and (not os.environ.get("ONLY_NAME") or os.environ["ONLY_NAME"].lower() in f["name"].lower())]
                if not todo: break
            f = todo[0]; tried.add((f["id"], f["mt"])); n += 1
            att = attempts_for(st, f, retry_failed=retry_failed) + 1
            mark(f["id"], mt=f["mt"], status="running", attempts=att, name=f["name"]); push_state()
            log(f"Q:{n}:start a{att}")
            raw, d, rerr = read_plan_text(d, f)        # network hiccup (broken pipe / SSL EOF) is not a bad plan
            if raw is None:
                mark_final_failure(f["id"], f["name"], None, "failed", "fetch"); note(stage="queue", file=f["name"], read_error=str(rerr)[:300])
                summary["failed"] += 1; fail_notes.append(f"{f['name']} (Drive read)"); log(f"Q:{n}:readfail"); push_state(); continue
            try:
                plan = extract_json(raw)
                plan = validate(plan)
            except Exception as e:
                mark_final_failure(f["id"], f["name"], raw, "invalid", "schema"); note(stage="queue", file=f["name"], invalid=str(e)[:300])
                summary["invalid"] += 1; fail_notes.append(f"{f['name']} (bad JSON)"); log(f"Q:{n}:invalid"); push_state(); continue
            sha = sha_of(raw)
            mark(f["id"], sha256=sha, name=f["name"])
            if not os.environ.get("ONLY_NAME") and content_dup(load_enc("data/state.enc", {}), f, sha):
                mark(f["id"], status="dup", reason="same_content"); summary["dup"] += 1; log(f"Q:{n}:dup:content"); push_state(); continue
            if not os.environ.get("ONLY_NAME") and is_duplicate(plan, load_enc("data/history.enc", {})):
                mark(f["id"], status="dup", reason="history"); summary["dup"] += 1; log(f"Q:{n}:dup"); push_state(); continue
            plan.setdefault("date", datetime.date.today().isoformat())
            note(stage="queue", n=n, title=plan["title"])
            ok, why, auth, cap = process(plan, f["id"], n)
            if ok:
                mark(f["id"], status="done", reason="", sha256=sha, name=f["name"], fp_pending=False); summary["done"] += 1; log(f"Q:{n}:done")
            elif auth:                                 # not the plan's fault: don't burn an attempt, stop, back off
                mark(f["id"], status="retry", attempts=att - 1, reason="auth")
                st = load_enc("data/state.enc", {}); st["auth_fail"] = int(time.time()); save_enc("data/state.enc", st)
                log(f"Q:{n}:auth"); halted = True
            elif cap:                                  # daily DM cap hit: don't burn attempt, wait for next UTC day
                mark(f["id"], status="retry", attempts=att - 1, reason="cap")
                st = load_enc("data/state.enc", {}); st["cap_day"] = datetime.date.today().isoformat(); save_enc("data/state.enc", st)
                log(f"Q:{n}:cap"); halted = True
            else:
                final = att >= MAX_ATTEMPTS
                if final: mark_final_failure(f["id"], f["name"], raw, "failed", why)
                else: mark(f["id"], status="retry", reason=why)
                summary["failed"] += final; log(f"Q:{n}:fail:{why}:a{att}")
                tell_fail(plan, why)
                if final: fail_notes.append(f"{f['name']} ({why})")
            push_state()
    if not halted and (summary["failed"] or summary["dup"] or summary["invalid"]):
        extra = (" | " + ", ".join(fail_notes[:4])) if fail_notes else ""
        step_msg = f"EditFactory: done {summary['done']}, failed {summary['failed']}, dup {summary['dup']}, bad {summary['invalid']}{extra}"
        subprocess.run([sys.executable, os.path.join(ROOT, "scripts/notify.py"), step_msg], cwd=ROOT)
    log("Q:end " + json.dumps(summary))
    write_report("report_intake.enc")
    return 1 if halted else 0

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    try:
        if mode == "check":
            check(); sys.exit(0)
        if mode == "watch":
            watch(); sys.exit(0)
        sys.exit(run())
    except SystemExit: raise
    except Exception as e:
        log(f"E:queue:{type(e).__name__}")
        if mode == "check": set_output(0); sys.exit(0)   # transient Drive/API hiccup: skip this tick, no red run
        sys.exit(1)
