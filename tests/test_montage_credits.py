"""Montage shots must stay out of opening credits, end credits, title / logo cards and credit text.
Run: python3 tests/test_montage_credits.py   (no network, no Telegram; synthetic clips made with ffmpeg)."""
import os, sys, subprocess, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.environ.setdefault("DATA_KEY", "a" * 44)
import build2 as B  # noqa: E402

TMP = tempfile.mkdtemp(prefix="mon_cred_")
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONTB = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args, "-pix_fmt", "yuv420p"], check=True, timeout=120)


def clip(name):
    return os.path.join(TMP, name)


def make_clips():
    if os.path.exists(clip("normal.mp4")):
        return
    ff("-f", "lavfi", "-i", "testsrc2=s=1280x720:d=12", clip("normal.mp4"))
    ff("-i", clip("normal.mp4"), "-vf", "scale=1280:536,pad=1280:720:0:92:black", clip("letterbox.mp4"))
    ff("-i", clip("normal.mp4"), "-vf", "eq=brightness=-0.28:contrast=0.9", clip("dark_scene.mp4"))
    ff("-i", clip("normal.mp4"), "-vf",
       f"drawtext=fontfile={FONT}:text='We have to leave now before they come':fontcolor=white:fontsize=44:borderw=2:x=(w-tw)/2:y=h-90",
       clip("hardsub.mp4"))
    scroll = ",".join(
        f"drawtext=fontfile={FONT}:text='{t}':fontcolor=white:fontsize={s}:x=(w-tw)/2:y=h-60*t+{o}"
        for t, s, o in (("Directed by", 40, 0), ("John Smith", 48, 60), ("Produced by", 40, 180),
                        ("Jane Doe   Robert Roe", 44, 240), ("Music by Alan", 40, 360), ("Cast", 40, 480)))
    ff("-f", "lavfi", "-i", "color=black:s=1280x720:d=20", "-vf", scroll, clip("scroll_credits.mp4"))
    ff("-f", "lavfi", "-i", "color=black:s=1280x720:d=6", "-vf",
       f"drawtext=fontfile={FONTB}:text='STARRING':fontcolor=yellow:fontsize=60:x=(w-tw)/2:y=200,"
       f"drawtext=fontfile={FONTB}:text='SOME ACTOR NAME':fontcolor=yellow:fontsize=70:x=(w-tw)/2:y=330",
       clip("yellow_card.mp4"))
    ff("-f", "lavfi", "-i", "color=0x101838:s=1280x720:d=6", "-vf",
       f"drawtext=fontfile={FONTB}:text='STUDIO PICTURES':fontcolor=white:fontsize=80:x=(w-tw)/2:y=(h-th)/2",
       clip("logo_card.mp4"))
    ff("-f", "lavfi", "-i", "color=black:s=1280x720:d=4", clip("black.mp4"))
    over = ",".join(
        f"drawtext=fontfile={FONT}:text='{t}':fontcolor=white:fontsize={s}:x=(w-tw)/2:y=h-50*t+{o}"
        for t, s, o in (("Director of Photography", 40, 0), ("Some Person Name", 46, 60),
                        ("Edited by", 40, 170), ("Another Person", 46, 230), ("Casting by", 40, 340)))
    ff("-f", "lavfi", "-i", "testsrc2=s=1280x720:d=12", "-vf", "eq=brightness=-0.35:saturation=0.5," + over,
       clip("credits_over_dark.mp4"))
    ff("-f", "lavfi", "-i", "testsrc2=s=1280x720:d=12", "-vf", over, clip("credits_over_bright.mp4"))
    ff("-f", "lavfi", "-i", "testsrc2=s=1280x720:d=6", "-vf",
       "eq=brightness=-0.3," + ",".join(
           f"drawtext=fontfile={FONTB}:text='{t}':fontcolor=white:fontsize=50:x=(w-tw)/2:y={y}"
           for t, y in (("CAST", 150), ("ACTOR ONE", 260), ("ACTOR TWO", 370))),
       "-frames:v", "1", clip("fr.png"))
    ff("-loop", "1", "-i", clip("fr.png"), "-t", "6", clip("credits_freeze.mp4"))


