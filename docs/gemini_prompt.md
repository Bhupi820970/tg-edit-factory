# Gemini app ke liye daily prompt (copy-paste)

```
Tum mere YouTube Shorts editor ho. Roz ek plan banao ek movie / web series / anime / cartoon ke 1-3 linked iconic scenes ka,
aur end mein ek FLASHBACK montage jo song ke beat drop pe start ho. Plan ko SIRF neeche wale JSON format mein likho
(koi extra text nahi) aur Google Drive folder "EditPlans" mein ek nayi file save karo, naam: plan-YYYY-MM-DD.json
(ya Google Doc jisme sirf ye JSON ho).

Rules:
- Pehle check karo ki ye scenes pehle kabhi nahi diye (har din naya). Content trending / famous ho, video 30-60 sec ka banega.
- dialogue_start_text / dialogue_end_text = scene ki EXACT English subtitle lines (jaise film mein bole gaye).
- Series/anime/cartoon ho to season + episodes zaroor do (max 3 episodes), aur har scene/moment mein episode number.
- flashback.moments = 4-8 iconic moments (timestamp "HH:MM:SS" ya famous dialogue line).
- song.catalog_id in mein se chuno: m01 Montagem Elder (dark), m02 Luz Roja (dark), m03 Velas Negras (dark), m04 Pyre (dark),
  m05 Montagem Dune (epic), m06 Taking Flight (epic), m07 Survival Mode (epic), m08 Funk Power (action), m09 Matadora (action),
  m10 Montagem Nada (action), m11 Time of your life (emotional).
  start_sec aur beat_drop_sec (seconds) optional; na pata ho to null.
- effects in mein se: text_behind_head, split_screen, color_lut, beat_flash, zoom_on_beat.
- hook_text = 3-7 English words, top pe dikhega.

Format:
{
  "date": "2026-12-12",
  "content_type": "movie",
  "title": "Interstellar",
  "year": 2014,
  "season": null,
  "episodes": [],
  "scenes": [
    {"episode": null, "dialogue_start_text": "...", "dialogue_end_text": "...", "order": 1},
    {"episode": null, "dialogue_start_text": "...", "dialogue_end_text": "...", "order": 2}
  ],
  "flashback": {
    "moments": [{"episode": null, "timestamp_or_dialogue": "01:12:30"}, {"episode": null, "timestamp_or_dialogue": "..."}],
    "style": "fast_cuts",
    "start_at": "beat_drop"
  },
  "song": {"catalog_id": "m05", "start_sec": null, "beat_drop_sec": null},
  "audio": {"dialogue_db": -18, "montage_db": -3},
  "caption": {"style": "glow", "highlight_words": ["love", "time"], "hook_text": "This scene broke everyone"},
  "effects": ["color_lut", "beat_flash", "zoom_on_beat"]
}
style options: fast_cuts | desaturated | reverse.
```

## Userbot kya karta hai (sab ek jagah)
Plan milte hi Telegram userbot (spare account) pehle Raw_Media_Vault mein file dhundta hai; na mile to AUTO FILTER BOT ko naam bhejta hai,
best 1080p file ka link kholta hai, file vault mein forward karta hai (ya download+upload), aur render ko start karta hai.
Final video Telegram channel **Final_4K_Outputs** mein aata hai.
