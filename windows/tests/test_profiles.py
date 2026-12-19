import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from trickster.profiles import (
    create_profile, delete_profile, duplicate_profile, export_profile,
    import_profile, load_profile, list_profiles, save_profile,
)


class ProfileStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "Profiles"
        self.patch = patch("trickster.profiles.PROFILE_ROOT", self.root)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def test_create_and_load_profile(self):
        created = create_profile("Test profile", "test_profile")
        loaded = load_profile("test_profile")
        self.assertEqual(created["id"], loaded["id"])
        self.assertEqual(loaded["engine"], "gecko")
        self.assertEqual(loaded["schema_version"], 2)
        self.assertTrue((self.root / "test_profile" / "profile.json").is_file())

    def test_profile_ids_are_validated(self):
        with self.assertRaises(ValueError):
            create_profile("Invalid", "../escape")

    def test_list_profiles(self):
        create_profile("Zulu", "zulu")
        create_profile("Alpha", "alpha")
        self.assertEqual([p["name"] for p in list_profiles()], ["Alpha", "Zulu"])

    def test_duplicate_gets_new_id_and_separate_storage(self):
        original = create_profile("Original", "original")
        copy = duplicate_profile("original")
        self.assertNotEqual(original["id"], copy["id"])
        self.assertEqual(copy["name"], "Original copy")
        self.assertEqual(copy["settings"], original["settings"])
        self.assertFalse((self.root / copy["id"] / "firefox-data").exists())

    def test_export_and_import_create_new_identity(self):
        original = create_profile("Export me", "export_me")
        target = Path(self.temp.name) / "profile.json"
        export_profile("export_me", target)
        imported = import_profile(target, "Imported")
        self.assertNotEqual(imported["id"], original["id"])
        self.assertEqual(imported["name"], "Imported")
        self.assertEqual(imported["engine"], "gecko")

    def test_delete_removes_profile_data(self):
        create_profile("Delete me", "delete_me")
        delete_profile("delete_me")
        self.assertFalse((self.root / "delete_me").exists())

    def test_import_can_preserve_profile_id_for_cross_platform_transfer(self):
        profile = create_profile("Portable identity", "portable_identity")
        profile["platform_fingerprints"] = {
            "windows": {"settings": {"device_model": "Windows desktop"}, "fingerprint": {"canvas_seed": 1}},
            "android": {"settings": {"device_model": "Android phone"}, "fingerprint": {"canvas_seed": 2}},
        }
        save_profile(profile)
        exported = Path(self.temp.name) / "portable.json"
        export_profile(profile["id"], exported)
        delete_profile(profile["id"])
        restored = import_profile(exported, preserve_id=True)
        self.assertEqual(restored["id"], "portable_identity")
        self.assertEqual(restored["platform_fingerprints"]["android"]["settings"]["device_model"], "Android phone")

    def test_import_rejects_unsupported_schema(self):
        target = Path(self.temp.name) / "bad.json"
        target.write_text(json.dumps({"schema_version": 1, "id": "bad", "name": "Bad", "engine": "gecko"}))
        with self.assertRaises(ValueError):
            import_profile(target)


    def test_import_migrates_trickster2_fingerprint_without_losing_source(self):
        legacy = {
            "profile_id": "windows_desktop_nvidia",
            "name": "Old NVIDIA profile",
            "platform": "Win32",
            "user_agent": "Mozilla/5.0 Chrome/128",
            "viewport": {"width": 1920, "height": 1080},
            "locale": "en-AU",
            "timezone_id": "Australia/Melbourne",
            "hardware_concurrency": 12,
            "device_memory": 16,
            "canvas_seed": 918273,
            "webgl_vendor": "Google Inc. (NVIDIA)",
            "webgl_renderer": "ANGLE (NVIDIA, RTX 3070)",
            "fonts": ["Arial", "Segoe UI"],
            "unknown_t2_setting": {"keep": True},
        }
        target = Path(self.temp.name) / "trickster2.json"
        target.write_text(json.dumps(legacy), encoding="utf-8")
        imported = import_profile(target)
        windows = imported["platform_fingerprints"]["windows"]
        self.assertEqual(windows["settings"]["screen"]["width"], 1920)
        self.assertEqual(windows["settings"]["hardware"]["hardware_concurrency"], 12)
        self.assertEqual(windows["fingerprint"]["webgl_renderer"], "ANGLE (NVIDIA, RTX 3070)")
        self.assertIsNone(imported["settings"]["user_agent"])
        self.assertEqual(imported["legacy_trickster2"]["unknown_t2_setting"], {"keep": True})

if __name__ == "__main__":
    unittest.main()
