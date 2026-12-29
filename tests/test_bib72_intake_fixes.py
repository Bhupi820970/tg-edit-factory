"""Intake failure fixes of Dec 21: label-only language rejects, clear no-English-source code, Drive re-connect,
25 s minimum by same-scene extension, single-line fallback for a wrong end line, plan-line-absent code.
Run: python3 tests/test_bib72_intake_fixes.py   (no network, no Telegram, no Drive)."""
import os, sys, json, base64, tempfile, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "userbot"))
os.environ.setdefault("DATA_KEY", base64.b64encode(b"k" * 32).decode())
import common            # noqa: E402
import plan_queue as pq  # noqa: E402
import build2 as B       # noqa: E402


class FetchPick(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import fetch
        except ImportError as e:      # telethon missing on this machine
            raise unittest.SkipTest(str(e))
        fetch.log = lambda *a, **k: None
        cls.F = fetch

    def _pool(self, lines, plan, ep):
        F = self.F

        class R:
            message = ""; entities = []; buttons = None
        orig = F._result_links
        F._result_links = lambda m: lines
        try:
            return F._parse_candidates(R(), plan, ep, False)
        finally:
            F._result_links = orig

    def test_language_label_does_not_block_click(self):
        plan = {"title": "River Title", "content_type": "anime", "season": 1, "episodes": [12]}
        lines = [("[367.75 MB] | 1080p | \u2022 S01E12 \u2022 River Title S01E12 Hindi Jap", ("cb", (1, 0)))]
        pool, cands, fallback, links, rej = self._pool(lines, plan, 12)
        self.assertEqual(len(pool), 1, rej)            # was dropped as "hin" without a click
        self.assertIn(("hin_late", "1080p"), rej)

    def test_language_label_tried_last(self):
        plan = {"title": "River Title", "content_type": "anime", "season": 1, "episodes": [12]}
        lines = [("[367.75 MB] | 1080p | S01E12 River Title S01E12 Hindi", ("cb", (1, 0))),
                 ("[350.36 MB] | 1080p | S01E12 River Title S01E12 WEB DL", ("cb", (2, 0))),
                 ("[142.83 MB] | 720p | S01E12 River Title S01E12", ("cb", (3, 0)))]
        pool = self._pool(lines, plan, 12)[0]
        self.assertEqual([p[2][1][0] for p in pool], [2, 1])   # clean one first, Hindi-label next, 720p never

    def test_fail_codes(self):
        self.assertEqual(self.F.fail_code(0), "E:nomedia")
        self.assertEqual(self.F.fail_code(3), "E:noengsrc")


class _Req:
    def __init__(self, fn): self.fn = fn
    def execute(self): return self.fn()


class _Files:
    def __init__(self, owner): self.o = owner
    def get_media(self, **k): return _Req(self.o.read)
    def export(self, **k): return _Req(self.o.read)


class FakeDrive:
    def __init__(self, dead):
        self.dead = dead; self.calls = 0
    def files(self): return _Files(self)
    def read(self):
        self.calls += 1
        if self.dead: raise OSError("[SSL: UNEXPECTED_EOF_WHILE_READING] unexpected eof while reading")
        return b'{"title": "x"}'


class DriveRead(unittest.TestCase):
    F = {"id": "1", "mime": "application/json", "name": "plan_x.json"}

    def test_fresh_client_after_dead_connection(self):
        stale = FakeDrive(dead=True); fresh = FakeDrive(dead=False)
        raw, d, err = pq.read_plan_text(stale, self.F, sleep=lambda s: None, new_service=lambda: fresh)
        self.assertEqual(raw, '{"title": "x"}'); self.assertIs(d, fresh); self.assertIsNone(err)
        self.assertEqual(stale.calls, 1)

    def test_gives_up_after_tries(self):
        made = []
        def new():
            made.append(1); return FakeDrive(dead=True)
        raw, d, err = pq.read_plan_text(FakeDrive(dead=True), self.F, tries=3, sleep=lambda s: None, new_service=new)
        self.assertIsNone(raw); self.assertIsNotNone(err); self.assertEqual(len(made), 3)


class QueueCodes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="q72_")
        self.p = [mock.patch.object(pq, "ROOT", self.tmp), mock.patch.object(pq, "cleanup", lambda: None)]
        for x in self.p: x.start()

    def tearDown(self):
        for x in self.p: x.stop()

    def test_messages_exist(self):
        for c in ("noengsrc", "dlgplan", "short"):
            self.assertIn(c, pq.WHY_MSG)

    def test_noengsrc_reported(self):
        def step(script, env, n):
            pq.LAST_E = "noengsrc"; return 1, False, False
        with mock.patch.object(pq, "step", step):
            ok, why, auth, cap = pq.process({"title": "t"}, None, 1)
        self.assertFalse(ok); self.assertEqual(why, "noengsrc")

    def _run_with_render_code(self, code):
        calls = []
        def step(script, env, n):
            calls.append(script)
            if script.endswith("fetch.py"):
                open(os.path.join(self.tmp, "render_blob.txt"), "w").write("b"); return 0, False, False
            open(os.path.join(self.tmp, "fail_code.txt"), "w").write(code); return 1, False, False
        with mock.patch.object(pq, "step", step):
            res = pq.process({"title": "t"}, None, 1)
        return res, calls

    def test_plan_line_absent_not_retried_with_other_files(self):
        (ok, why, _a, _c), calls = self._run_with_render_code("dlgplan")
        self.assertEqual(why, "dlgplan"); self.assertEqual(len(calls), 2)

    def test_short_not_retried(self):
        (ok, why, _a, _c), calls = self._run_with_render_code("short")
        self.assertEqual(why, "short"); self.assertEqual(len(calls), 2)

    def test_dlg_still_retried(self):
        (ok, why, _a, _c), calls = self._run_with_render_code("dlg")
        self.assertEqual(why, "dlg"); self.assertEqual(len(calls), 2 * (pq.MAX_FILE_RETRIES + 1))

    def test_render_maps_new_codes(self):
        r = open(os.path.join(ROOT, "scripts", "render.py")).read()
        i_plan, i_short, i_dlg = r.index('"dlgplan" if'), r.index('"short" if'), r.index('"dlg" if')
        self.assertTrue(i_plan < i_dlg and i_short < i_dlg)