def story_subs(dur, last_line_end, post_credit=None, credit_text=True):
    subs = []
    t = 130.0
    while t < last_line_end - 3:
        subs.append((t, t + 2.0, "some spoken line here"))
        t += 6.0
    subs.append((last_line_end - 2.0, last_line_end, "the last spoken line"))
    if credit_text:
        t = last_line_end + 20
        while t < dur - 5:
            subs.append((t, t + 3.0, "Directed by Someone"))
            t += 8
    if post_credit:
        subs.append((post_credit, post_credit + 2.0, "a line after the credits"))
    return subs


class SafeRange(unittest.TestCase):
    def test_feature_film_long_end_credits(self):
        # 2 h film with ~14 min end credits: old rule kept up to 88%, which could still touch long credit rolls
        lo, hi = B.montage_safe_range(7200, "movie")
        self.assertGreaterEqual(lo, 120.0)
        self.assertLessEqual(hi, 7200 - 0.15 * 7200 + 0.01)
        # 60 min film: the tail margin must cover ~10 min of credits (old rule left only 7 min)
        lo, hi = B.montage_safe_range(3600, "movie")
        self.assertLessEqual(hi, 3600 - 540)

    def test_feature_not_tagged_movie(self):
        # a long film whose plan has no / a different kind still gets the film margins
        lo, hi = B.montage_safe_range(6000, "")
        self.assertGreaterEqual(lo, 120.0)
        self.assertLessEqual(hi, 6000 * 0.85 + 0.01)

    def test_episode_keeps_usable_middle(self):
        for kind in ("anime", "series"):
            lo, hi = B.montage_safe_range(1440, kind)
            self.assertGreaterEqual(lo, 60.0)
            self.assertLessEqual(hi, 1440 * 0.84 + 0.01)
            self.assertGreater(hi - lo, 600.0)

    def test_subtitle_end_of_dialogue_cutoff(self):
        # story ends at 80 min, then 10 min of credits: nothing after the last line + buffer
        subs = story_subs(5400, 4800)
        lo, hi = B.montage_safe_range(5400, "movie", subs)
        self.assertLessEqual(hi, 4810.0 + 0.01)
        self.assertGreater(hi, 4400.0)

    def test_post_credit_scene_ignored(self):
        subs = story_subs(5400, 4500, post_credit=5330)
        self.assertAlmostEqual(B.last_story_dialogue_end(subs, 5400), 4500, delta=0.1)
        lo, hi = B.montage_safe_range(5400, "movie", subs)
        self.assertLessEqual(hi, 4510.0 + 0.01)

    def test_incomplete_subtitles_do_not_cut_story(self):
        # subtitles that stop half way are not trusted
        subs = story_subs(5400, 2000, credit_text=False)
        lo, hi = B.montage_safe_range(5400, "movie", subs)
        self.assertGreater(hi, 4000.0)

    def test_no_subtitles(self):
        self.assertIsNone(B.last_story_dialogue_end([], 5400))
        lo, hi = B.montage_safe_range(5400, "movie", None)
        self.assertLess(lo, hi)


class VisualCredits(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        make_clips()

    def bad(self, name, t=3.0, d=1.2):
        return B.montage_shot_bad(clip(name), t, d)

    def test_credit_cards_rejected(self):
        for name in ("scroll_credits.mp4", "yellow_card.mp4", "logo_card.mp4", "black.mp4",
                     "credits_over_dark.mp4", "credits_freeze.mp4"):
            self.assertTrue(self.bad(name), name)
        self.assertTrue(self.bad("scroll_credits.mp4", 9.0), "scroll late")
        self.assertTrue(self.bad("credits_over_bright.mp4", 4.0), "credits over bright picture")

    def test_normal_frames_pass(self):
        for name in ("normal.mp4", "letterbox.mp4", "dark_scene.mp4", "hardsub.mp4"):
            for t in (1.0, 3.0, 6.0):
                self.assertFalse(self.bad(name, t), f"{name}@{t}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
