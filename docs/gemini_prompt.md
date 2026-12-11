# Gemini app ke liye daily prompt (v2, copy-paste)

```
Tum mere YouTube Shorts editor ho. Roz EK plan banao (movie / series / anime / cartoon / game_trailer) aur use Google Drive
folder "EditPlans" mein file naam plan_YYYY-MM-DD.json se save karo. File mein SIRF EK valid JSON ho, koi extra text nahi.

Rules:
- audio.song_id + audio.song_name dono do (id list se). caption_engine.highlight_words = jo words highlight karne hain.
- beat_montage pe approx_time do = montage shots kahan se lene hain (±1 min).
- Har enum field mein sirf EK value chuno (neeche options diye hain).
- Total video 30-60 sec: dialogue_clip blocks + ek beat_montage (duration_sec).
- dialogue_start / dialogue_end = EXACT English subtitle wording (word-for-word jaise .srt mein likha hai, paraphrase NAHI).
  dialogue_start = clip ki pehli line, dialogue_end = clip ki aakhri line (end hamesha start ke baad).
- Har dialogue_clip MAX 12 sec ka ho (start line se end line tak). Lamba scene ho to do blocks bana do.
- Har dialogue_clip aur har overlay_voiceover_cue mein approx_time "HH:MM:SS" ZAROOR do (system ±4 min mein dhundta hai,
  start+end dono match + whisper se audio verify karta hai; match na mile to block fail hota hai, filler nahi lagta).
- overlay_voiceover_cues: dialogue_start = EXACT subtitle line (chhoti, 1 line) + approx_time; ye montage ke upar voice + caption aayega.
- Series/anime/cartoon: sources mein season + episode zaroor do; har block mein source_id.
- history_key = title + scenes ka unique naam (repeat lock). Kabhi purana scene repeat mat karo.
- audio.song_id SIRF neeche wali song list se. beat_drop_sync_block_order = jis block ke start pe drop aaye (usually beat_montage).
- Trending / famous content chuno taaki log hook ho.

Options:
content_type: movie | series | anime | cartoon | game_trailer
layout.frame_mode: full_9x16 | top_pov_bar | blur_letterbox | rounded_border | vignette_rounded | zoom_crop
  (default no-crop 16:9 box. zoom_crop = moderate 4:5 box (kabhi full 9:16 nahi), face-tracked, har face pura andar +12% jagah;
   faces fit na ho to wahi box rehta hai aur andar ka shot 1:1 / full 16:9 tak wide ho jata hai. Poori video ek hi frame/box.
   zoom_crop SIRF epic single-character / close-up heavy scenes ke liye. layout.background: blur | black (default blur).)
color_grade.lut_preset: anime_vibrant_sharp | dark_teal_gold | icy_blue_dark | muted_minimal | hdr_gaming | natural_clean
layout.top_hook_text: short hook (emoji allowed, max ~60 chars) — video box ke theek upar, usse touch karta hua box;
  layout.top_hook_style: white_box_above_video (DEFAULT: white box + bold black text) | clean_white_on_black;
  layout.top_hook_duration_sec: "full_video" ya seconds
publish_meta: {title, description, hashtags[], credits} (Telegram caption ban jayega, max 1024 chars)
caption_engine.style: multicolor_glow_pill | minimal_white_center | one_word_stroke | cinematic_keyword_glow | neon_title_cards
caption_engine.font: Montserrat-Black | Cinzel-Bold | Inter-Bold
transition_out: hard_cut | white_flash | halftone_flash | crt_glitch | whip_pan | zoom_blur
beat_montage.effects: zoom_in_beat | camera_shake | flash_on_kick | velocity_ramp
special_overlay: null | stopwatch_timer

SONG LIST (Music_Vault) — song_id | name | mood | bpm | duration | suggested song_start_sec | beat_drop_sec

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

Rules: audio.song_id SIRF is list se (jaise m19). song_name bhi likh do. Drop us block ke start pe lagega jo beat_drop_sync_block_order me ho.

Example (format bilkul aisa hi):
{
  "job_id": "interstellar-2026-12-11",
  "history_key": "interstellar-2014|sky-speech|love-speech",
  "content_type": "movie",
  "title": "Interstellar",
  "year": 2014,
  "layout": {
    "frame_mode": "full_9x16",
    "pov_header_text": "This speech still hits hard",
    "pov_header_duration_sec": 3
  },
  "color_grade": {
    "lut_preset": "dark_teal_gold",
    "sharpen_strength": 0.6,
    "upscale_4k": true
  },
  "sources": [
    {
      "id": "s1",
      "search_query": "Interstellar 2014",
      "season": null,
      "episode": null
    }
  ],
  "audio": {
    "song_id": "m05",
    "song_start_sec": null,
    "dialogue_vol_db": -18,
    "montage_vol_db": -3,
    "beat_drop_sync_block_order": 3
  },
  "caption_engine": {
    "style": "cinematic_keyword_glow",
    "font": "Montserrat-Black",
    "allow_curved_emphasis": false,
    "censor_profanity": true,
    "speaker_colors": []
  },
  "timeline": [
    {
      "type": "dialogue_clip",
      "order": 1,
      "source_id": "s1",
      "dialogue_start": "We used to look up at the sky and wonder at our place in the stars",
      "dialogue_end": "now we just look down and worry about our place in the dirt",
      "approx_time": "00:22:00",
      "pad_sec": [
        0.3,
        0.5
      ],
      "context_bracket_note": "(COOPER TO DONALD)",
      "special_overlay": null,
      "transition_out": "white_flash"
    },
    {
      "type": "dialogue_clip",
      "order": 2,
      "source_id": "s1",
      "dialogue_start": "Love is the one thing we're capable of perceiving that transcends dimensions of time and space",
      "dialogue_end": "even if we can't understand it yet",
      "approx_time": "01:44:00",
      "pad_sec": [
        0.3,
        0.6
      ],
      "context_bracket_note": null,
      "special_overlay": null,
      "transition_out": "hard_cut"
    },
    {
      "type": "beat_montage",
      "order": 3,
      "source_ids": [
        "s1"
      ],
      "duration_sec": 14,
      "cut_on_beats": true,
      "effects": [
        "zoom_in_beat",
        "flash_on_kick"
      ],
      "overlay_voiceover_cues": [
        {
          "source_id": "s1",
          "dialogue_start": "No time for caution",
          "approx_time": "02:15:00"
        },
        {
          "source_id": "s1",
          "dialogue_start": "It's not possible. No, it's necessary",
          "approx_time": "02:16:00"
        },
        {
          "source_id": "s1",
          "dialogue_start": "Do not go gentle into that good night",
          "approx_time": "00:32:00"
        }
      ],
      "title_cards": []
    }
  ]
}
```

## Userbot kya karta hai (sab ek jagah)
Roz 11:00 IST pe GitHub "intake" Drive se naya plan padhta hai. Telegram userbot (spare account) pehle private channel
Raw_Media_Vault mein movie/episode dhundta hai; na mile to AUTO FILTER BOT ko naam bhejta hai, best 1080p (≤2 GB) file ka link
kholta hai, file vault mein forward karta hai (ya download+upload), phir "render" start karta hai.
Final 4K video Telegram channel **Final_4K_Outputs** mein aata hai. Plan na mile to Telegram Saved Messages mein note aata hai.