def _cues(spec):
    return [(a, b, t) for a, b, t in spec]


class Extend(unittest.TestCase):
    # block = source 100.0-110.0 (last word at 108.5, hold 1.5)
    def test_forward_same_scene(self):
        L = _cues([(101, 104, "First planned line."), (105, 108.5, "Second planned line."),
                   (109.5, 112, "Next line in the scene."), (113, 116, "And the reply."), (117, 120, "Another reply."),
                   (130, 133, "A different scene much later.")])
        st, en, g = B.extend_window(L, 100.0, 110.0, 8.0, hold=1.5, lead=0.7, gap_max=3.5)
        self.assertEqual(st, 100.0); self.assertAlmostEqual(en, 121.5); self.assertGreaterEqual(g, 8.0)

    def test_stops_at_scene_gap_then_goes_back(self):
        L = _cues([(60, 63, "Old scene."), (88, 91.5, "Earlier line."), (92.5, 95.5, "Line right before."),
                   (96, 99.5, "Just before the block."), (101, 108.5, "Planned line."), (125, 128, "Far later.")])
        st, en, g = B.extend_window(L, 100.0, 110.0, 12.0, hold=1.5, lead=0.7, gap_max=3.5)
        self.assertEqual(en, 110.0)                  # 125 s is a new scene: never jumped to
        self.assertAlmostEqual(st, 87.3)             # 96 / 92.5 / 88 are continuous lines before it, 60 is not
        self.assertAlmostEqual(g, 12.7)

    def test_gap_from_block_start_breaks_backward(self):
        L = _cues([(80, 83, "Old scene."), (101, 108.5, "Planned line.")])
        self.assertEqual(B.extend_window(L, 100.0, 110.0, 10.0, hold=1.5, lead=0.7, gap_max=3.5)[2], 0)

    def test_busy_and_max_len(self):
        L = _cues([(101, 108.5, "Planned."), (109.5, 112, "Next."), (113, 116, "Reply.")])
        st, en, g = B.extend_window(L, 100.0, 110.0, 10.0, busy=[(112.5, 130)], hold=1.5, lead=0.7, gap_max=3.5)
        self.assertEqual(en, 110.0)                 # the next line would run into another clip
        st, en, g = B.extend_window(L, 100.0, 110.0, 10.0, hold=1.5, lead=0.7, gap_max=3.5, max_len=14.0)
        self.assertAlmostEqual(en, 113.5)

    def test_sound_and_credit_cues_ignored(self):
        L = _cues([(101, 108.5, "Planned."), (109, 111, "[music playing]"), (110, 114, "\u266a la la \u266a")])
        self.assertEqual(B.extend_window(L, 100.0, 110.0, 10.0, hold=1.5, lead=0.7, gap_max=3.5)[2], 0)

    def test_offset_shifts_cues(self):
        L = _cues([(101, 108.5, "Planned."), (111.5, 114, "Next.")])
        st, en, g = B.extend_window(L, 100.0, 110.0, 5.0, hold=1.5, lead=0.7, gap_max=3.5, offset=-2.0)
        self.assertAlmostEqual(en, 113.5)


class PlanLines(unittest.TestCase):
    L = [(float(i * 4), float(i * 4 + 3), f"Filler line number {i} about the weather today.") for i in range(60)] + \
        [(300.0, 303.0, "When it rains you have to deal with the mud too.")]

    def test_absent(self):
        self.assertTrue(B.lines_absent(self.L, ["I am going to find the man and finish this tonight.", "Nobody leaves this town alive."]))

    def test_present(self):
        self.assertFalse(B.lines_absent(self.L, ["When it rains, you have to deal with the mud too.", "Not in this film at all, never."]))

    def test_too_few_cues_never_absent(self):
        self.assertFalse(B.lines_absent(self.L[:10], ["Anything at all that is not there."]))

    def test_single_line_variants(self):
        s = {"order": 1, "dialogue_start_text": "Line one here.", "dialogue_end_text": "Line two there."}
        v = B.single_line_variants(s)
        self.assertEqual([x["_single"] for x in v], ["start", "end"])
        self.assertEqual(v[0]["dialogue_end_text"], "Line one here.")
        self.assertEqual(v[1]["dialogue_start_text"], "Line two there.")
        self.assertEqual(B.single_line_variants(v[0]), [])
        self.assertEqual(B.single_line_variants(dict(s, dialogue_end_text="Line one here.")), [])

    def test_build_wiring(self):
        src = open(os.path.join(ROOT, "scripts", "build2.py")).read()
        b = src[src.index("def build(srcs"):src.index("def exact_cuts_of")]
        self.assertIn("_scene_q[_si:_si] = _alt", b)
        self.assertIn('raise RuntimeError("planned dialogue not in subtitles")', b)
        self.assertIn('raise RuntimeError("edit too short")', b)
        self.assertLess(b.index("extend_window(L_e"), b.index("total = t_"))
        self.assertLess(b.index('raise RuntimeError("edit too short")'), b.index("def put_audio"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
