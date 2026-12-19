import tempfile
import unittest
import sys
from pathlib import Path
from unittest.mock import patch

from trickster.fingerprints import apply_random_device_preset, apply_device_preset, available_locales, available_presets, load_catalogue, save_named_preset, load_saved_presets, delete_named_preset
from trickster.profiles import create_profile, duplicate_profile, save_profile


class FingerprintCatalogueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch("trickster.profiles.PROFILE_ROOT", Path(self.temp.name) / "Profiles")
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def test_trickster2_device_catalogue_is_available(self):
        self.assertGreaterEqual(len(available_presets("windows", "desktop")), 40)
        self.assertGreaterEqual(len(available_presets("macos", "laptop")), 10)
        self.assertEqual(len(available_presets("android", "phone")), 20)
        self.assertEqual(len(available_presets("android", "tablet")), 5)
        self.assertGreaterEqual(len(available_locales()), 30)
        self.assertEqual(set(load_catalogue()["templates"]), {"windows_desktop_nvidia", "windows_laptop_intel", "macos_desktop"})

    def test_random_configuration_selects_a_valid_device_and_locale(self):
        # Each desktop CI runner must exercise its own native Gecko platform.
        # Windows presets intentionally cannot be applied by the macOS build.
        platform = {"win32": "windows", "darwin": "macos"}.get(sys.platform)
        if platform is None:
            self.skipTest("Random desktop presets require a supported native Gecko platform.")
        profile = create_profile("Random test", "random_test")
        choice = apply_random_device_preset(profile, platform)
        self.assertIn(choice["device_class"], ("desktop", "laptop"))
        self.assertTrue(any(x["label"] == choice["preset_label"] for x in available_presets(platform, choice["device_class"])))
        self.assertTrue(any(x["label"] == choice["locale_label"] for x in available_locales()))
        self.assertEqual(profile["platform_fingerprints"][platform]["settings"]["device_model"], choice["preset_label"])

    def test_random_android_configuration_chooses_phone_or_tablet(self):
        profile = create_profile("Random Android test", "random_android_test")
        choice = apply_random_device_preset(profile, "android")
        self.assertIn(choice["device_class"], ("phone", "tablet"))
        self.assertTrue(any(
            item["label"] == choice["preset_label"]
            for item in available_presets("android", choice["device_class"])
        ))
        self.assertTrue(any(item["label"] == choice["locale_label"] for item in available_locales()))
        android = profile["platform_fingerprints"]["android"]
        self.assertEqual(android["settings"]["device_platform"], "android")
        self.assertEqual(android["settings"]["screen"]["touch"], True)
        self.assertEqual(android["settings"]["screen"]["mobile"], choice["device_class"] == "phone")

    def test_ios_catalogue_is_reference_only_for_gecko(self):
        self.assertEqual(available_presets("ios", "phone"), [])
        self.assertEqual(available_presets("ios", "tablet"), [])

    def test_android_preset_creates_distinct_profile_fingerprint(self):
        profile = create_profile("Android test", "android_test")
        apply_device_preset(profile, "android", "phone", "Samsung Galaxy S24 Ultra", "Melbourne, AU")
        android = profile["platform_fingerprints"]["android"]
        self.assertEqual(android["settings"]["device_model"], "Samsung Galaxy S24 Ultra")
        self.assertEqual(android["settings"]["screen"]["width"], 412)
        self.assertEqual(android["settings"]["hardware"]["hardware_concurrency"], 8)
        self.assertEqual(android["settings"]["locale"], "en-AU")
        self.assertIsNone(android["settings"]["user_agent"])
        self.assertEqual(android["fingerprint"]["device_platform"], "android")
        self.assertEqual(android["fingerprint"]["canvas_mode"], "native")
        self.assertNotIn("device_model", profile["settings"])
        self.assertNotIn("device_platform", profile["fingerprint"])

    @unittest.skipUnless(sys.platform == "win32", "Windows runtime preset is tested on Windows CI")
    def test_same_profile_keeps_independent_windows_and_android_fingerprints(self):
        profile = create_profile("Cross-platform", "cross_platform")
        apply_device_preset(profile, "android", "phone", "Samsung Galaxy S24 Ultra", "Melbourne, AU")
        profile["platform_fingerprints"]["android"]["fingerprint"]["webrtc_policy"] = "disable"
        apply_device_preset(profile, "windows", "desktop", "NVIDIA GeForce RTX 3070", "Sydney, AU")
        android = profile["platform_fingerprints"]["android"]
        windows = profile["platform_fingerprints"]["windows"]
        self.assertEqual(android["settings"]["device_model"], "Samsung Galaxy S24 Ultra")
        self.assertEqual(windows["settings"]["device_model"], "NVIDIA GeForce RTX 3070")
        self.assertEqual(android["settings"]["locale"], "en-AU")
        self.assertEqual(windows["settings"]["timezone_id"], "Australia/Sydney")
        self.assertNotEqual(android["fingerprint"]["canvas_seed"], windows["fingerprint"]["canvas_seed"])
        self.assertEqual(android["fingerprint"]["webrtc_policy"], "disable")

    def test_duplicate_keeps_device_but_gets_fresh_fingerprint_seed(self):
        profile = create_profile("Seed source", "seed_source")
        apply_device_preset(profile, "android", "phone", "Samsung Galaxy S24 Ultra", "Melbourne, AU")
        save_profile(profile)
        duplicate = duplicate_profile("seed_source")
        source_seed = profile["platform_fingerprints"]["android"]["fingerprint"]["canvas_seed"]
        duplicate_seed = duplicate["platform_fingerprints"]["android"]["fingerprint"]["canvas_seed"]
        self.assertEqual(duplicate["platform_fingerprints"]["android"]["settings"]["device_model"], "Samsung Galaxy S24 Ultra")
        self.assertNotEqual(source_seed, duplicate_seed)

    def test_named_presets_can_be_saved_loaded_and_deleted(self):
        saved = save_named_preset(
            "My Windows laptop", "windows", "laptop",
            "Intel UHD Graphics 620", "Melbourne, AU",
        )
        self.assertEqual(len(saved), 1)
        self.assertEqual(load_saved_presets()[0]["name"], "My Windows laptop")
        replaced = save_named_preset(
            "My Windows laptop", "windows", "desktop",
            "NVIDIA GeForce RTX 3070", "Sydney, AU",
        )
        self.assertEqual(len(replaced), 1)
        self.assertEqual(replaced[0]["device_class"], "desktop")
        self.assertEqual(replaced[0]["locale_label"], "Sydney, AU")
        self.assertEqual(delete_named_preset("My Windows laptop", "windows"), [])
        self.assertEqual(load_saved_presets(), [])

    def test_named_preset_rejects_unknown_catalogue_values(self):
        with self.assertRaises(ValueError):
            save_named_preset("Unknown", "windows", "desktop", "Unknown GPU", "Melbourne, AU")

    def test_ios_is_rejected_for_gecko(self):
        profile = create_profile("iOS test", "ios_test")
        with self.assertRaises(ValueError):
            apply_device_preset(profile, "ios", "phone", "iPhone 17 (weak spoof)")


if __name__ == "__main__":
    unittest.main()
