import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from trickster.cloud_sync import CloudSync
from trickster.profiles import PROFILE_ROOT, delete_profile, load_profile


class CloudProfileImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "Profiles"
        self.p1 = patch("trickster.profiles.PROFILE_ROOT", self.root)
        self.p2 = patch("trickster.cloud_sync.PROFILE_ROOT", self.root)
        self.p1.start(); self.p2.start()
        self.client = CloudSync()
        self.rows = [{
            "profile_id": "Client Alpha",
            "config": {"group": "Clients", "client": "A. Example", "start_url": "https://example.com"},
            "proxy": None,
        }]
        self.get_patch = patch.object(self.client, "_get", side_effect=lambda key: "test-org" if key == "org" else None)
        self.call_patch = patch.object(self.client, "_call", side_effect=lambda path: self.rows)
        self.get_patch.start(); self.call_patch.start()

    def tearDown(self):
        self.get_patch.stop(); self.call_patch.stop()
        self.p1.stop(); self.p2.stop(); self.temp.cleanup()

    def test_import_is_idempotent_and_updates_when_remote_changes(self):
        first = self.client.sync_profiles()
        self.assertEqual((first["added"], first["updated"], first["total"]), (1, 0, 1))
        identifier = self.client._local_id("test-org", "Client Alpha")
        profile = load_profile(identifier)
        self.assertEqual(profile["group"], "Clients")
        self.assertEqual(profile["client"], "A. Example")
        second = self.client.sync_profiles()
        self.assertEqual((second["added"], second["updated"]), (0, 0))
        self.rows[0]["config"]["group"] = "VIP"
        third = self.client.sync_profiles()
        self.assertEqual((third["added"], third["updated"]), (0, 1))
        self.assertEqual(load_profile(identifier)["group"], "VIP")

    def test_locally_removed_cloud_profile_stays_removed(self):
        self.client.sync_profiles()
        identifier = self.client._local_id("test-org", "Client Alpha")
        self.client.forget(identifier)
        delete_profile(identifier)
        result = self.client.sync_profiles()
        self.assertEqual(result["added"], 0)
        self.assertFalse((self.root / identifier).exists())

    def test_proxy_parser_supports_gecko_protocols_and_rejects_unknown(self):
        socks4 = self.client._proxy({"server": "socks4://proxy.example:1080"})
        self.assertEqual(socks4["type"], "socks4")
        proxy = self.client._proxy({"server": "socks5://proxy.example:1080"})
        self.assertEqual(proxy["type"], "socks5")
        self.assertEqual(proxy["host"], "proxy.example")
        self.assertEqual(proxy["port"], 1080)
        with self.assertRaisesRegex(Exception, "Unsupported proxy protocol"):
            self.client._proxy({"server": "wireguard://proxy.example:1080"})


    def test_native_portable_profile_keeps_every_platform_fingerprint_and_strips_local_secrets(self):
        profile = {
            "schema_version": 2, "engine": "gecko", "id": "cross_device_01",
            "name": "Cross device", "settings": {"proxy": {"host": "proxy", "password_ref": "windows-vault"}},
            "fingerprint": {"device_preset_id": "desktop"},
            "platform_fingerprints": {
                "windows": {"fingerprint": {"device_preset_id": "win-gpu-1"}},
                "macos": {"fingerprint": {"device_preset_id": "mac-gpu-1"}},
                "android": {"fingerprint": {"device_preset_id": "pixel-1"},
                            "settings": {"proxy": {"password_ref": "android-keystore"}}},
                "ios": {"fingerprint": {"device_preset_id": "iphone-1"}},
            },
        }
        portable = self.client._portable_profile(profile)
        self.assertEqual(set(portable["platform_fingerprints"]), {"windows", "macos", "android", "ios"})
        self.assertEqual(portable["platform_fingerprints"]["android"]["fingerprint"]["device_preset_id"], "pixel-1")
        self.assertNotIn("password_ref", portable["settings"]["proxy"])
        self.assertNotIn("password_ref", portable["platform_fingerprints"]["android"]["settings"]["proxy"])
        self.assertIn("password_ref", profile["settings"]["proxy"])

    def test_native_content_hash_is_stable_for_key_order(self):
        a = {"name": "Profile", "settings": {"locale": "en-AU", "timezone_id": "Australia/Melbourne"}}
        b = {"settings": {"timezone_id": "Australia/Melbourne", "locale": "en-AU"}, "name": "Profile"}
        self.assertEqual(self.client._content_hash(a), self.client._content_hash(b))


if __name__ == "__main__":
    unittest.main()
