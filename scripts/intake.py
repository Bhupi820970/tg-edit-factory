"""Pick today's plan: (1) encrypted plan input, (2) newest unprocessed file in Drive 'EditPlans', (3) fallback queue. Writes plan.json (runner only)."""
import os, sys, json, datetime
sys.path.insert(0, os.path.dirname(__file__))
from common import log, note, load_enc, save_enc, dec_bytes, write_report
from plan_tools import extract_json, validate, is_duplicate

def drive_plans(state):
    sa, folder = os.environ.get("GDRIVE_SA_JSON"), os.environ.get("EDITPLANS_FOLDER_ID")
    if not sa or not folder:
        log("I:nosa"); return []
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    creds = service_account.Credentials.from_service_account_info(json.loads(sa), scopes=["https://www.googleapis.com/auth/drive.readonly"])
    d = build("drive", "v3", credentials=creds, cache_discovery=False)
    q = f"'{folder}' in parents and trashed = false"
    files = d.files().list(q=q, orderBy="createdTime desc", pageSize=10, fields="files(id,name,mimeType,createdTime)", supportsAllDrives=True, includeItemsFromAllDrives=True).execute().get("files", [])
    out = []
    for f in files:
        if f["id"] in state.get("processed", []): continue
        if f["mimeType"] == "application/vnd.google-apps.document":
            txt = d.files().export(fileId=f["id"], mimeType="text/plain").execute().decode("utf-8", "ignore")
        else:
            txt = d.files().get_media(fileId=f["id"], supportsAllDrives=True).execute().decode("utf-8", "ignore")
        out.append((f["id"], txt))
    log(f"I:d{len(out)}")
    return out

def main():
    state = load_enc("data/state.enc", {})
    history = load_enc("data/history.enc", {})
    plan = None
    blob = os.environ.get("PLAN_BLOB", "").strip()
    if blob:
        plan = validate(json.loads(dec_bytes(blob.encode())))
        log("I:in")
    else:
        for fid, txt in drive_plans(state):
            state.setdefault("processed", []).append(fid)
            p = extract_json(txt)
            try:
                p = validate(p)
            except Exception as e:
                note(stage="intake", file=fid, invalid=str(e)[:300]); log("I:bad"); continue
            if is_duplicate(p, history):
                note(stage="intake", file=fid, dup=True); log("I:dup"); continue
            plan = p; break
        if plan is None:
            q = load_enc("data/fallback_plans.enc", [])
            while q and plan is None:
                p = q.pop(0)
                try:
                    p = validate(p)
                    if not is_duplicate(p, history): plan = p; log("I:fb")
                except Exception: pass
            save_enc("data/fallback_plans.enc", q) if q is not None else None
    save_enc("data/state.enc", state)
    if plan is None:
        log("I:none")
        open("no_plan", "w").write("1")
        return 0
    plan.setdefault("date", datetime.date.today().isoformat())
    json.dump(plan, open("plan.json", "w"))
    note(stage="intake", title=plan["title"])
    return 0

try:
    rc = main()
except Exception as e:
    note(stage="intake", error=f"{type(e).__name__}: {str(e)[:300]}"); log("E:intake"); rc = 1
write_report("report_intake.enc")
sys.exit(rc)
