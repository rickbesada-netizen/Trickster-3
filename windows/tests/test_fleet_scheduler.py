import datetime as dt
import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from trickster.fleet_scheduler import (
    DEFAULT_CONFIG, FleetController, LocalApiClient, MACHINE_WEIGHTS, operating_window,
    profile_partition, validate_config,
)


class FleetSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "fleet-config.json"
        self.now = dt.datetime(2026, 12, 26, 7, 30, tzinfo=dt.timezone.utc)  # Melbourne 18:30, all four passes due

    def test_exact_legacy_partition_and_small_fleets(self):
        for n in (1, 13, 99, 1000, 1001):
            ids = [str(i) for i in range(n)]
            partitions = [profile_partition(ids, i) for i in range(13)]
            self.assertEqual(sum(partitions, []), ids)
            if n == 1000:
                self.assertEqual(tuple(map(len, partitions)), MACHINE_WEIGHTS)

    def test_operating_window_crosses_midnight_and_dst(self):
        local = dt.datetime.fromisoformat("2026-12-26T01:15:00+11:00")
        start, end = operating_window(local, "Australia/Melbourne", 22)
        self.assertEqual(start, dt.datetime.fromisoformat("2026-12-25T11:00:00+00:00"))
        self.assertEqual(end - start, dt.timedelta(hours=8))
        dst_now = dt.datetime.fromisoformat("2026-10-04T03:15:00+11:00")
        start, end = operating_window(dst_now, "Australia/Melbourne", 22)
        self.assertEqual(end - start, dt.timedelta(hours=8))
        before = dt.datetime.fromisoformat("2026-12-26T09:00:00+11:00")
        start, _ = operating_window(before, "Australia/Melbourne", 11)
        self.assertGreater(start, before)
        after = dt.datetime.fromisoformat("2026-12-26T20:00:00+11:00")
        start, _ = operating_window(after, "Australia/Melbourne", 11)
        self.assertEqual(start, dt.datetime.fromisoformat("2026-12-27T00:00:00+00:00"))

    def test_fields_and_validation(self):
        config = validate_config(DEFAULT_CONFIG)
        self.assertEqual(set(config), {"machine_index", "timezone", "operating_hour", "api_url", "api_token", "profile_ids", "campaigns"})
        for change in ({"machine_index": 13}, {"operating_hour": 24}, {"timezone": "No/SuchZone"},
                       {"profile_ids": ["1", 1]}, {"api_url": "http://example.com:8765"},
                       {"campaigns": [{"id": "old", "clips": []}]},
                       {"campaigns": [{"id": "external", "kind": "local_endpoint", "url": "http://example.com:80/"}]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate_config({**config, **change})
        self.assertEqual(validate_config({**config, "api_url": "http://localhost:53200"})["api_url"], "http://127.0.0.1:53200")

    def test_save_redacts_tokens_and_rejects_stale_editor(self):
        fleet = FleetController(self.path)
        current = fleet.read()
        config = json.loads(current["text"]); config["api_token"] = "private-test-token"
        config["machine_index"] = 2
        saved = fleet.save(json.dumps(config), current["text"])
        self.assertNotIn("private-test-token", self.path.read_text())
        self.assertEqual(json.loads(saved["text"])["api_token"], "")
        self.assertEqual(json.loads(saved["text"])["machine_index"], 2)
        with self.assertRaisesRegex(ValueError, "changed"):
            fleet.save(current["text"], current["text"])

    def test_four_passes_real_local_api_and_restart_ledger(self):
        calls = []
        profile = {"id": "p1", "schema_version": 2, "engine": "gecko", "name": "QA test",
                   "settings": {}, "fingerprint": {}, "privacy": {"block_trackers": True,
                    "block_third_party_cookies": True, "block_mixed_content": True}}
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args): pass
            def do_GET(self):
                calls.append((self.path, self.headers.get("Authorization")))
                if self.path == "/test":
                    data = {"staging": "ready"}
                elif self.headers.get("Authorization") != "Bearer test-token":
                    self.send_error(401); return
                elif self.path == "/health":
                    data = {"ok": True, "service": "Trickster 3 local API"}
                elif self.path == "/profiles":
                    data = [{"id": "p1"}]
                elif self.path == "/profiles/p1":
                    data = profile
                else:
                    self.send_error(404); return
                body = json.dumps(data).encode()
                self.send_response(200); self.send_header("Content-Length", str(len(body)))
                self.end_headers(); self.wfile.write(body)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True); worker.start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_address[1]}"
        fleet = FleetController(self.path, now=lambda: self.now)
        self.addCleanup(lambda: fleet.stop(wait=True))
        original = fleet.read()
        config = json.loads(original["text"])
        config.update(api_url=base, campaigns=[{"id":"integrity","kind":"profile_integrity"},
            {"id":"privacy","kind":"privacy_regression"},
            {"id":"local","kind":"local_endpoint","url":base+"/test","expected_text":"ready"}])
        result = fleet.start(json.dumps(config), original["text"], lambda url: "test-token")
        self.assertTrue(result["status"]["active"])
        with self.assertRaisesRegex(ValueError, "Stop the fleet"):
            fleet.save(result["text"], result["text"])
        deadline = time.monotonic() + 6
        while fleet.status()["completed"] < 12 and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(fleet.status()["completed"], 12)
        self.assertEqual(fleet.status()["pass_number"], 4)
        self.assertEqual(fleet.status()["failed"], 0)
        fleet.stop(wait=True)
        self.assertFalse(fleet.status()["active"])
        self.assertEqual(sum(path == "/profiles/p1" for path, _ in calls), 8)
        self.assertEqual(sum(path == "/test" for path, _ in calls), 4)
        self.assertTrue(all(token is None for path, token in calls if path == "/test"))
        current = fleet.read()
        fleet.start(current["text"], current["text"], lambda url: "test-token")
        deadline = time.monotonic() + 2
        while fleet.status()["phase"] != "idle" and time.monotonic() < deadline:
            time.sleep(.01)
        fleet.stop(wait=True)
        self.assertEqual(fleet.status()["completed"], 12)
        self.assertEqual(sum(path == "/profiles/p1" for path, _ in calls), 8)
        self.assertEqual(sum(path == "/test" for path, _ in calls), 4)

    def test_missing_assigned_profile_prevents_start(self):
        class Client:
            def __init__(self, *_): pass
            def inventory(self): return ["other"]
        fleet = FleetController(self.path, client_factory=Client)
        initial = fleet.read()
        config = json.loads(initial["text"])
        config["profile_ids"] = ["missing"]
        with self.assertRaisesRegex(ValueError, "absent"):
            fleet.start(json.dumps(config), initial["text"], lambda _: "token")
        self.assertFalse(fleet.status()["active"])

    def test_second_window_cannot_start_or_edit_active_fleet(self):
        class Client:
            def __init__(self, *_): pass
            def inventory(self): return ["p1"]
        before_window = dt.datetime(2026, 12, 25, 22, tzinfo=dt.timezone.utc)
        first = FleetController(self.path, now=lambda: before_window, client_factory=Client)
        second = FleetController(self.path, now=lambda: before_window, client_factory=Client)
        self.addCleanup(lambda: first.stop(wait=True))
        data = first.read()
        first.start(data["text"], data["text"], lambda _: "token")
        current = second.read()
        with self.assertRaisesRegex(ValueError, "Another Trickster window"):
            second.start(current["text"], current["text"], lambda _: "token")
        with self.assertRaisesRegex(ValueError, "Another Trickster window"):
            second.save(current["text"], current["text"])
        first.stop(wait=True)
        second.save(current["text"], current["text"])

    def test_stop_prevents_future_work(self):
        entered, release = threading.Event(), threading.Event()
        called = []
        class Client:
            def __init__(self, *_): pass
            def inventory(self): return ["p1", "p2", "p3", "p4"]
            def check(self, pid, job):
                called.append(pid); entered.set(); release.wait(2)
        fleet = FleetController(self.path, now=lambda: self.now, client_factory=Client)
        self.addCleanup(lambda: fleet.stop(wait=True))
        current = fleet.read()
        fleet.start(current["text"], current["text"], lambda _: "token")
        self.assertTrue(entered.wait(2))
        fleet.stop(); release.set(); fleet.stop(wait=True)
        self.assertFalse(fleet.status()["active"])
        self.assertLessEqual(len(called), 3)
        self.assertNotIn("p4", called)


if __name__ == "__main__":
    unittest.main()
