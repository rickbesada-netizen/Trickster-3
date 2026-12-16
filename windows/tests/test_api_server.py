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

    def test_create_and_list_profile(self):
        status, created = self.request("/profiles", "POST", {"name": "API profile"}, self.token)
        self.assertEqual(status, 201)
        status, rows = self.request("/profiles", token=self.token)
        self.assertEqual(status, 200)
        self.assertEqual(rows[0]["id"], created["id"])
        self.assertEqual(rows[0]["name"], "API profile")


if __name__ == "__main__":
    unittest.main()
