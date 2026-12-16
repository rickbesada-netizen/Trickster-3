import unittest
from unittest.mock import patch

from trickster.security import has_app_pin, remove_app_pin, set_app_pin, verify_app_pin


class AppPinTests(unittest.TestCase):
    def setUp(self):
        self.store = {}
        self.set_patch = patch("trickster.security.keyring.set_password", side_effect=lambda service, account, value: self.store.__setitem__((service, account), value))
        self.get_patch = patch("trickster.security.keyring.get_password", side_effect=lambda service, account: self.store.get((service, account)))
        self.delete_patch = patch("trickster.security.keyring.delete_password", side_effect=lambda service, account: self.store.pop((service, account), None))
        self.set_patch.start(); self.get_patch.start(); self.delete_patch.start()

    def tearDown(self):
        self.set_patch.stop(); self.get_patch.stop(); self.delete_patch.stop()

    def test_pin_is_hashed_and_verified(self):
        set_app_pin("123456")
        self.assertTrue(has_app_pin())
        self.assertTrue(verify_app_pin("123456"))
        self.assertFalse(verify_app_pin("000000"))
        self.assertNotIn("123456", self.store[("Trickster3.AppLock", "pin")])

    def test_short_pin_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "at least 6"):
            set_app_pin("123")

    def test_pin_can_be_removed(self):
        set_app_pin("123456")
        remove_app_pin()
        self.assertFalse(has_app_pin())


if __name__ == "__main__":
    unittest.main()
