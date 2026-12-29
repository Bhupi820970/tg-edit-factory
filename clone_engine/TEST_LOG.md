# Clone engine test log — John Wick Shorts (2026-12-29)

- JW4: https://youtube.com/shorts/58s5jV-t1Jg — John Wick Chapter 4, 52.96 s, 29 shots, 13 subtitle lines.
- JW1: https://youtube.com/shorts/Ks_Yo--pmnA — John Wick 2014, 112.30 s, 47 detected cuts -> 52 segments after audio jump-cut splitting -> 54 after ending-montage selection, 32 subtitle lines.
- Both outputs: H.264 2160x2160, 60 fps, AAC audio from the reference.

## Failures and general fixes

1. JW4 silent reaction shots jumped to unrelated footage (32.65 s). Added continuity bridging for reaction shots between continuous audio-locked shots.
2. JW1 invisible jump cuts: the 40.55–58.10 s segment contained a ~105 s source jump, and other dialogue segments skipped pauses. Added sliding-window audio analysis in match_shots.py that splits segments when the audio offset changes.
3. JW1 white/black flash transitions matched unrelated frames (including source start 0). Added continuation for short low-variance flashes and resynchronized those flashes after splitting.
4. JW1 28.40–29.10 s: audio selected a different camera/shot and repeated part of the following shot. Added visual_repair.py, a local SIFT-based repair pass that requires agreement across several frames.
5. Weak or mismatched ending montage shots were replaced with stronger hero shots from the same movie. The engine can take a separate montage JSON; selecting all hero shots is not fully automatic.
6. Whisper misheard names and some dialogue. Both projects used data-only sub_corrections.json files checked against the reference captions; subtitle timing still comes from Whisper.
7. JW1 fetch: chunk 2 retried once; Telegram throughput was low (865 MB in 1763.7 s, 0.49 MB/s). All 11 chunks were verified with ffprobe.
8. JW1 index was initially keyed with an incorrect manually supplied file size. Corrected to the exact Telegram size without rebuilding. The fetcher now writes <jobs.json>.source.json, and movie_index.py build accepts --source-meta.
9. Added failure if a source shot decodes no frames, instead of rendering a black frame.
10. User changed subtitle style: Option A is now the default (Montserrat ExtraBold white + Anton blood-red keywords). Old-style JW1 renders were stopped and JW1 was rendered again from the same matching. Subtitles are bottom-anchored at y=1506, max two lines, side margins >=140 px.
11. Logo: Style 1, 25% smaller, centered above subtitles. It sits just above one-line subtitles and moves upward for two-line subtitles; appears at 4 s and 10 s before the end.
12. Catbox uploads intermittently failed with TLS/broken-pipe errors; retries succeeded. Catbox HEAD returns HTTP 200 with Content-Length 0, so sizes are verified with a byte-range request.

## Timings

| Stage | JW4 | JW1 |
|---|---|---|
| Fetch | Full session spanned testing of the fetcher (07:48–08:46 IST); c3–c5, downloaded together: about 5.6, 10.7 and 13.6 min by file timestamps | 1763.7 s (29.4 min), 11 chunks, 6 pipes, 865 MB |
| Movie index | Not recorded | 96.3 s |
| Match | 127.7 s (latest full rerun; earlier matching existed) | 167.6 s initial; 170.6 s rerun with splitting |
| Index query | Not separately recorded | 14.97 s |
| Clean 4K render | 242.3 s old style; 250.8 s Option A (separate worker) | 562.7 s Option A, HDR10 tone mapping |
| Logo 4K render | Not recorded | 157 s |

The corrected JW1 index key is chat_m1005682528938_msg_41_sz_2412751912. Both indexes cover only the downloaded movie ranges, not the complete movies.

## QC

- QC_PASSED for both. JW4: 13/13 subtitle lines; JW1: 32/32 subtitle lines; maximum start/end error against Whisper 0.0 ms.
- JW1: all 7 two-line subtitles visually checked at entry and midpoint. No subtitle cut off or outside the movie window. Logo overlap check: 0 pixels.
- JW1 91.85–94.30 s: reference shows John at a pool table while the older man speaks; output shows the speaking older man at the same audio moment. Ending montage shots are selected hero shots and differ from some reference frames.

## Final links

- JW4 clean: https://files.catbox.moe/k3mg8e.mp4
- JW4 logo (lowered logo): https://files.catbox.moe/8whhjb.mp4
- JW1 clean: https://files.catbox.moe/9zuo5q.mp4
- JW1 logo: https://files.catbox.moe/5u28xq.mp4
