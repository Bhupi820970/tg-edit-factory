"""Systematic Telegram backup for all Bhupi820970 GitHub repos.
- Creates one private Telegram Forum Supergroup per repo (reuses if already exists).
- Skywalker has 2 separate channels:
    1) Backup - skywalker-shorts (Gemini API Auto)  [commit 9a68d03, before plan-file/template mode]
    2) Backup - skywalker-shorts (New File Mode)    [latest main]
- Inside each channel, creates 5 uniform Topics (folders by type):
    01 Full Backup & Restore  (git .bundle, full .tar.gz, README_RESTORE.md, secret NAMES only)
    02 Workflows & CI         (.github/workflows/* individual + zip)
    03 Scripts & Code         (folder-by-folder zips of scripts/code)
    04 Config, Plans & Templates (config/templates/plans/srt/root configs)
    05 Docs, Assets & State   (docs, README, state/data, misc)
- Strips/skips any secret files (.env, *.key, *.pem, *.session, credentials).
- Adds all backup channels to the Telegram 'Backups' chat folder without removing existing items.
"""
import asyncio
import datetime
import json
import os
import random
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path

from telethon import TelegramClient, functions
from telethon.errors import FloodWaitError
from telethon.sessions import StringSession
from telethon.tl.types import DialogFilter, TextWithEntities

OWNER = os.environ.get("GH_OWNER", "Bhupi820970")
ONLY = {x.strip().lower() for x in os.environ.get("ONLY", "").split(",") if x.strip()}
DATE_TAG = datetime.datetime.utcnow().strftime("%Y-%m-%d")

TARGETS = [
    (
        "Backup - skywalker-shorts (Gemini API Auto)",
        "skywalker-shorts",
        "9a68d03",
        "skywalker_gemini_auto",
        "Skywalker Shorts: OLD Gemini API Automatic version (commit 9a68d03, before template/plan-file changes)",
    ),
    (
        "Backup - skywalker-shorts (New File Mode)",
        "skywalker-shorts",
        "HEAD",
        "skywalker_new_file_mode",
        "Skywalker Shorts: NEW Plan-File / Template version (latest main)",
    ),
    ("Backup - tg-edit-factory", "tg-edit-factory", "HEAD", "tg-edit-factory", "tg-edit-factory complete backup"),
    ("Backup - pro-edit", "pro-edit", "HEAD", "pro-edit", "pro-edit complete backup"),
    ("Backup - love-edits", "love-edits", "HEAD", "love-edits", "love-edits complete backup"),
    ("Backup - anime-edits", "anime-edits", "HEAD", "anime-edits", "anime-edits complete backup"),
    ("Backup - family-cam", "family-cam", "HEAD", "family-cam", "family-cam complete backup"),
    ("Backup - riyio-edits", "riyio-edits", "HEAD", "riyio-edits", "riyio-edits complete backup"),
    ("Backup - john", "john", "HEAD", "john", "john complete backup"),
    ("Backup - grok-riyo", "grok-riyo", "HEAD", "grok-riyo", "grok-riyo complete backup"),
    ("Backup - animation", "animation", "HEAD", "animation", "animation complete backup"),
    ("Backup - hyperframes", "hyperframes", "HEAD", "hyperframes", "hyperframes complete backup"),
]

TOPICS = [
    "01 Full Backup & Restore",
    "02 Workflows & CI",
    "03 Scripts & Code",
    "04 Config, Plans & Templates",
    "05 Docs, Assets & State",
]

SECRET_NAME_RE = re.compile(
    r"(^\.env($|\.)|\.pem$|\.key$|\.p12$|\.session$|\.kdbx$|client_secret|service_account|credentials\.json$)",
    re.IGNORECASE,
)
CODE_EXTS = {".py", ".sh", ".js", ".ts", ".tsx", ".jsx", ".mjs", ".cjs", ".go", ".rb", ".rs", ".java", ".c", ".cpp", ".h", ".ps1"}
CONFIG_EXTS = {".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".srt", ".gz", ".txt", ".env.example"}
DOC_EXTS = {".md", ".rst", ".adoc", ".pdf", ".html"}
CODE_DIRS = {"scripts", "src", "tpl", "userbot", "app", "lib", "core", "bot", "workers", "engine", "tools", "remotion", "packages"}
CONFIG_DIRS = {"config", "configs", "templates", "plans", "srt", "prompts", "schemas", "settings"}
MAX_SINGLE_FILE = 45 * 1024 * 1024  # 45MB per file safety cap inside archive


def is_secret_path(rel_path: str) -> bool:
    parts = Path(rel_path).parts
    if ".git" in parts:
        return True
    for p in parts:
        if SECRET_NAME_RE.search(p):
            return True
    return False


def run_cmd(cmd, cwd=None):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"cmd failed ({r.returncode}): {' '.join(cmd[:4])} :: {r.stderr[-400:]}")
    return r.stdout.strip()


