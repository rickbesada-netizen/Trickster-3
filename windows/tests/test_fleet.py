import json
from contextlib import ExitStack
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from trickster import fleet


class FleetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root_patch = patch("trickster.fleet._root", return_value=Path(self.temp.name))
        self.root_patch.start()

    def tearDown(self):
        self.root_patch.stop()
        self.temp.cleanup()

    def test_local_device_is_always_present(self):
        rows = fleet.list_devices()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "online")
        self.assertTrue(rows[0]["device_id"].startswith("local-"))

    def test_register_and_remove_paired_device_record(self):
        fleet.save_device({
            "device_id": "phone-1",
            "display_name": "Test Android phone",
            "platform": "android",
            "device_class": "phone",
        })
        self.assertEqual([d["device_id"] for d in fleet.list_devices()], [
            fleet.local_device()["device_id"], "phone-1"
        ])
        rows = fleet.remove_device("phone-1")
        self.assertEqual(len(rows), 1)

    def test_local_device_cannot_be_removed(self):
        with self.assertRaises(ValueError):
            fleet.remove_device(fleet.local_device()["device_id"])

    def test_rejects_unsupported_device_platform(self):
        with self.assertRaises(ValueError):
            fleet.save_device({
                "device_id": "bad", "display_name": "Bad", "platform": "ios",
                "device_class": "phone",
            })

    def test_emulator_discovery_marks_running_avd(self):
        listed = type("Completed", (), {"returncode": 0, "stdout": "Pixel_8_API_35\n", "stderr": ""})()
        connected = type("Completed", (), {"returncode": 0, "stdout": "List of devices attached\nemulator-5554\tdevice\n", "stderr": ""})()
        avd_name = type("Completed", (), {"returncode": 0, "stdout": "Pixel_8_API_35\nOK\n", "stderr": ""})()
        with patch("trickster.fleet._android_sdk_tools", return_value=("/sdk/emulator", "/sdk/adb")), \
             patch("trickster.fleet.subprocess.run", side_effect=[listed, connected, avd_name]):
            rows, error = fleet.discover_emulators()
        self.assertIsNone(error)
        self.assertEqual(rows[0]["status"], "running")
        self.assertEqual(rows[0]["serial"], "emulator-5554")

    def test_start_emulator_refuses_duplicate_running_instance(self):
        with patch("trickster.fleet._android_sdk_tools", return_value=("/sdk/emulator", None)), \
             patch("trickster.fleet.discover_emulators", return_value=([{"name": "Pixel", "status": "running", "serial": "emulator-5554"}], None)), \
             patch("trickster.fleet.subprocess.Popen") as popen:
            with self.assertRaisesRegex(RuntimeError, "already running"):
                fleet.start_emulator("Pixel")
            popen.assert_not_called()

    def test_delete_emulator_requires_stopped_known_avd(self):
        with patch("trickster.fleet._android_sdk_tools", return_value=("/sdk/emulator", None)), \
             patch("trickster.fleet.discover_emulators", return_value=([{"name": "Pixel", "status": "available"}], None)), \
             patch("trickster.fleet.subprocess.run") as run:
            run.return_value.returncode = 0
            fleet.delete_emulator("Pixel")
            self.assertEqual(run.call_args.args[0], ["/sdk/emulator", "-delete-avd", "Pixel"])

    def test_delete_emulator_refuses_running_avd(self):
        with patch("trickster.fleet._android_sdk_tools", return_value=("/sdk/emulator", None)), \
             patch("trickster.fleet.discover_emulators", return_value=([{"name": "Pixel", "status": "running"}], None)), \
             patch("trickster.fleet.subprocess.run") as run:
            with self.assertRaisesRegex(RuntimeError, "Stop the emulator"):
                fleet.delete_emulator("Pixel")
            run.assert_not_called()

    def test_emulator_discovery_reports_missing_sdk(self):
        with patch("trickster.fleet._android_sdk_tools", return_value=(None, None)):
            rows, error = fleet.discover_emulators()
        self.assertEqual(rows, [])
        self.assertIn("Android Emulator not found", error)

    def test_emulator_discovery_lists_installed_avds(self):
        completed = type("Completed", (), {"returncode": 0, "stdout": "Pixel_8_API_35\nTablet_API_34\n", "stderr": ""})()
        with patch("trickster.fleet._android_sdk_tools", return_value=("/sdk/emulator", None)), \
             patch("trickster.fleet.subprocess.run", return_value=completed):
            rows, error = fleet.discover_emulators()
        self.assertIsNone(error)
        self.assertEqual([row["name"] for row in rows], ["Pixel_8_API_35", "Tablet_API_34"])


    def test_create_emulator_uses_installed_sdk_image(self):
        completed = type("Completed", (), {"returncode": 0, "stdout": "", "stderr": ""})()
        with ExitStack() as stack:
            stack.enter_context(patch.dict("os.environ", {}, clear=True))
            stack.enter_context(patch("trickster.fleet.shutil.which", return_value="/sdk/avdmanager"))
            stack.enter_context(patch("trickster.fleet.discover_emulators", return_value=([], None)))
            run = stack.enter_context(patch("trickster.fleet.subprocess.run", return_value=completed))
            fleet.create_emulator("Trickster_Pixel", "system-images;android-35;google_apis;x86_64", "pixel_8")
        self.assertEqual(run.call_args.args[0], [
            "/sdk/avdmanager", "create", "avd", "-n", "Trickster_Pixel",
            "-k", "system-images;android-35;google_apis;x86_64", "-d", "pixel_8", "-f"
        ])

    def test_create_emulator_rejects_shell_metacharacters(self):
        with self.assertRaisesRegex(ValueError, "emulator name"):
            fleet.create_emulator("Pixel;whoami", "system-images;android-35;google_apis;x86_64")

    def test_delete_emulator_rejects_control_characters(self):
        with patch("trickster.fleet._android_sdk_tools", return_value=("/sdk/emulator", None)), \
             patch("trickster.fleet.discover_emulators") as discover, \
             patch("trickster.fleet.subprocess.run") as run:
            for invalid in ("Pixel\nAPI", "Pixel\rAPI", "Pixel\0API"):
                with self.assertRaisesRegex(ValueError, "Invalid emulator name"):
                    fleet.delete_emulator(invalid)
            discover.assert_not_called()
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
