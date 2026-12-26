import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from trickster import desktop, guard, profiles


class DesktopTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup); self.vault = {}
        for patch in (mock.patch.object(profiles, "PROFILE_ROOT", Path(folder.name) / "Profiles"),
                      mock.patch.object(desktop, "has_app_pin", lambda: False), mock.patch.object(desktop.CloudSync, "signed_in", lambda s: False),
                      mock.patch.object(desktop, "get_proxy_password", self.vault.get), mock.patch.object(desktop, "set_proxy_password", self.vault.__setitem__),
                      mock.patch.object(desktop, "delete_proxy_password", lambda key: self.vault.pop(key, None)), mock.patch.object(guard, "on_closed", None)):
            patch.start(); self.addCleanup(patch.stop)
        self.api = desktop.Api()

    def ok(self, action, /, **args):
        result = self.api.call(action, args); self.assertNotIn("error", result); return result["ok"]

    def connect(self, id, **changes):
        return self.api.call("set_connection", {"id": id, "type": "http", "host": "p.test", "port": "8080", "username": "", "password": "", "start_url": ""} | changes)

    def test_numbers_follow_the_account_then_this_computer(self):
        for name, cloud in (("Local", None), ("b", "b"), ("a", "a")):
            profile = profiles.create_profile(name)
            if cloud: profile["cloud_id"] = cloud; profiles.save_profile(profile)
        self.assertEqual([(p["number"], p["name"]) for p in self.ok("state")["profiles"]], [(1, "a"), (2, "b"), (3, "Local")])

    def test_proxy_password_goes_to_the_vault_only(self):
        id = self.ok("create", name="P")
        self.assertNotIn("error", self.connect(id, username="u", password="hunter2", start_url="example.com"))
        self.assertEqual(self.vault, {id: "hunter2"})
        self.assertNotIn("hunter2", (profiles.profile_path(id) / "profile.json").read_text())
        self.assertNotIn("hunter2", str(self.ok("state")))
        self.assertEqual(profiles.load_profile(id)["start_url"], "https://example.com")
        self.connect(id, host="", port="")
        self.assertEqual(self.vault, {}); self.assertIsNone(profiles.load_profile(id)["settings"]["proxy"])

    def test_bad_proxies_are_refused(self):
        id = self.ok("create", name="P")
        for bad in ({"port": "0"}, {"port": "x"}, {"host": "http://p.test"}, {"type": "socks5", "username": "u"}, {"password": "x"}, {"host": "", "port": "80"}):
            self.assertIn("error", self.connect(id, **bad), bad)
        self.assertIsNone(profiles.load_profile(id)["settings"]["proxy"])

    def test_open_close_and_limits(self):
        ids = [self.ok("create", name=f"P{i}") for i in range(12)]
        def process(_profile):
            item = mock.Mock(code=None); item.poll = lambda: item.code; return item
        with mock.patch.object(desktop, "open_firefox", side_effect=process), mock.patch.object(guard, "stop_process", lambda p: setattr(p, "code", 0)):
            self.assertIn("error", self.api.call("open", {"ids": ids}))
            self.ok("open", ids=ids[:2]); self.assertEqual(set(self.ok("pulse")["open"]), set(ids[:2]))
            self.assertIn("error", self.api.call("open", {"ids": ids[:1]}))
            self.assertIn("error", self.api.call("delete", {"id": ids[0]}))
            self.assertEqual(self.ok("close", ids=ids[:1]), 1); self.assertEqual(self.ok("pulse")["open"], [ids[1]])
            self.assertGreater(profiles.load_profile(ids[0])["last_opened"], 0)

    def test_nothing_works_while_locked(self):
        self.api._locked = True
        for name in ("state", "open", "connection", "api", "remove_pin"): self.assertEqual(self.api.call(name, {}), {"error": "Trickster is locked."})
        with mock.patch.object(desktop, "verify_app_pin", lambda pin: pin == "right"), mock.patch.object(desktop.time, "sleep"):
            self.assertIn("error", self.api.call("unlock", {"pin": "wrong"})); self.assertTrue(self.api._locked)
            self.ok("unlock", pin="right"); self.ok("state")

    def test_fleet_schedule_state_is_independent_of_android_sdk(self):
        devices = [{"device_id": "local-test", "status": "online"}]
        jobs = [{"id": "test-job", "enabled": True}]
        with mock.patch.object(desktop, "list_devices", return_value=devices), \
                mock.patch.object(desktop, "list_jobs", return_value=jobs), \
                mock.patch.object(desktop, "discover_emulators") as discover:
            self.assertEqual(self.ok("fleet_schedule_state"), {"devices": devices, "scrape_jobs": jobs})
            discover.assert_not_called()

    def test_fleet_uses_legacy_configuration_and_dedicated_controller(self):
        result = self.ok("fleet_config_read")
        self.assertEqual(set(json.loads(result["text"])), {"machine_index", "timezone", "operating_hour",
                         "api_url", "api_token", "profile_ids", "campaigns"})
        self.assertFalse(result["status"]["active"])
        with mock.patch.object(self.api._fleet_controller, "start", return_value=result) as start, \
                mock.patch.object(self.api._fleet_controller, "stop", return_value=result["status"]) as stop:
            self.assertEqual(self.ok("fleet_start", text=result["text"], expected_text=result["text"]), result)
            start.assert_called_once_with(result["text"], result["text"], self.api._ensure_fleet_api)
            self.assertEqual(self.ok("fleet_stop"), result["status"])
            stop.assert_called_once_with()

    def test_the_screen_is_one_self_contained_page(self):
        html = desktop.page()
        self.assertNotIn('src="', html); self.assertNotIn('href="', html)
        self.assertEqual((html.count("</script>"), html.count("</style>")), (1, 1))

    def test_only_listed_actions_can_be_called(self):
        for name in ("_start", "call", "__init__", "nothing"): self.assertIn("error", self.api.call(name, {}))

    def test_closing_waits_for_an_answer_when_profiles_are_open(self):
        with mock.patch.object(guard, "open_count", lambda: 2):
            self.assertFalse(self.api._closing()); self.assertEqual(self.ok("pulse")["events"], [{"kind": "confirm_close", "text": "2"}])
            self.api._leaving = True; self.assertTrue(self.api._closing())


if __name__ == "__main__":
    unittest.main()
