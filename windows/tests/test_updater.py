import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from trickster import updater

DATA = b"installer bytes" * 1000


def release(build=50, **changes):
    asset = {"name": "Trickster-3-Setup.exe", "browser_download_url": "https://example.test/setup", "size": len(DATA),
             "digest": "sha256:" + hashlib.sha256(DATA).hexdigest()} | changes
    return {"body": f"Build {build}. Windows: install it.", "assets": [asset], "html_url": "https://example.test"}


def answers(payload):
    return mock.patch.object(updater.urllib.request, "urlopen", side_effect=lambda *a, **k: io.BytesIO(payload))


class UpdaterTests(unittest.TestCase):
    def setUp(self):
        for patch in (mock.patch.object(updater.platform, "system", return_value="Windows"), mock.patch.object(updater, "BUILD_NUMBER", 49)):
            patch.start(); self.addCleanup(patch.stop)

    def check(self, data):
        with answers(json.dumps(data).encode()):
            return updater.available_update()

    def test_only_newer_builds_are_offered(self):
        self.assertEqual(self.check(release(50))["build"], 50)
        self.assertIsNone(self.check(release(49)))
        self.assertIsNone(self.check(release(48)))

    def test_being_offline_is_not_reported_as_up_to_date(self):
        with mock.patch.object(updater.urllib.request, "urlopen", side_effect=OSError("offline")):
            with self.assertRaises(updater.UpdateError):
                updater.available_update()

    def test_missing_installer_is_reported(self):
        with self.assertRaises(updater.UpdateError):
            self.check(release(50, name="something-else.zip"))

    def test_download_is_checked(self):
        with tempfile.TemporaryDirectory() as folder:
            with answers(DATA):
                path = updater.download(self.make(release()), Path(folder))
            self.assertEqual(path.read_bytes(), DATA)
            for bad in (DATA[:-1], b"x" * len(DATA)):
                path.unlink(missing_ok=True)
                with answers(bad), self.assertRaises(updater.UpdateError):
                    updater.download(self.make(release()), Path(folder))
                self.assertEqual(list(Path(folder).iterdir()), [])

    def test_windows_installer_opens_with_the_permission_prompt(self):
        with mock.patch.object(updater.os, "startfile", create=True) as start:
            updater.open_installer(Path("setup.exe"))
        start.assert_called_once_with("setup.exe")

    @staticmethod
    def make(data):
        return {"build": 50, "asset": data["assets"][0], "release_url": ""}


if __name__ == "__main__":
    unittest.main()