async def safe_tg(coro_fn, label="tg", tries=8):
    for attempt in range(tries):
        try:
            return await coro_fn()
        except FloodWaitError as e:
            wait_s = int(e.seconds) + 3
            print(f"WAIT:{label}:{wait_s}s", flush=True)
            await asyncio.sleep(wait_s)
        except Exception as e:
            if attempt == tries - 1:
                raise
            print(f"RETRY:{label}:{type(e).__name__}", flush=True)
            await asyncio.sleep(3 * (attempt + 1))


async def get_topic_map(c, ch):
    tmap = {}
    try:
        res = await safe_tg(
            lambda: c(functions.messages.GetForumTopicsRequest(
                peer=ch, offset_date=0, offset_id=0, offset_topic=0, limit=100
            )),
            "get_topics",
        )
    except Exception:
        res = await safe_tg(
            lambda: c(functions.channels.GetForumTopicsRequest(
                channel=ch, offset_date=0, offset_id=0, offset_topic=0, limit=100
            )),
            "get_topics_ch",
        )
    for t in getattr(res, "topics", []):
        title = getattr(t, "title", None)
        tid = getattr(t, "id", None)
        if title and tid:
            tmap[title] = tid
    return tmap


async def ensure_forum_channel(c, have, title, about):
    if title in have:
        ch = have[title]
        print(f"CH:exists:{title}", flush=True)
    else:
        res = await safe_tg(
            lambda: c(functions.channels.CreateChannelRequest(
                title=title, about=about[:250], megagroup=True, forum=True
            )),
            f"create_ch:{title[:20]}",
        )
        ch = res.chats[0]
        have[title] = ch
        print(f"CH:new:{title}", flush=True)
        await asyncio.sleep(2.0)

    tmap = await get_topic_map(c, ch)
    for tname in TOPICS:
        if tname in tmap:
            continue
        upd = await safe_tg(
            lambda tn=tname: c(functions.messages.CreateForumTopicRequest(
                peer=ch, title=tn, random_id=random.getrandbits(63)
            )),
            f"topic:{tname[:15]}",
        )
        tid = None
        for u in getattr(upd, "updates", []):
            msg = getattr(u, "message", None)
            if msg and getattr(msg, "id", None):
                tid = msg.id
                break
        if tid:
            tmap[tname] = tid
        await asyncio.sleep(1.5)
    # Refresh once in case any id wasn't extracted from updates
    if any(t not in tmap for t in TOPICS):
        tmap = await get_topic_map(c, ch)
    return ch, tmap


def classify_file(rel_posix: str) -> str:
    parts = Path(rel_posix).parts
    top = parts[0].lower() if len(parts) > 1 else ""
    ext = Path(rel_posix).suffix.lower()
    name = Path(rel_posix).name.lower()

    if len(parts) >= 2 and parts[0] == ".github" and parts[1] == "workflows":
        return "workflows"
    if top in CODE_DIRS or (len(parts) == 1 and ext in CODE_EXTS):
        return "code"
    if top in CONFIG_DIRS or name in {
        "requirements.txt", "package.json", "package-lock.json", "dockerfile",
        "pyproject.toml", ".gitignore", ".gitattributes", "makefile", "procfile",
    } or (len(parts) == 1 and ext in CONFIG_EXTS):
        return "config"
    if top in {"docs", "doc", "state", "data", "assets"} or ext in DOC_EXTS:
        return "docs"
    if ext in CODE_EXTS:
        return "code"
    return "docs"


def extract_secret_names(repo_dir: Path) -> list:
    names = set()
    wf_dir = repo_dir / ".github" / "workflows"
    if wf_dir.is_dir():
        for p in wf_dir.glob("*.y*ml"):
            try:
                txt = p.read_text(errors="ignore")
                for m in re.findall(r"secrets\.([A-Za-z0-9_]+)", txt):
                    names.add(m)
            except Exception:
                pass
    return sorted(names)


