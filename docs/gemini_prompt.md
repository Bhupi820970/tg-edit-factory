# Gemini guide v3 — daily plan (copy-paste prompt + exact JSON format)

## Kya karna hai (simple words mein)
Tum ek short "movie edit" ka plan banate ho. **Structure poora tumhare haath mein hai** — system sirf plan follow karta hai:
- Kitne dialogue clips (1, 2, 3 ya zyada — chain karke 40–60 sec ka dialogue bhi chalega), kis order mein, kitne lambe.
- Montage chahiye ya nahi (0 ya 1 beat_montage), kahan aaye (shuru, beech, aakhir mein), aur music ka HARD drop kis block pe aaye.
- Music dialogue ke neeche automatically dabb jaata hai; montage pe upar aata hai.
- Frame: `fullscreen` (YT short style, poora 9:16, face-tracked, speaker ka face beech mein, optional safed top bar) ya
  `landscape` (poora 16:9 width, beech mein, upar safed hook box jo video ko touch kare, captions video ke andar).
- Captions: word-by-word, SAARE UPPERCASE, safed + kaala outline; sirf tumhare chune hue KEY words rang mein.
Safety limits (system inhe cross nahi karega): **har dialogue clip max 30 sec**, **poori video max 90 sec** (usse zyada ho to baad ke blocks hat jaate hain).
File Google Drive folder "EditPlans" mein `plan_YYYY-MM-DD.json` naam se, sirf EK valid JSON (koi extra text nahi).

## Tumhe kya decide karna hai (aur kaise)
| Cheez | Field | Rule |
|---|---|---|
| Frame | `layout.frame_mode` | `fullscreen` (9:16 face-tracked) ya `landscape` (poora 16:9 width, beech mein, upar/neeche kaala). Har video ke liye tum chuno; poori video mein ek hi. |
| Top bar / hook | `layout.top_bar_text` | Chhota quote/hook (≤ 60 char, emoji ok). Safed box + kaala bold text, poori video mein: fullscreen mein sabse upar, landscape mein video ke upar touch karta hua. Nahi chahiye to null. |
| Dialogue clips | `timeline[].dialogue_start / dialogue_end` | **EXACT subtitle wording** (word-for-word jaise .srt mein hai, paraphrase NAHI). start = pehli line, end = aakhri line, end hamesha start ke baad. |
| Clip length | — | Tum decide karo (chhota hook ya lamba scene). Safety cap: clip ≤ 30 sec, total video ≤ 90 sec. |
| Time hint | `approx_time` `"HH:MM:SS"` | Har dialogue_clip aur voiceover cue mein ZAROOR (±4 min mein dhundta hai). Sahi nahi pata to bhi best guess do. |
| Key words | `caption_engine.highlight_words` | Object: `{"WORD":"colour"}`. Colours: red, green, gold, cyan, blue, orange, pink, purple (ya `#RRGGBB`). 4–8 words, sirf emotional/power words. |
| Song | `audio.song_id` + `audio.song_name` + `audio.song_start_sec` | Neeche wali list se. Drop us jagah aaye jahan montage shuru hota hai (`beat_drop_sync_block_order` = jis block ke START pe drop aana chahiye, usually montage ka order). |
| Montage (optional) | `beat_montage.shot_list` | Chahiye to 6–10 shots: `{"source_id","approx_time"}` (alag-alag visual moments). `duration_sec` tum chuno. Nahi chahiye to beat_montage block hi mat daalo. |
| Effects | `beat_montage.effects` | Chuno: `zoom_in_beat`, `camera_shake`, `flash_on_kick`, `speed_ramp`, `light_leaks`. |
| Voiceover | `beat_montage.overlay_voiceover_cues` | 0–2 chhoti lines (exact subtitle, 1 line) + `approx_time`. Montage ke upar awaaz + caption. |
| Grade | `color_grade.lut_preset` | `icy_blue_dark`, `dark_teal_gold`, `anime_vibrant_sharp`, `muted_minimal`, `hdr_gaming`, `natural_clean` (dark, moody, high contrast ke liye pehle do). `sharpen_strength` 0.6–1.5. |
| Publish | `publish_meta` | `title`, `description`, `hashtags[]`, `credits` (Telegram caption, max 1024 char). |
| Repeat lock | `history_key` | Unique naam (title + scenes). Purana scene kabhi repeat mat karo. |

