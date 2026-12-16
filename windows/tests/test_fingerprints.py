import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from trickster.fingerprints import apply_device_preset, available_locales, available_presets
from trickster.profiles import create_profile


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

    def test_android_preset_creates_distinct_profile_fingerprint(self):
        profile = create_profile("Android test", "android_test")
        apply_device_preset(profile, "android", "phone", "Samsung Galaxy S24 Ultra", "Melbourne, AU")
        self.assertEqual(profile["settings"]["device_model"], "Samsung Galaxy S24 Ultra")
        self.assertEqual(profile["settings"]["screen"]["width"], 412)
        self.assertEqual(profile["settings"]["hardware"]["hardware_concurrency"], 8)
        self.assertEqual(profile["settings"]["locale"], "en-AU")
        self.assertEqual(profile["fingerprint"]["device_platform"], "android")
        self.assertIsNone(profile["settings"]["user_agent"])
        self.assertEqual(profile["fingerprint"]["canvas_mode"], "native")
        self.assertEqual(profile["platform_fingerprints"]["android"]["settings"]["device_model"], "Samsung Galaxy S24 Ultra")
        self.assertEqual(profile["platform_fingerprints"]["android"]["fingerprint"]["device_model"], "Samsung Galaxy S24 Ultra")

    def test_ios_is_rejected_for_gecko(self):
        profile = create_profile("iOS test", "ios_test")
        with self.assertRaises(ValueError):
            apply_device_preset(profile, "ios", "phone", "iPhone 17 (weak spoof)")


if __name__ == "__main__":
    unittest.main()