def make_zip(zip_path: Path, base_dir: Path, rel_files: list) -> int:
    count = 0
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel in sorted(rel_files):
            fp = base_dir / rel
            if fp.is_file() and fp.stat().st_size <= MAX_SINGLE_FILE:
                zf.write(fp, arcname=rel)
                count += 1
    return count


def prepare_repo_artifacts(repo: str, ref: str, slug: str, work_root: Path):
    repo_dir = work_root / f"src_{slug}"
    out_dir = work_root / f"out_{slug}"
    out_dir.mkdir(parents=True, exist_ok=True)

    url = f"https://github.com/{OWNER}/{repo}.git"
    run_cmd(["git", "clone", "--no-single-branch", url, str(repo_dir)])

    if ref != "HEAD":
        run_cmd(["git", "checkout", "-B", "backup-snapshot", ref], cwd=repo_dir)

    commit_sha = run_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=repo_dir)
    commit_date = run_cmd(["git", "show", "-s", "--format=%ci", "HEAD"], cwd=repo_dir)
    commit_msg = run_cmd(["git", "show", "-s", "--format=%s", "HEAD"], cwd=repo_dir)
    commit_count = run_cmd(["git", "rev-list", "--count", "HEAD"], cwd=repo_dir)

    # 1. Git bundle (full history up to this ref)
    bundle_path = out_dir / f"{slug}_{DATE_TAG}_{commit_sha}.bundle"
    if ref == "HEAD":
        run_cmd(["git", "bundle", "create", str(bundle_path), "--all"], cwd=repo_dir)
    else:
        run_cmd(["git", "bundle", "create", str(bundle_path), "backup-snapshot"], cwd=repo_dir)

    # Walk all non-secret files
    all_files = []
    skipped_large = []
    buckets = {"workflows": [], "code": [], "config": [], "docs": []}
    for root, dirs, files in os.walk(repo_dir):
        dirs[:] = [d for d in dirs if d != ".git"]
        for fn in files:
            fp = Path(root) / fn
            rel = fp.relative_to(repo_dir).as_posix()
            if is_secret_path(rel):
                continue
            if fp.stat().st_size > MAX_SINGLE_FILE:
                skipped_large.append((rel, fp.stat().st_size))
                continue
            all_files.append(rel)
            buckets[classify_file(rel)].append(rel)

    # 2. Full working-tree tar.gz
    tar_path = out_dir / f"{slug}_{DATE_TAG}_{commit_sha}_full.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        for rel in sorted(all_files):
            tf.add(repo_dir / rel, arcname=f"{slug}/{rel}")

    # 3. Restore guide + manifest
    secret_names = extract_secret_names(repo_dir)
    wf_list = sorted(buckets["workflows"])
    restore_md = out_dir / f"README_RESTORE_{slug}.md"
    lines = [
        f"# {repo} — Telegram Backup ({DATE_TAG})",
        "",
        f"- **GitHub Repo:** `https://github.com/{OWNER}/{repo}`",
        f"- **Snapshot Ref:** `{ref}` (`{commit_sha}` — {commit_date})",
        f"- **Latest Commit:** {commit_msg}",
        f"- **Total Commits in Bundle:** {commit_count}",
        f"- **Total Backed-Up Files:** {len(all_files)}",
        "",
        "## How to Restore (Zero Effort)",
        "### Option A: Restore with Full Git History (.bundle)",
        "```bash",
        f"git clone {bundle_path.name} {repo}",
        f"cd {repo}",
        f"git remote set-url origin https://github.com/<NEW_USER>/{repo}.git",
        "git push --all origin && git push --tags origin",
        "```",
        "",
        "### Option B: Restore Snapshot Only (.tar.gz)",
        "```bash",
        f"tar -xzf {tar_path.name}",
        "```",
        "",
        "## GitHub Secrets Required (NAMES ONLY — values are never backed up)",
    ]
    if secret_names:
        for s in secret_names:
            lines.append(f"- `{s}`")
    else:
        lines.append("- (None referenced in workflows)")
    lines += ["", "## Workflows"]
    if wf_list:
        for w in wf_list:
            lines.append(f"- `{w}`")
    else:
        lines.append("- (No workflows)")
    if skipped_large:
        lines += ["", "## Large Files Skipped (>45MB, preserved in git bundle if tracked)"]
        for rel, sz in skipped_large:
            lines.append(f"- `{rel}` ({sz // (1024*1024)} MB)")
    lines += ["", "## File Tree (All Backed-Up Files)"]
    for rel in sorted(all_files):
        lines.append(f"- `{rel}`")
    restore_md.write_text("\n".join(lines), encoding="utf-8")

    # 4. Category folder zips
    cat_zips = {"workflows": [], "code": [], "config": [], "docs": []}
    for cat in ("workflows", "code", "config", "docs"):
        by_folder = {}
        for rel in buckets[cat]:
            parts = Path(rel).parts
            grp = parts[0] if len(parts) > 1 else "root_files"
            if cat == "workflows":
                grp = "workflows"
            by_folder.setdefault(grp, []).append(rel)
        for grp, flist in sorted(by_folder.items()):
            safe_grp = re.sub(r"[^A-Za-z0-9_.-]+", "_", grp)
            zp = out_dir / f"{cat}_{safe_grp}.zip"
            cnt = make_zip(zp, repo_dir, flist)
            if cnt > 0:
                cat_zips[cat].append((grp, zp, sorted(flist)))

    return {
        "repo_dir": repo_dir,
        "out_dir": out_dir,
        "commit_sha": commit_sha,
        "commit_date": commit_date,
        "commit_msg": commit_msg,
        "commit_count": commit_count,
        "file_count": len(all_files),
        "secret_names": secret_names,
        "bundle_path": bundle_path,
        "tar_path": tar_path,
        "restore_md": restore_md,
        "workflow_files": [repo_dir / w for w in wf_list],
        "cat_zips": cat_zips,
    }


