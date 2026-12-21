import json
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from trickster.api_server import start_api_server


class LocalApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch("trickster.profiles.PROFILE_ROOT", Path(self.temp.name) / "Profiles")
        self.patch.start()
        self.token_patch = patch("trickster.api_server._token", return_value="test-secret-token")
        self.token_patch.start()
        self.server, self.token = start_api_server(0)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.token_patch.stop()
        self.patch.stop()
        self.temp.cleanup()

    def request(self, path, method="GET", body=None, token=None):
        headers = {}
        data = None
        if token:
            headers["Authorization"] = "Bearer " + token
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_api_requires_token(self):
        status, body = self.request("/health")
        self.assertEqual(status, 401)
        self.assertIn("Bearer token", body["error"])

    def test_async_task_queue_reports_completion(self):
        status, task = self.request("/tasks", "POST", {"action": "create_profile", "name": "Queued profile"}, self.token)
        self.assertEqual(status, 202)
        deadline = time.time() + 5
        while time.time() < deadline:
            status, current = self.request("/tasks/" + task["id"], token=self.token)
            if current["status"] in ("succeeded", "failed"):
                break
            time.sleep(0.02)
        self.assertEqual(current["status"], "succeeded")
        self.assertEqual(current["result"]["name"], "Queued profile")

    def test_fleet_device_inventory_endpoint(self):
        with patch("trickster.api_server.list_devices", return_value=[{"device_id": "local-1"}]):
            status, rows = self.request("/fleet/devices", token=self.token)
        self.assertEqual(status, 200)
        self.assertEqual(rows[0]["device_id"], "local-1")

    def test_android_emulator_discovery_endpoint(self):
        with patch("trickster.api_server.discover_emulators", return_value=([{"name": "Pixel_API"}], None)):
            status, result = self.request("/fleet/android/emulators", token=self.token)
        self.assertEqual(status, 200)
        self.assertEqual(result["devices"][0]["name"], "Pixel_API")
        self.assertIsNone(result["error"])

    def test_android_emulator_start_requires_valid_avd(self):
        with patch("trickster.api_server.start_emulator") as start:
            start.return_value.pid = 1234
            status, result = self.request("/fleet/android/emulators/start", "POST", {"name": "Pixel_API"}, self.token)
        self.assertEqual(status, 202)
        self.assertEqual(result["pid"], 1234)
        start.assert_called_once_with("Pixel_API")

    def test_delete_android_emulator_endpoint(self):
        with patch("trickster.api_server.delete_emulator") as delete:
            status, result = self.request("/fleet/android/emulators/delete", "POST",
                                         {"name": "Pixel_API"}, self.token)
        self.assertEqual(status, 200)
        self.assertEqual(result["deleted"], "Pixel_API")
        delete.assert_called_once_with("Pixel_API")

    def test_stop_android_emulator_endpoint(self):
        with patch("trickster.api_server.stop_emulator") as stop:
            status, result = self.request("/fleet/android/emulators/stop", "POST",
                                         {"serial": "emulator-5554"}, self.token)
        self.assertEqual(status, 200)
        self.assertEqual(result["stopped"], "emulator-5554")
        stop.assert_called_once_with("emulator-5554")

    def test_register_fleet_device(self):
        status, rows = self.request("/fleet/devices", "POST", {
            "device_id": "android-phone-1",
            "display_name": "Samsung test phone",
            "platform": "android",
            "device_class": "phone",
        }, self.token)
        self.assertEqual(status, 201)
        self.assertIn("android-phone-1", [row["device_id"] for row in rows])

    def test_remove_fleet_device(self):
        self.request("/fleet/devices", "POST", {
            "device_id": "android-phone-2",
            "display_name": "Android phone",
            "platform": "android",
            "device_class": "phone",
        }, self.token)
        status, rows = self.request("/fleet/devices/android-phone-2", "DELETE", token=self.token)
        self.assertEqual(status, 200)
        self.assertNotIn("android-phone-2", [row["device_id"] for row in rows])

    def test_reject_invalid_fleet_device(self):
        status, result = self.request("/fleet/devices", "POST", {
            "device_id": "bad-device",
            "display_name": "Unsupported",
            "platform": "ios",
            "device_class": "phone",
        }, self.token)
        self.assertEqual(status, 400)
        self.assertIn("Unsupported device platform", result["error"])

    def test_create_and_list_profile(self):
        status, created = self.request("/profiles", "POST", {"name": "API profile"}, self.token)
        self.assertEqual(status, 201)
        status, rows = self.request("/profiles", token=self.token)
        self.assertEqual(status, 200)
        self.assertEqual(rows[0]["id"], created["id"])
        self.assertEqual(rows[0]["name"], "API profile")


if __name__ == "__main__":
    unittest.main()


class ClipEngineBridgeTests(LocalApiTests):
    def test_v2_ping_list_and_logins(self):
        import sqlite3
        from trickster.profiles import create_profile, profile_path
        p = create_profile("Bridge one")
        d = profile_path(p["id"]) / "firefox-data"; d.mkdir(parents=True)
        con = sqlite3.connect(str(d / "cookies.sqlite"))
        con.execute("create table moz_cookies(host text, name text, expiry integer)")
        con.executemany("insert into moz_cookies values(?,?,?)", [(".google.com", "SID", int(time.time()) + 999),
                                                                   (".instagram.com", "sessionid", int(time.time()) - 9)])
        con.commit(); con.close()
        create_profile("Bridge two")
        st, body = self.request("/api/v2/ping", "POST", {}, self.token)
        self.assertEqual((st, body["error"]["code"], body["data"]["profiles"]), (200, 0, 2))
        st, body = self.request("/api/v2/profile-logins", "POST", {}, self.token)
        rows = {r["name"]: r for r in body["data"]["list"]}
        self.assertEqual(rows["Bridge one"]["logins"]["youtube"], "logged_in")
        self.assertEqual(rows["Bridge one"]["logins"]["instagram"], "logged_out")
        self.assertEqual(rows["Bridge two"]["logins"]["youtube"], "unknown")
        self.assertEqual(rows["Bridge one"]["no"], p["id"])

    def test_v2_errors(self):
        st, body = self.request("/api/v2/nope", "POST", {}, self.token)
        self.assertEqual(st, 404)
        st, body = self.request("/api/v2/profile-open", "POST", {"profile_id": "missing1"}, self.token)
        self.assertEqual(body["error"]["code"], 1404)
        st, body = self.request("/api/v2/profile-close", "POST", {"profile_id": "x"}, self.token)
        self.assertEqual(body["data"]["closed"], False)
        st, body = self.request("/api/v2/ping", "POST", {})
        self.assertEqual(st, 401)

    def test_v2_open_passes_the_page(self):
        from trickster.profiles import create_profile
        p = create_profile("Opener")
        seen = {}
        class Proc: pid = 42
        def fake(profile, *a, **k):
            seen.update(profile); return Proc()
        with patch("trickster.clip_bridge.open_firefox", fake):
            st, body = self.request("/api/v2/profile-open", "POST", {"profile_id": p["id"], "url": "https://accounts.google.com/x"}, self.token)
        self.assertEqual((body["error"]["code"], body["data"]["pid"], seen["start_url"]), (0, 42, "https://accounts.google.com/x"))
