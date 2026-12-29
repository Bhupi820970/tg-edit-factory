"""Render skips of Dec 21 evening: too-short edits after a failed same-scene extension, a plan whose lines are not
in the title at all, and a finished edit thrown away by the caption-repeat check. Synthetic data only.
Run: python3 -m unittest tests.test_bib78_render_skips   (no network, no Telegram, no Drive)."""
import os, sys, random, base64, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.environ.setdefault("DATA_KEY", base64.b64encode(b"k" * 32).decode())
import build2 as B       # noqa: E402

B.log = lambda *a, **k: None


def words_from(tokens, gaps):
    out, t = [], 0.0
    for tok, g in zip(tokens, gaps):
        t += g
        out.append({"t0": t, "t1": t + 0.3, "word": tok}); t += 0.3
    return out


class CaptionRepeat(unittest.TestCase):
    def test_new_repeat_after_removal_is_also_removed(self):
        # one pass left a fresh repeat where the words around the removed copy met -> final check failed the edit
        toks = "a b b a b b b b b b b a".split()
        gaps = [0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 3.5, 0.1, 0.1, 3.5]
        w = words_from(toks, gaps)
        self.assertEqual(B.count_repeated_phrases(B.drop_repeated_phrases(w)), 0)

    def test_same_line_said_by_several_people(self):
        line = "alpha beta gamma delta epsilon".split()
        toks = line * 3 + "zeta eta".split()
        w = words_from(toks, [0.1] * len(toks))
        out = B.drop_repeated_phrases(w)
        self.assertEqual([x["word"] for x in out], line + ["zeta", "eta"])
        self.assertEqual(B.count_repeated_phrases(out), 0)

    def test_never_leaves_a_counted_repeat(self):
        rnd = random.Random(7)
        for _ in range(3000):
            n = rnd.randint(6, 16)
            toks = [rnd.choice("abc") for _ in range(n)]
            gaps = [rnd.choice([0.1, 0.1, 0.1, 3.5]) for _ in range(n)]
            w = words_from(toks, gaps)
            self.assertEqual(B.count_repeated_phrases(B.drop_repeated_phrases(w)), 0, toks)

    def test_natural_short_repeat_kept(self):
        w = words_from("no no go".split(), [0.1] * 3)
        self.assertEqual(len(B.drop_repeated_phrases(w)), 3)


class ShortEditExtension(unittest.TestCase):
    # one planned line with long pauses around it: (start, end, text) in source seconds
    CUES = [(100.0, 102.5, "first line here"), (102.7, 104.6, "second"), (110.0, 111.4, "third"),
            (120.6, 123.6, "fourth line of the scene"), (123.8, 126.7, "fifth line"), (126.9, 129.4, "sixth line"),
            (129.5, 132.1, "the planned line"), (149.5, 152.6, "much later line")]

    def test_wide_gap_try_gains_more_than_strict(self):
        st, en = 129.5 - 0.7, 132.1 + 1.5
        need = 25 + 1.5 - (en - st + 9.0)
        _, _, g_strict = B.extend_window(self.CUES, st, en, need)
        n_st, n_en, g_wide = B.extend_window(self.CUES, st, en, need, gap_max=B.EXT_GAP_WIDE)
        self.assertGreater(g_wide, g_strict)
        self.assertLessEqual(n_en - n_st, B.EXT_MAX_BLOCK)

    def test_pad_fills_missing_seconds_with_same_footage(self):
        st, en = 4462.0, 4466.25                # 4.25 s clip + 9 s montage = 13.25 s (was skipped)
        need = B.MIN_EDIT_SEC + B.EXT_MARGIN - (en - st + 9.0)
        n_st, n_en, g = B.pad_window(st, en, need, busy=(), src_len=8000.0)
        self.assertGreaterEqual(g, need - 0.01)
        self.assertGreaterEqual((n_en - n_st) + 9.0, B.MIN_EDIT_SEC)
        self.assertLessEqual(n_en - en, B.PAD_MAX + 1e-6)
        self.assertLessEqual(st - n_st, B.PAD_MAX + 1e-6)

    def test_pad_respects_source_end_and_other_clips(self):
        n_st, n_en, g = B.pad_window(100.0, 110.0, 20.0, busy=[(112.0, 130.0)], src_len=0.0)
        self.assertLessEqual(n_en, 112.0)
        n_st, n_en, g = B.pad_window(100.0, 110.0, 20.0, busy=[(80.0, 95.0)], src_len=113.0)
        self.assertLessEqual(n_en, 112.5 + 1e-6)
        self.assertGreaterEqual(n_st, 95.0)
        self.assertLessEqual(n_en - n_st, B.EXT_MAX_BLOCK)

    def test_gap_tightening_never_breaks_the_minimum(self):
        caps = [(0.5, 2.0, "a"), (12.0, 14.0, "b")]
        iv, cut, kept = B.gap_intervals(caps, 16.0, slack=1e9)
        self.assertFalse(kept); self.assertGreater(cut, 5.0)
        iv, cut, kept = B.gap_intervals(caps, 16.0, slack=2.0)
        self.assertTrue(kept); self.assertEqual(iv, [(0.0, 16.0)])
        iv, cut, kept = B.gap_intervals(caps, 16.0, slack=1e9, keep=True)
        self.assertTrue(kept); self.assertEqual(iv, [(0.0, 16.0)])
        self.assertEqual(B.gap_intervals([(0.5, 2.0, "a")], 5.0)[0], [(0.0, 5.0)])


class PlanLinesAbsent(unittest.TestCase):
    def _words(self, spans):
        out = []
        for a, b in spans:
            t = a
            while t < b:
                out.append((t, t + 0.3, B.W("word"))); t += 0.45
        return out

    def test_uses_speech_at_plan_time(self):
        base, ap = 1000.0, 1040.0
        words = self._words([(5, 9), (36, 44), (45.5, 52), (70, 74)])   # seconds from base
        m = B.plan_time_block(words, base, ap, 18.0)
        self.assertIsNotNone(m)
        self.assertEqual(m["method"], "plan_time")
        self.assertTrue(m["verified"])
        self.assertLessEqual(m["st"], ap); self.assertGreaterEqual(m["en"], ap)
        self.assertGreaterEqual(m["en"] - m["st"], 15.0)
        self.assertTrue(all(0 <= a < m["en"] - m["st"] for a, _, _ in m["ws"]))
        self.assertEqual(len(m["ws"]), len(m["caption"]))

    def test_no_speech_means_no_block(self):
        self.assertIsNone(B.plan_time_block([], 0.0, 40.0, 20.0))
        self.assertIsNone(B.plan_time_block(self._words([(1, 1.5)]), 0.0, 40.0, 20.0))

    def test_far_scene_not_joined(self):
        words = self._words([(30, 38), (60, 66)])          # 22 s silence -> different scene, not joined
        m = B.plan_time_block(words, 0.0, 34.0, 25.0)
        self.assertLess(m["en"], 45.0)


if __name__ == "__main__":
    unittest.main()
