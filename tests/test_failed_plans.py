"""Standalone checks for failed-plan upload, upload dedup, content dedup and stale queued runs.
Run: python3 tests/test_failed_plans.py   (no network, no Telegram, no Drive)."""
import os, sys, json, base64, time, tempfile, io, datetime, unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.environ["DATA_KEY"] = base64.b64encode(b"k" * 32).decode()
import common            # noqa: E402
import plan_queue as pq  # noqa: E402

TMP = tempfile.mkdtemp(prefix="fp_test_")
common.ROOT = TMP
pq.ROOT = TMP
os.makedirs(os.path.join(TMP, "data"), exist_ok=True)
pq.push_state = lambda: None

FAKE_ENV = {"FAILED_PLANS_BOT_TOKEN": "T", "FAILED_PLANS_CHAT_ID": "C", "FAILED_PLANS_TOPIC_TGEF": "9"}

def state():
    return common.load_enc("data/state.enc", {})

def set_state(st):
    common.save_enc("data/state.enc", st)

class FakeResp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False

class MultipartTests(unittest.TestCase):
    def test_builder(self):
        body, ct = pq.build_multipart({"chat_id": "C", "message_thread_id": "9", "caption": "hello"},
                                      "document", 'a"b.json', b'{"x":1}', "application/json")
        b = ct.split("boundary=")[1]
        self.assertTrue(ct.startswith("multipart/form-data; boundary="))
        self.assertIn(b'name="chat_id"\r\n\r\nC\r\n', body)
        self.assertIn(b'name="message_thread_id"\r\n\r\n9\r\n', body)
        self.assertIn(b'name="caption"\r\n\r\nhello\r\n', body)
        self.assertIn(b'filename="a_b.json"', body)
        self.assertIn(b'{"x":1}', body)
        self.assertTrue(body.endswith(f"--{b}--\r\n".encode()))

    def test_send_document_request(self):
        seen = {}
        def fake(req, timeout=0):
            seen["url_method"] = req.get_method(); seen["body"] = req.data; seen["ct"] = req.get_header("Content-type")
            seen["is_senddoc"] = req.full_url.endswith("/sendDocument")
            return FakeResp(json.dumps({"ok": True, "result": {"message_id": 1}}).encode())
        with mock.patch.dict(os.environ, FAKE_ENV), mock.patch("urllib.request.urlopen", fake):
            self.assertTrue(pq.upload_failed_plan("p1.json", '{"a":1}', "failed", "qa", 3))
        self.assertEqual(seen["url_method"], "POST"); self.assertTrue(seen["is_senddoc"])
        self.assertIn(b'name="message_thread_id"\r\n\r\n9', seen["body"])
        self.assertIn(b'filename="p1.json"', seen["body"])
        self.assertIn(b'{"a":1}', seen["body"])
        self.assertIn("IST", seen["body"].decode("utf-8", "ignore"))
        self.assertIn(b"reason: qa", seen["body"])

    def test_empty_bytes_uploads_txt(self):
        seen = {}
        def fake(req, timeout=0):
            seen["body"] = req.data
            return FakeResp(b'{"ok": true}')
        with mock.patch.dict(os.environ, FAKE_ENV), mock.patch("urllib.request.urlopen", fake):
            self.assertTrue(pq.upload_failed_plan("p2.json", None, "failed", "fetch", 1))
        self.assertIn(b'filename="p2_failed.txt"', seen["body"])

    def test_missing_env_no_crash(self):
        env = {k: "" for k in FAKE_ENV}
        with mock.patch.dict(os.environ, env), mock.patch("urllib.request.urlopen", side_effect=AssertionError("network")):
            self.assertFalse(pq.upload_failed_plan("p.json", "{}", "failed", "qa", 3))

    def test_network_error_returns_false(self):
        with mock.patch.dict(os.environ, FAKE_ENV), mock.patch("urllib.request.urlopen", side_effect=OSError("x")):
            self.assertFalse(pq.upload_failed_plan("p.json", "{}", "failed", "qa", 3))

