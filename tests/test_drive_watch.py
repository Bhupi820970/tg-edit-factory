"""Checks for the Drive watcher (backup for late GitHub schedules) and the busy check.
Run: python3 tests/test_drive_watch.py   (no network, no Telegram, no Drive)."""
import os, sys, json, base64, time, tempfile, io, datetime, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.environ["DATA_KEY"] = base64.b64encode(b"k" * 32).decode()
import common            # noqa: E402
import plan_queue as pq  # noqa: E402

TMP = tempfile.mkdtemp(prefix="dw_test_")
common.ROOT = TMP
pq.ROOT = TMP
os.makedirs(os.path.join(TMP, "data"), exist_ok=True)

def iso(age):
    return datetime.datetime.fromtimestamp(time.time() - age, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

class FakeResp(io.BytesIO):
    status = 204
    def __enter__(self): return self
    def __exit__(self, *a): return False

class Watcher(unittest.TestCase):
    def setUp(self):
        common.save_enc("data/state.enc", {"plans": {}})
        os.environ["GITHUB_REPOSITORY"] = "o/r"; os.environ["GH_TOKEN"] = "t"
        self.files = [{"id": "f1", "name": "plan_a.json", "mime": "application/json",
                       "mt": "2026-12-20T11:45:49.000Z", "ct": "2026-12-20T11:45:49.000Z"}]

    def tick(self, files, runs_by_status):
        calls = []
        def fake_urlopen(req, timeout=0):
            url = req.full_url
            if req.get_method() == "POST":
                calls.append(url); return FakeResp(b"")
            st = url.split("status=")[1].split("&")[0]
            return FakeResp(json.dumps({"workflow_runs": runs_by_status.get(st, [])}).encode())
        with mock.patch.object(pq, "list_drive", lambda: (None, files)), \
             mock.patch.object(pq.urllib.request, "urlopen", fake_urlopen):
            return pq.watch_tick(), calls

    def test_new_file_no_active_intake_dispatches(self):
        res, calls = self.tick(self.files, {})
        self.assertEqual(res, "dispatch"); self.assertEqual(len(calls), 1)
        self.assertIn("/workflows/intake.yml/dispatches", calls[0])

    def test_running_intake_blocks_dispatch(self):
        res, calls = self.tick(self.files, {"in_progress": [{"id": 5, "created_at": iso(60)}]})
        self.assertEqual(res, "active"); self.assertEqual(calls, [])

    def test_fresh_queued_intake_blocks_dispatch(self):
        res, calls = self.tick(self.files, {"queued": [{"id": 6, "created_at": iso(300)}]})
        self.assertEqual(res, "active"); self.assertEqual(calls, [])

    def test_stale_queued_zombie_does_not_block(self):
        res, calls = self.tick(self.files, {"queued": [{"id": 7, "created_at": iso(45 * 3600)}]})
        self.assertEqual(res, "dispatch"); self.assertEqual(len(calls), 1)

    def test_nothing_new_idle(self):
        common.save_enc("data/state.enc", {"plans": {"f1": {"mt": self.files[0]["mt"], "status": "done", "attempts": 1}}})
        res, calls = self.tick(self.files, {})
        self.assertEqual(res, "idle"); self.assertEqual(calls, [])

    def test_final_failed_not_retried(self):
        common.save_enc("data/state.enc", {"plans": {"f1": {"mt": self.files[0]["mt"], "status": "failed", "attempts": 3}}})
        res, calls = self.tick(self.files, {})
        self.assertEqual(res, "idle"); self.assertEqual(calls, [])

    def test_watcher_run_not_busy_for_intake(self):
        self.assertFalse(pq.is_worker_run({"path": ".github/workflows/drive-watch.yml"}))
        self.assertTrue(pq.is_worker_run({"path": ".github/workflows/intake.yml"}))
        self.assertTrue(pq.is_worker_run({}))

    def test_queued_zero_jobs_zombie_does_not_block(self):
        jobs = {"n": 0}
        class R(FakeResp): pass
        def fake_urlopen(req, timeout=0):
            return R(json.dumps({"total_count": jobs["n"], "jobs": []}).encode())
        with mock.patch.object(pq.urllib.request, "urlopen", fake_urlopen):
            self.assertFalse(pq.run_counts_busy({"id": 9, "created_at": iso(40 * 60)}, "me", "queued"))
            jobs["n"] = 1   # a real queued run that has jobs still counts as busy
            self.assertTrue(pq.run_counts_busy({"id": 9, "created_at": iso(40 * 60)}, "me", "queued"))
            jobs["n"] = 0   # brand-new run whose jobs are not created yet -> busy
            self.assertTrue(pq.run_counts_busy({"id": 9, "created_at": iso(60)}, "me", "queued"))

    def test_watch_chains_next_watcher(self):
        chained = []
        clock = [time.time()]
        with mock.patch.dict(os.environ, {"WATCH_CHAIN": "1"}),              mock.patch.object(pq, "watch_tick", lambda: "idle"),              mock.patch.object(pq, "dispatch_workflow", lambda wf: chained.append(wf) or 204),              mock.patch.object(pq.time, "time", lambda: clock[0]),              mock.patch.object(pq.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s)):
            pq.watch()
        self.assertEqual(chained, [pq.WATCH_WORKFLOW])

    def test_watch_loop_bounded(self):
        sleeps = []
        clock = [time.time()]
        def sl(s): sleeps.append(s); clock[0] += s
        with mock.patch.object(pq, "watch_tick", lambda: "idle"), \
             mock.patch.object(pq.time, "time", lambda: clock[0]), \
             mock.patch.object(pq.time, "sleep", sl):
            pq.watch()
        self.assertTrue(sleeps and all(s == 600 for s in sleeps))
        self.assertGreaterEqual(len(sleeps), 30)
        self.assertLessEqual(sum(sleeps), pq.WATCH_TOTAL_SEC)

if __name__ == "__main__":
    unittest.main(verbosity=1)