Dhyan do: system har clip ko subtitle se dhundta hai, phir **whisper + vocal isolation se awaaz verify** karta hai.
Match na mile to wo block fail hota hai (filler nahi lagta). Isliye exact wording + sahi approx_time zaroori hai.
Trending / famous scenes chuno taaki log hook ho.

## Owner: Gemini se kya maangna hai (3 steps)
1. Gemini mein naya chat kholo. Neeche wala **Prompt (copy-paste)** + is file ki **SONG LIST** paste karo.
2. Uske baad ek line mein batao aaj ka topic, jaise: `Aaj ka plan: Interstellar, docking scene, fullscreen, 2 dialogue clips + montage` ya
   `landscape mode, sirf dialogue (montage nahi), 45 sec`. Gemini structure khud decide karega agar tum kuch na bolo.
3. Gemini jo JSON de use Drive folder "EditPlans" mein `plan_YYYY-MM-DD.json` naam se save karo (sirf JSON, extra text nahi).
Tip: exact dialogue lines ke liye movie ki `.srt` Gemini ko upload kar do (warna wording galat ho sakti hai aur block fail hoga).

## Prompt (copy-paste)
```
Tum mere YouTube Shorts movie-edit planner ho. Roz EK plan banao aur Google Drive folder "EditPlans" mein plan_YYYY-MM-DD.json
naam se save karo. File mein SIRF EK valid JSON ho (neeche ka schema/example follow karo), koi extra text nahi.
Rules: Structure tum decide karo: kitne dialogue_clip (EXACT subtitle wording + approx_time, har clip <=30 sec), montage chahiye ya nahi
(shot_list approx_time ke saath, effects, optional voiceover cue), music drop kis block pe (audio.beat_drop_sync_block_order). Total video <=90 sec.
layout.frame_mode tum chuno: "fullscreen" ya "landscape". layout.top_bar_text = chhota quote. caption_engine.highlight_words = {"WORD":"colour"}.
audio.song_id/song_name/song_start_sec SIRF neeche ki list se. Famous/trending scene chuno, purana repeat mat karo (history_key unique).
```

## Exact JSON schema (fields)
Required top-level: `job_id`, `history_key`, `content_type` (movie|series|anime|cartoon|game_trailer), `title`, `sources[]`, `audio`, `timeline[]`.
Optional: `year`, `layout`, `color_grade`, `caption_engine`, `publish_meta`, `export`.
- `sources[]`: `{id, search_query, season|null, episode|null}` (series/anime mein season+episode zaroori)
- `layout`: `frame_mode` fullscreen|landscape (tum chuno), `top_bar_text` string|null, `top_hook_style` white_box_above_video (default)|clean_white_on_black,
  `background` black (default)|blur (sirf landscape mein dikhta hai)
- `color_grade`: `lut_preset`, `sharpen_strength`, `upscale_4k`
- `audio`: `song_id`, `song_name`, `song_start_sec`, `dialogue_vol_db` (-18), `montage_vol_db` (-3), `beat_drop_sync_block_order`
- `caption_engine`: `style`, `highlight_words` (object word->colour; purana array format bhi chalta hai, tab sab gold)
- `timeline[]` dialogue_clip: `order`, `type`, `source_id`, `dialogue_start`, `dialogue_end`, `approx_time`, `pad_sec [before,after]`, `transition_out`
  (hard_cut|white_flash|halftone_flash|crt_glitch|whip_pan|zoom_blur), `push_in` (default true)
- `timeline[]` beat_montage: `order`, `type`, `source_ids`, `duration_sec`, `cut_on_beats`, `effects[]`, `shot_list[]`, `overlay_voiceover_cues[]`, `title_cards[]`
- `publish_meta`: `title, description, hashtags[], credits`

