# tg-edit-factory

Roz ek vertical 4K Short (2160x3840, 60fps) banata hai: movie/series scenes + song + flashback montage.
Saari choices (scene, cuts, song, beat drop, flashback) **Gemini ke plan** se aati hain. Koi auto clip picking nahi.

## Flow (simple)
1. **Gemini app** roz plan likhta hai (format: `docs/gemini_prompt.md`) aur Google Drive folder **EditPlans** mein file save karta hai.
2. **intake** (har ~10 min, ya manual; pehle sasta check, naya plan na ho toh seconds me band, Telegram nahi chhuta; plan_*.json koi bhi naam; ek run saare naye plans ek-ek karke fetch+render karta hai, oldest first; fail plan max 2 baar): Drive se naya plan padhta hai → schema check → purane edits se repeat check.
   Plan na mile toh fallback queue, warna skip + Telegram Saved Messages mein note.
3. **Telegram userbot** (`userbot/fetch.py`, owner ke spare Telegram account pe, GitHub runner se):
   - pehle **Raw_Media_Vault** (private channel) mein file dhundta hai;
   - na mile toh AUTO FILTER BOT ko title (+year / SxxEyy) DM karta hai, reply ki file list se best 1080p+ (≤2 GB, x264/x265 > AV1) chunta hai,
     `/start <link>` se file leta hai aur vault mein **forward** karta hai (forward band ho toh download + upload);
   - anti-ban: har action ke beech 30-90 s random gap, FloodWait obey, din me max 5 bot DM, max 6 join; groups mein kabhi post nahi.
   - phir **render** ko signal (encrypted payload) bhejta hai.
4. **render**: vault se video + Music_Vault se song, subtitles (embedded → OpenSubtitles → whisper), dialogue match se scene cut,
   Skywalker-style word-by-word captions (`skycaps/`, copied unchanged), hook text upar, flashback beat-drop pe beats ke saath,
   audio ducking (-18 dB dialogue, -3 dB montage), blur background + fit (video **kabhi crop nahi**), 2160x3840 60fps x264.
   Final video **Final_4K_Outputs** channel mein jaata hai, history update hoti hai, raw files delete.

## Plan format
- **v2 (primary)**: `schemas/plan_v2.schema.json` — job_id, history_key, layout (frame_mode incl. optional face-safe `zoom_crop`,
  top_hook_text/style/duration with emoji), color_grade presets, sources[], audio (song_id, beat_drop_sync_block_order), caption_engine,
  timeline[] (dialogue_clip / beat_montage, approx_time fallback ±3 min), publish_meta (Telegram caption, 1024-char safe).
  `scripts/plan_tools.py` validates + normalizes it. Old v1 (`schemas/plan.schema.json`) still works.
- zoom_crop: OpenCV face detection per shot; crop window must contain every face, else automatic no-crop (blur fit).
- Baked-in black bars of the source are removed before layout (only pure-black rows; picture never cut).

## Privacy (repo public hai)
- Logs sirf coded lines (jaise `S1:03 B:dm F:ok X:ok`). Titles/channel names kabhi logs mein nahi.
- `data/*.enc` (history, songs catalog, state) encrypted hain (secret `DATA_KEY`). Reports box ki public key se encrypted artifacts.
- Plan sirf data hai: JSON schema se validate hota hai, kabhi execute nahi hota.
- Workflows sirf schedule / workflow_dispatch / repository_dispatch pe; actions SHA-pinned; default token read-only.

## Secrets
| Secret | Kya hai |
|---|---|
| TG_API_ID, TG_API_HASH, TG_SESSION | userbot login (ban chuka) |
| GH_PAT | render ko trigger karne ke liye |
| DATA_KEY | encrypted data files ki key (box pe bhi copy) |
| FILTER_BOT | auto filter bot ka username |
| GDRIVE_SA_JSON | **abhi baaki**: Google service account ki JSON key |
| EDITPLANS_FOLDER_ID | **abhi baaki**: Drive folder "EditPlans" ka id |
| OPENSUBTITLES_API_KEY | optional (free key) |

### Drive setup (ek baar)
1. Google account (gta999897@gmail.com) pe Google Cloud project → **Google Drive API enable** → Service account banao → **JSON key** download.
2. Gemini wale Google account ke Drive mein folder **EditPlans** banao → us folder ko service account ke email (`...@...iam.gserviceaccount.com`) ke saath **Viewer** share karo.
3. Folder URL ka last part = folder id.
4. `gh secret set GDRIVE_SA_JSON < key.json` aur `gh secret set EDITPLANS_FOLDER_ID` (repo: Bhupi820970/tg-edit-factory). Key file phir box se delete.

## Songs
`seed-music` workflow box ke songs ko (encrypted temporary release se) Music_Vault mein daalta hai aur `data/songs_catalog.enc` banata hai
(id m01.. , vibe, beat_drop_sec librosa se). Song ids Gemini prompt mein diye hain.
