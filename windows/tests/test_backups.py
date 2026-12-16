import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from trickster.backups import create_backup, restore_backup
from trickster.profiles import create_profile, save_profile


class EncryptedBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "Profiles"
        self.p1 = patch("trickster.profiles.PROFILE_ROOT", self.root)
        self.p2 = patch("trickster.backups.PROFILE_ROOT", self.root)
        self.p1.start(); self.p2.start()

    def tearDown(self):
        self.p1.stop(); self.p2.stop(); self.temp.cleanup()

    def test_full_profile_backup_round_trip(self):
        profile = create_profile("Backup source", "backup_source")
        firefox = self.root / "backup_source" / "firefox-data"
        firefox.mkdir()
        (firefox / "test-data.txt").write_text("private browser data")
        destination = Path(self.temp.name) / "profile.t3backup"
        create_backup(profile["id"], destination, "correct-horse-battery")
        restored = restore_backup(destination, "correct-horse-battery")
        self.assertNotEqual(restored["id"], profile["id"])
        self.assertEqual(restored["name"], "Backup source")
        restored_data = self.root / restored["id"] / "firefox-data" / "test-data.txt"
        self.assertEqual(restored_data.read_text(), "private browser data")

    def test_proxy_password_is_encrypted_and_restored_to_vault(self):
        profile = create_profile("Proxy profile", "proxy_profile")
        profile["settings"]["proxy"] = {
            "type": "http", "host": "proxy.example", "port": 8080,
            "username": "proxy-user", "password_ref": "proxy_profile",
        }
        save_profile(profile)
        destination = Path(self.temp.name) / "proxy.t3backup"
        with patch("trickster.backups.get_proxy_password", return_value="secret-proxy-password"):
            create_backup("proxy_profile", destination, "correct-horse-battery")
        self.assertNotIn(b"secret-proxy-password", destination.read_bytes())
        vault = Mock()
        with patch("trickster.backups.set_proxy_password", vault):
            restored = restore_backup(destination, "correct-horse-battery")
        vault.assert_called_once_with(restored["id"], "secret-proxy-password")
        self.assertEqual(restored["settings"]["proxy"]["password_ref"], restored["id"])

    def test_backup_refuses_to_copy_a_live_firefox_profile(self):
        create_profile("Live profile", "live_profile")
        firefox = self.root / "live_profile" / "firefox-data"
        firefox.mkdir()
        (firefox / "parent.lock").write_text("locked")
        with self.assertRaisesRegex(RuntimeError, "Close this Firefox profile"):
            create_backup("live_profile", Path(self.temp.name) / "live.t3backup", "correct-horse-battery")

    def test_wrong_password_is_rejected(self):
        create_profile("Backup source", "backup_source")
        destination = Path(self.temp.name) / "profile.t3backup"
        create_backup("backup_source", destination, "correct-horse-battery")
        with self.assertRaisesRegex(ValueError, "Incorrect backup password"):
            restore_backup(destination, "wrong-password")

    def test_short_password_is_rejected(self):
        create_profile("Backup source", "backup_source")
        with self.assertRaisesRegex(ValueError, "at least 10"):
            create_backup("backup_source", Path(self.temp.name) / "x.t3backup", "short")


if __name__ == "__main__":
    unittest.main()