## Poora example (copy karke badlo)
```json
{
 "job_id": "2026-12-11_interstellar_refstyle",
 "history_key": "interstellar_gentle_love_refstyle_02",
 "content_type": "movie",
 "title": "Interstellar",
 "year": 2014,
 "layout": {
  "frame_mode": "fullscreen",
  "top_bar_text": "Love Is The One Thing That Transcends Time",
  "top_hook_style": "white_box_above_video",
  "background": "black"
 },
 "color_grade": {
  "lut_preset": "dark_teal_gold",
  "sharpen_strength": 1.2,
  "upscale_4k": true
 },
 "sources": [
  {
   "id": "src_1",
   "search_query": "Interstellar 2014 1080p",
   "season": null,
   "episode": null
  }
 ],
 "audio": {
  "song_id": "m05",
  "song_name": "Montagem Dune",
  "song_start_sec": 74.7,
  "dialogue_vol_db": -18,
  "montage_vol_db": -3,
  "beat_drop_sync_block_order": 3
 },
 "caption_engine": {
  "style": "cinematic_keyword_glow",
  "highlight_words": {
   "GENTLE": "red",
   "DYING": "red",
   "LIGHT": "gold",
   "LOVE": "red",
   "OBSERVABLE": "green",
   "MEAN": "cyan",
   "SOMETHING": "cyan"
  }
 },
 "timeline": [
  {
   "order": 1,
   "type": "dialogue_clip",
   "source_id": "src_1",
   "dialogue_start": "Do not go gentle into that good night",
   "dialogue_end": "Rage, rage against the dying of the light",
   "pad_sec": [
    0.2,
    0.35
   ],
   "transition_out": "hard_cut",
   "approx_time": "00:50:10",
   "push_in": true
  },
  {
   "order": 2,
   "type": "dialogue_clip",
   "source_id": "src_1",
   "dialogue_start": "Love isn't something we invented",
   "dialogue_end": "It has to mean something",
   "pad_sec": [
    0.2,
    0.35
   ],
   "transition_out": "white_flash",
   "approx_time": "01:47:30"
  },
  {
   "order": 3,
   "type": "beat_montage",
   "source_ids": [
    "src_1"
   ],
   "duration_sec": 12,
   "cut_on_beats": true,
   "effects": [
    "zoom_in_beat",
    "camera_shake",
    "flash_on_kick",
    "speed_ramp",
    "light_leaks"
   ],
   "shot_list": [
    {
     "source_id": "src_1",
     "approx_time": "02:04:40"
    },
    {
     "source_id": "src_1",
     "approx_time": "02:05:10"
    },
    {
     "source_id": "src_1",
     "approx_time": "02:05:40"
    },
    {
     "source_id": "src_1",
     "approx_time": "02:06:10"
    },
    {
     "source_id": "src_1",
     "approx_time": "02:06:40"
    },
    {
     "source_id": "src_1",
     "approx_time": "01:40:20"
    },
    {
     "source_id": "src_1",
     "approx_time": "00:50:00"
    },
    {
     "source_id": "src_1",
     "approx_time": "00:30:30"
    }
   ],
   "overlay_voiceover_cues": [
    {
     "source_id": "src_1",
     "dialogue_start": "No time for caution",
     "approx_time": "02:05:40"
    }
   ],
   "title_cards": []
  }
 ],
 "export": {
  "resolution": "2160x3840",
  "fps": 60,
  "bitrate": "35M"
 },
 "publish_meta": {
  "title": "Do not go gentle. 🚀 #interstellar #shorts",
  "description": "Interstellar (2014) edit.",
  "hashtags": [
   "#interstellar",
   "#cinema",
   "#movieedit",
   "#shorts"
  ],
  "credits": {
   "source_title": "Interstellar (2014)",
   "song_credit": "Montagem Dune"
  }
 }
}
```