async def upload_repo_backup(c, ch, tmap, title, repo, ref, slug, art):
    uploaded = 0

    # Topic 01: Full Backup & Restore
    t1 = tmap[TOPICS[0]]
    summary_text = (
        f"BACKUP: {title}\n"
        f"Date: {DATE_TAG} UTC\n"
        f"Repo: {OWNER}/{repo} @ {art['commit_sha']} ({art['commit_count']} commits)\n"
        f"Files: {art['file_count']} | Secrets needed (names): {len(art['secret_names'])}\n"
        f"Restore: download .bundle -> git clone <file>.bundle {repo}"
    )
    await safe_tg(lambda: c.send_message(ch, summary_text, reply_to=t1), f"msg:{slug}")
    await asyncio.sleep(1.0)
    for fp, cap in [
        (art["restore_md"], f"Restore guide + full file manifest + secret names ({art['commit_sha']})"),
        (art["bundle_path"], f"Full Git Bundle ({art['commit_count']} commits, complete history up to {art['commit_sha']})"),
        (art["tar_path"], f"Full Code Snapshot tar.gz ({art['file_count']} files, no secrets)"),
    ]:
        if fp.stat().st_size > 0:
            await safe_tg(lambda f=fp, cp=cap: c.send_file(ch, str(f), caption=cp, reply_to=t1), f"up:{fp.name[:20]}")
            uploaded += 1
            await asyncio.sleep(1.3)

    # Topic 02: Workflows & CI
    t2 = tmap[TOPICS[1]]
    if art["workflow_files"]:
        for wf in art["workflow_files"]:
            await safe_tg(lambda f=wf: c.send_file(ch, str(f), caption=f"Workflow: .github/workflows/{f.name}", reply_to=t2), f"wf:{wf.name[:20]}")
            uploaded += 1
            await asyncio.sleep(1.0)
        for grp, zp, flist in art["cat_zips"]["workflows"]:
            await safe_tg(lambda f=zp, n=len(flist): c.send_file(ch, str(f), caption=f"All workflows zip ({n} files)", reply_to=t2), "wf_zip")
            uploaded += 1
            await asyncio.sleep(1.2)
    else:
        await safe_tg(lambda: c.send_message(ch, "No GitHub Actions workflows in this repo.", reply_to=t2), "wf_empty")

    # Topics 03, 04, 05
    for cat, topic_name in [
        ("code", TOPICS[2]),
        ("config", TOPICS[3]),
        ("docs", TOPICS[4]),
    ]:
        tid = tmap[topic_name]
        items = art["cat_zips"][cat]
        if not items:
            await safe_tg(lambda t=tid, tn=topic_name: c.send_message(ch, f"No files in {tn} for this repo.", reply_to=t), f"empty:{cat}")
            await asyncio.sleep(0.8)
            continue
        for grp, zp, flist in items:
            preview = ", ".join(flist[:12])
            if len(flist) > 12:
                preview += f" ... (+{len(flist)-12} more)"
            cap = f"Folder: {grp} ({len(flist)} files)\n{preview}"[:950]
            await safe_tg(lambda f=zp, cp=cap, t=tid: c.send_file(ch, str(f), caption=cp, reply_to=t), f"up:{cat}:{grp[:15]}")
            uploaded += 1
            await asyncio.sleep(1.2)

    return uploaded


