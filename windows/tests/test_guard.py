import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from trickster import content_filter, guard, launcher
from trickster.profiles import create_profile

URL = "data:text/plain,rules"


def write(folder, kind=2, url=URL):
    (folder / "prefs.js").write_text(f'user_pref("network.proxy.type", {kind});\nuser_pref("network.proxy.autoconfig_url", {json.dumps(url)});\n')


def addon(folder, **changes):
    data = {"id": "vpn@example", "type": "extension", "active": True, "location": "app-profile", "userPermissions": {"permissions": ["proxy"]}} | changes
    (folder / "extensions.json").write_text(json.dumps({"addons": [data]}))


class GuardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.watch = guard.Watch("Test", self.folder, URL, lambda: True, mock.Mock())

    def test_untouched_filter_is_fine(self):
        self.assertIsNone(self.watch.problem())
        write(self.folder); self.assertIsNone(self.watch.problem())

    def test_changes_are_noticed(self):
        for kind, url in ((0, URL), (5, URL), (1, URL), (2, "data:other")):
            write(self.folder, kind, url); self.assertEqual(self.watch.problem(), guard.CHANGED)
        (self.folder / "prefs.js").write_text("// reset\n"); self.assertEqual(self.watch.problem(), guard.CHANGED)

    def test_last_sessions_file_is_ignored(self):
        write(self.folder, 0); self.watch.first = guard._stamp(self.folder / "prefs.js")
        self.assertIsNone(self.watch.problem())

    def test_only_addons_that_control_the_connection(self):
        addon(self.folder); self.assertEqual(self.watch.problem(), guard.ADDON)
        for harmless in ({"active": False}, {"userPermissions": {"permissions": ["tabs"]}}, {"location": "app-builtin"}, {"userPermissions": None}):
            addon(self.folder, **harmless); self.assertIsNone(self.watch.problem())

    def test_bypass_addon_is_removed_before_opening(self):
        addon(self.folder); (self.folder / "extensions").mkdir(); file = self.folder / "extensions" / "vpn@example.xpi"; file.write_bytes(b"x")
        guard.remove_bypass_addons(self.folder); self.assertFalse(file.exists())

    def test_profile_is_closed_and_reported(self):
        write(self.folder, 0)
        with mock.patch.object(guard, "on_closed") as told:
            self.watch.run(every=0)
        self.watch.close.assert_called_once(); told.assert_called_once_with("Test", guard.CHANGED)

    def test_reports_to_strictblocker_and_closes_on_stricter_rules(self):
        self.watch.rules = content_filter.Rules(["a.test"])
        with mock.patch.object(content_filter, "tell_strictblocker") as told, mock.patch.object(content_filter, "your_rules") as now:
            now.return_value = content_filter.Rules(["a.test"])
            self.assertIsNone(self.watch.report()); self.assertIsNone(self.watch.report()); told.assert_called_once_with(self.folder)
            self.watch.next_report = 0; now.return_value = content_filter.Rules(["a.test", "b.test"])
            self.watch.run(every=0)
        self.watch.close.assert_called_once(); self.assertEqual(self.watch.reason, guard.RULES)


@unittest.skipUnless(os.environ.get("TRICKSTER_FIREFOX_TEST"), "needs a real Firefox; runs in CI")
class RealFirefoxGuardTests(unittest.TestCase):
    def wait(self, what, seconds=60):
        end = time.time() + seconds
        while time.time() < end:
            if what(): return True
            time.sleep(0.5)
        return False

    def running(self):
        if os.name != "nt": return ""
        command = "Get-CimInstance Win32_Process -Filter \"name='firefox.exe'\" | ForEach-Object { '{0}<-{1} {2}' -f $_.ProcessId,$_.ParentProcessId,$_.CommandLine.Substring(0,[Math]::Min(150,$_.CommandLine.Length)) }"
        return subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True).stdout

    def test_tampering_closes_it_and_it_opens_again(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, \
             mock.patch("trickster.profiles.PROFILE_ROOT", Path(folder) / "Profiles"), \
             mock.patch.object(content_filter, "your_rules", return_value=content_filter.Rules()), \
             mock.patch.dict(os.environ, {"MOZ_HEADLESS": "1"}):
            profile = create_profile("Guarded", "guarded")
            data = Path(folder) / "Profiles" / "guarded" / "firefox-data"; prefs = data / "prefs.js"
            first = launcher.open_firefox(profile)
            try:
                self.assertTrue(self.wait(lambda: prefs.exists() and "autoconfig_url" in prefs.read_text(errors="replace")), "Firefox never saved its settings")
                time.sleep(8)
                self.assertIsNone(first.poll(), "a normal profile must stay open")
                self.assertTrue(guard.in_use(data))
                with self.assertRaises(RuntimeError): launcher.open_firefox(profile)
                closed = mock.Mock()
                def tamper():
                    # A real change stays in Firefox's memory. This one is only in the file, so keep putting it back.
                    if first.poll() is not None: return True
                    try:
                        text = prefs.read_text(errors="replace")
                        if '"network.proxy.type", 0' not in text: prefs.write_text(text.replace('"network.proxy.type", 2', '"network.proxy.type", 0'))
                    except OSError:
                        pass
                    return False
                with mock.patch.object(guard, "on_closed", closed):
                    self.assertTrue(self.wait(tamper, 40), "tampering must close the profile: " + self.running())
                    self.assertTrue(self.wait(lambda: closed.called, 10)); self.assertEqual(closed.call_args.args, ("Guarded", guard.CHANGED))
                self.assertTrue(self.wait(lambda: not guard.in_use(data), 20), "the profile must be free again: " + self.running())
                second = launcher.open_firefox(profile)
                time.sleep(6); self.assertIsNone(second.poll(), "it must open again")
                self.assertEqual(guard.open_count(), 1)
                guard.close_all()
                self.assertTrue(self.wait(lambda: second.poll() is not None and not guard.in_use(data), 20), "closing Trickster must close it")
            finally:
                guard.close_all()


if __name__ == "__main__":
    unittest.main()