## SONG LIST (Music_Vault) — song_id | name | mood | bpm | duration | suggested song_start_sec | beat_drop_sec
m01 | Montagem Elder (Super Slowed) | dark | 108 | 112s | start 54.9 | drop 68.92
m02 | Luz Roja (Slowed) | dark | 112 | 123s | start 54.7 | drop 68.71
m03 | Velas Negras (Slowed) | dark | 152 | 105s | start 4.2 | drop 18.25
m04 | Pyre | dark | 99 | 139s | start 4.9 | drop 18.92
m05 | Montagem Dune | epic | 136 | 117s | start 74.7 | drop 88.7
m06 | Taking Flight | epic | 129 | 106s | start 64.2 | drop 78.23
m07 | Survival Mode | epic | 144 | 129s | start 20.3 | drop 34.32
m08 | Funk Power (Ultra Slowed) | action | 96 | 106s | start 0 | drop 10.77
m09 | Matadora | action | 129 | 89s | start 30.1 | drop 44.09
m10 | Montagem Nada | action | 129 | 72s | start 11.9 | drop 25.89
m11 | Time of your life | emotional | 129 | 164s | start 3.1 | drop 17.14
m12 | Funk Mandala (Slowed) | anime_aura | 103 | 345s | start 32.8 | drop 46.76
m13 | Raya (Slowed) | anime_aura | 99 | 110s | start 20.4 | drop 34.44
m14 | UdieNnx - STRUCT (Slowed) | anime_aura | 112 | 322s | start 72.8 | drop 86.8
m15 | INTERWORLD - METAMORPHOSIS (Slowed) | anime_aura | 144 | 172s | start 0 | drop 13.26
m16 | Kordhell - Murder In My Mind (Slowed) | anime_aura | 96 | 178s | start 6.6 | drop 20.6
m17 | LXNGVX - Montagem Mysterious Game (Slowed) | anime_aura | 112 | 118s | start 19.8 | drop 33.81
m18 | Childish Gambino - L.E.S. (Instrumental) | epic_cinematic | 52 | 335s | start 24.8 | drop 38.78
m19 | M83 - Solitude (Felsmann + Tiley Reinterpretation) | epic_cinematic | 62 | 222s | start 73.6 | drop 87.63
m20 | Hans Zimmer - Time (Slowed + Reverb) | epic_cinematic | 96 | 359s | start 105.3 | drop 119.35
m21 | VØJ, Narvent - Memory Reboot (Slowed) | epic_cinematic | 144 | 236s | start 0 | drop 11.7
m22 | Pastel Ghost - Dark Beach (Slowed) | epic_cinematic | 103 | 274s | start 18.9 | drop 32.88
m23 | Mr.Kitty - After Dark (Slowed) | smooth_classy | 118 | 302s | start 22.4 | drop 36.43
m24 | Tame Impala - Let It Happen (Instrumental) | smooth_classy | 123 | 470s | start 42.3 | drop 56.29
m25 | The Weeknd - Moth To A Flame (Instrumental) | smooth_classy | 60 | 234s | start 50.1 | drop 64.11
m26 | Daft Punk - Veridis Quo (Slowed) | smooth_classy | 92 | 397s | start 48.9 | drop 62.93
m27 | Patrice Rushen - Forget Me Nots (Instrumental Sped Up) | fast_comedy | 112 | 295s | start 40.5 | drop 54.5
m28 | Gorillaz - Dare (Instrumental) | fast_comedy | 118 | 250s | start 0 | drop 8.36
m29 | Bôa - Duvet (Sped Up Instrumental) | fast_comedy | 112 | 188s | start 1.6 | drop 15.63
m30 | Øneheart & Reidenshi - Snowfall (Slowed) | motivation | 78 | 151s | start 10.5 | drop 24.54
m31 | gibran alcocer - Idea 10 (Slowed) | motivation | 144 | 159s | start 58.0 | drop 72.01
m32 | X-COOL! (Ultra Slowed) | anime_aura | 92 | 148s | start 0 | drop 7.94

## Userbot kya karta hai
Roz 11:00 IST pe GitHub "intake" Drive se naya plan padhta hai. Telegram userbot (spare account) Raw_Media_Vault mein movie dhundta hai;
na mile to AUTO FILTER BOT se best 1080p file leta hai, vault mein forward karta hai, phir "render" chalta hai.
Final 4K video channel **Final_4K_Outputs** mein aata hai. Plan na mile to Telegram Saved Messages mein note aata hai.


## Intro, credits and post-credit scenes (BiBi, Dec 18, 2026)
For every movie, web series, anime or cartoon, never put an intro, opening theme, ending theme, end credits, post-credit scene, recap, or next-episode preview into dialogue clips or montage shots. These can appear at the beginning, in the middle, or at the end of the source. Choose only story scenes with the characters.
