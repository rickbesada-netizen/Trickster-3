import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from trickster.profiles import create_profile, load_profile, list_profiles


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
        self.assertTrue((self.root / "test_profile" / "profile.json").is_file())

    def test_profile_ids_are_validated(self):
        with self.assertRaises(ValueError):
            create_profile("Invalid", "../escape")

    def test_list_profiles(self):
        create_profile("Zulu", "zulu")
        create_profile("Alpha", "alpha")
        self.assertEqual([p["name"] for p in list_profiles()], ["Alpha", "Zulu"])


if __name__ == "__main__":
    unittest.main()