async def update_backups_folder(c, backup_channels):
    try:
        old = await safe_tg(lambda: c(functions.messages.GetDialogFiltersRequest()), "get_filters")
        filters = getattr(old, "filters", old)
        backups_filter = None
        used_ids = set()
        for f in filters:
            if isinstance(f, DialogFilter):
                used_ids.add(f.id)
                ftitle = getattr(f.title, "text", str(f.title))
                if ftitle.strip().lower() == "backups":
                    backups_filter = f

        peers = list(backups_filter.include_peers) if backups_filter else []
        seen_ch_ids = set()
        for p in peers:
            cid = getattr(p, "channel_id", None)
            if cid:
                seen_ch_ids.add(cid)

        added = 0
        for ch in backup_channels:
            inp = await c.get_input_entity(ch)
            cid = getattr(inp, "channel_id", None)
            if cid and cid not in seen_ch_ids:
                peers.append(inp)
                seen_ch_ids.add(cid)
                added += 1

        fid = backups_filter.id if backups_filter else max(used_ids or {1}) + 1
        pinned = list(backups_filter.pinned_peers) if backups_filter else []
        excl = list(backups_filter.exclude_peers) if backups_filter else []
        await safe_tg(
            lambda: c(functions.messages.UpdateDialogFilterRequest(
                id=fid,
                filter=DialogFilter(
                    id=fid,
                    title=TextWithEntities(text="Backups", entities=[]),
                    pinned_peers=pinned,
                    include_peers=peers[:100],
                    exclude_peers=excl,
                ),
            )),
            "update_backups_folder",
        )
        print(f"FOLDER:Backups:ok:added={added}:total={len(peers[:100])}", flush=True)
    except Exception as e:
        print(f"FOLDER:Backups:warn:{type(e).__name__}", flush=True)


async def main():
    c = TelegramClient(
        StringSession(os.environ["TG_SESSION"]),
        int(os.environ["TG_API_ID"]),
        os.environ["TG_API_HASH"],
    )
    await c.connect()
    dialogs = await safe_tg(lambda: c.get_dialogs(), "get_dialogs")
    have = {d.name: d.entity for d in dialogs if d.is_channel}

    summary = []
    backup_channels = []

    with tempfile.TemporaryDirectory(prefix="repo_bak_") as tmp:
        work_root = Path(tmp)
        for title, repo, ref, slug, about in TARGETS:
            if ONLY and repo.lower() not in ONLY and slug.lower() not in ONLY:
                continue
            print(f"START:{slug}:{repo}@{ref}", flush=True)
            try:
                art = prepare_repo_artifacts(repo, ref, slug, work_root)
                ch, tmap = await ensure_forum_channel(c, have, title, about)
                backup_channels.append(ch)
                uploaded = await upload_repo_backup(c, ch, tmap, title, repo, ref, slug, art)
                summary.append({
                    "channel": title,
                    "repo": repo,
                    "ref": ref,
                    "commit": art["commit_sha"],
                    "commits": art["commit_count"],
                    "files": art["file_count"],
                    "uploaded": uploaded,
                    "status": "ok",
                })
                print(f"DONE:{slug}:commit={art['commit_sha']}:files={art['file_count']}:up={uploaded}", flush=True)
                # Clean temp artifacts for this repo to keep disk tidy
                shutil.rmtree(art["repo_dir"], ignore_errors=True)
                shutil.rmtree(art["out_dir"], ignore_errors=True)
                await asyncio.sleep(3.0)
            except Exception as e:
                print(f"ERR:{slug}:{type(e).__name__}:{str(e)[:120]}", flush=True)
                summary.append({"channel": title, "repo": repo, "ref": ref, "status": f"error:{type(e).__name__}"})

    if backup_channels:
        await update_backups_folder(c, backup_channels)

    Path("backup_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    ok_n = sum(1 for x in summary if x.get("status") == "ok")
    print(f"ALL_DONE:{ok_n}/{len(summary)}", flush=True)
    await c.disconnect()
    if ok_n < len(summary):
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
