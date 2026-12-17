import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from trickster import credentials


class CredentialTests(unittest.TestCase):
    def test_older_passwords_are_still_found_and_deleted(self):
        vault = {(credentials.PROXY_SERVICE, "a"): "old"}
        with mock.patch.object(credentials.keyring, "get_password", lambda s, k: vault.get((s, k))), mock.patch.object(credentials.keyring, "set_password", lambda s, k, v: vault.__setitem__((s, k), v)), \
                mock.patch.object(credentials.keyring, "delete_password", lambda s, k: vault.pop((s, k))):
            self.assertEqual(credentials.get_proxy_password("a"), "old")
            credentials.set_proxy_password("a", "new"); self.assertEqual(credentials.get_proxy_password("a"), "new")
            credentials.delete_proxy_password("a"); self.assertEqual(vault, {}); self.assertIsNone(credentials.get_proxy_password("a"))

    @unittest.skipUnless(sys.platform == "win32", "uses the real Windows vault")
    def test_saving_many_at_once_loses_none(self):
        keys = [f"t3test_{i}" for i in range(80)]
        with ThreadPoolExecutor(8) as pool:
            try:
                list(pool.map(lambda k: credentials.set_proxy_password(k, "pw " + k), keys))
                self.assertEqual([credentials.get_proxy_password(k) for k in keys], ["pw " + k for k in keys])
            finally:
                list(pool.map(credentials.delete_proxy_password, keys))
            self.assertEqual([credentials.get_proxy_password(k) for k in keys], [None] * len(keys))


if __name__ == "__main__":
    unittest.main()
