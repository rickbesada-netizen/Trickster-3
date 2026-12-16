import tempfile
import unittest
import os
from pathlib import Path
from unittest.mock import patch, Mock

from trickster.launcher import open_firefox
from trickster.profiles import create_profile


class NativeFirefoxLaunchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch("trickster.profiles.PROFILE_ROOT", Path(self.temp.name) / "Profiles")
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def test_normal_launch_uses_direct_firefox_and_profile_user_js(self):
        profile = create_profile("Native launch", "native_launch")
        profile["start_url"] = "https://example.com"
        profile["settings"]["private_browsing"] = True
        platform_name = "windows" if os.name == "nt" else "macos"
        profile["platform_fingerprints"] = {
            platform_name: {
                "settings": {
                    "locale": "en-AU",
                    "accept_languages": "en-AU,en",
                    "screen": {"width": 1600, "height": 900},
                    "hardware": {"hardware_concurrency": 6},
                },
                "fingerprint": {"webgl_vendor": "Test GPU", "webgl_renderer": "Test Renderer",
                    "webrtc_policy": "disable_non_proxied_udp", "resist_fingerprinting": True},
            }
        }
        process = Mock(pid=12345)
        with patch("trickster.launcher._find_firefox", return_value="C:/Firefox/firefox.exe"), \
             patch("trickster.launcher.subprocess.Popen", return_value=process) as popen:
            result = open_firefox(profile)
        self.assertIs(result, process)
        args = popen.call_args.args[0]
        self.assertIn("-no-remote", args)
        self.assertIn("-new-instance", args)
        self.assertIn("https://example.com", args)
        user_js = (Path(self.temp.name) / "Profiles" / "native_launch" / "firefox-data" / "user.js").read_text()
        self.assertIn('user_pref("browser.privatebrowsing.autostart", true);', user_js)
        self.assertIn('user_pref("intl.locale.requested", "en-AU");', user_js)
        self.assertIn('user_pref("webgl.override-unmasked-vendor", "Test GPU");', user_js)
        self.assertIn('user_pref("dom.maxHardwareConcurrency", 6);', user_js)
        self.assertIn('user_pref("media.peerconnection.ice.proxy_only", true);', user_js)
        self.assertIn('user_pref("privacy.resistFingerprinting", true);', user_js)
        self.assertNotIn("marionette", user_js.lower())

    def test_launch_refuses_invalid_proxy_instead_of_direct_fallback(self):
        profile = create_profile("Bad proxy", "bad_proxy")
        profile["settings"]["proxy"] = {"type": "unknown", "host": "proxy.example", "port": 1234}
        with self.assertRaisesRegex(ValueError, "Unsupported proxy protocol"):
            open_firefox(profile)


if __name__ == "__main__":
    unittest.main()