class FpSentTests(unittest.TestCase):
    def test_upload_once_and_retry_only_upload(self):
        set_state({"plans": {}})
        calls = []
        results = [False, True, True]
        def fake_upload(name, raw, status, reason, attempts):
            calls.append((name, raw)); return results.pop(0)
        with mock.patch.dict(os.environ, FAKE_ENV), mock.patch.object(pq, "upload_failed_plan", fake_upload):
            pq.mark_final_failure("id1", "p1.json", '{"a":1}', "failed", "qa", 3)
            e = state()["plans"]["id1"]
            self.assertFalse(e.get("fp_sent", False)); self.assertTrue(e["fp_pending"])
            # next run: upload fails? first call already failed; sweep retries only upload
            pq.sweep_failed_uploads(None, [{"id": "id1", "name": "p1.json"}])
            e = state()["plans"]["id1"]
            self.assertTrue(e["fp_sent"]); self.assertFalse(e["fp_pending"])
            # later sweeps / repeated final failure: never uploaded again
            pq.sweep_failed_uploads(None, [])
            pq.mark_final_failure("id1", "p1.json", '{"a":1}', "failed", "qa", 3)
            pq.sweep_failed_uploads(None, [])
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0], "p1.json")

    def test_stuck_running_flipped_to_failed(self):
        set_state({"plans": {"s1": {"status": "running", "attempts": 3, "mt": "x"},
                             "s2": {"status": "running", "attempts": 1, "mt": "x"}}})
        with mock.patch.dict(os.environ, FAKE_ENV), mock.patch.object(pq, "upload_failed_plan", lambda *a: True):
            pq.sweep_failed_uploads(None, [{"id": "s1", "name": "s1.json"}])
        p = state()["plans"]
        self.assertEqual(p["s1"]["status"], "failed"); self.assertTrue(p["s1"]["fp_sent"])
        self.assertEqual(p["s2"]["status"], "running")

    def test_transient_retry_not_uploaded(self):
        set_state({"plans": {"r1": {"status": "retry", "attempts": 1, "reason": "auth"}}})
        with mock.patch.object(pq, "upload_failed_plan", side_effect=AssertionError("should not upload")):
            pq.sweep_failed_uploads(None, [])

class ContentDedupTests(unittest.TestCase):
    def test_same_name_and_hash_other_id(self):
        sha = pq.sha_of('{"m":1}')
        st = {"plans": {"old": {"status": "done", "name": "song.json", "sha256": sha},
                        "bad": {"status": "failed", "name": "bad.json", "sha256": pq.sha_of("zz")}}}
        self.assertTrue(pq.content_dup(st, {"id": "new", "name": "song.json"}, sha))
        self.assertTrue(pq.content_dup(st, {"id": "new2", "name": "bad.json"}, pq.sha_of("zz")))
        self.assertFalse(pq.content_dup(st, {"id": "old", "name": "song.json"}, sha))          # same id
        self.assertFalse(pq.content_dup(st, {"id": "new", "name": "other.json"}, sha))         # different name
        self.assertFalse(pq.content_dup(st, {"id": "new", "name": "song.json"}, pq.sha_of("q"))) # different bytes

    def test_non_final_entries_do_not_count(self):
        sha = pq.sha_of("a")
        for status in ("retry", "running", "skipped"):
            st = {"plans": {"o": {"status": status, "name": "n.json", "sha256": sha}}}
            self.assertFalse(pq.content_dup(st, {"id": "n", "name": "n.json"}, sha), status)

    def test_sha_stable_str_bytes(self):
        self.assertEqual(pq.sha_of("abc"), pq.sha_of(b"abc"))

class BusyRunTests(unittest.TestCase):
    def iso(self, age):
        return (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=age)).strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_stale_queued_ignored(self):
        self.assertFalse(pq.run_counts_busy({"id": 1, "created_at": self.iso(20 * 3600)}, "me", "queued"))
        self.assertFalse(pq.run_counts_busy({"id": 1, "created_at": self.iso(2 * 3600 + 60)}, "me", "queued"))

    def test_fresh_queued_busy(self):
        self.assertTrue(pq.run_counts_busy({"id": 1, "created_at": self.iso(600)}, "me", "queued"))

    def test_in_progress_always_busy(self):
        self.assertTrue(pq.run_counts_busy({"id": 1, "created_at": self.iso(20 * 3600)}, "me", "in_progress"))
        self.assertTrue(pq.run_counts_busy({"id": 1, "created_at": self.iso(20 * 3600)}, "me", "waiting"))

    def test_self_not_busy(self):
        self.assertFalse(pq.run_counts_busy({"id": 7, "created_at": self.iso(10)}, "7", "in_progress"))

    def test_unknown_age_busy(self):
        self.assertTrue(pq.run_counts_busy({"id": 1}, "me", "queued"))

if __name__ == "__main__":
    unittest.main(verbosity=2)

