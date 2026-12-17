import tempfile
import unittest
import unittest.mock
from pathlib import Path
from unittest.mock import patch

from trickster.profiles import cleanup_temporary_profiles, create_profile, list_profiles, save_profile


class TemporaryProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "Profiles"
        self.temp_root = Path(self.temp.name) / "TemporaryProfiles"
        self.p1 = patch("trickster.profiles.PROFILE_ROOT", self.root)
        self.p2 = patch("trickster.profiles.TEMP_PROFILE_ROOT", self.temp_root)
        self.p1.start(); self.p2.start()

    def tearDown(self):
        self.p1.stop(); self.p2.stop(); self.temp.cleanup()

    def test_temporary_profile_is_removed_when_browser_is_closed(self):
        profile = create_profile("Temporary", "temporary")
        profile["settings"]["temporary"] = True
        save_profile(profile)
        data = self.temp_root / profile["id"]
        data.mkdir(parents=True)
        self.assertEqual(cleanup_temporary_profiles(), 1)
        self.assertEqual(list_profiles(), [])
        self.assertFalse(data.exists())

    def test_active_temporary_profile_is_not_removed(self):
        profile = create_profile("Temporary", "temporary_active")
        profile["settings"]["temporary"] = True
        save_profile(profile)
        data = self.temp_root / profile["id"]
        data.mkdir(parents=True)
        (data / "parent.lock").write_text("active")
        with unittest.mock.patch("trickster.guard.in_use", return_value=True):
            self.assertEqual(cleanup_temporary_profiles(), 0)
        self.assertEqual(len(list_profiles()), 1)
        (data / "parent.lock").unlink()
        self.assertEqual(cleanup_temporary_profiles(), 1)


if __name__ == "__main__":
    unittest.main()
