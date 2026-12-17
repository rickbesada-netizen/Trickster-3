import http.server
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from trickster import content_filter, launcher
from trickster.profiles import create_profile

ASSET = Path(__file__).parents[2] / "android/app/src/main/assets/strictblocker/background.js"


class ListTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        patch = mock.patch("trickster.profiles.PROFILE_ROOT", Path(folder.name) / "Profiles"); patch.start(); self.addCleanup(patch.stop)

    def test_lists_match_android(self):
        source = ASSET.read_text(encoding="utf-8")
        for name in ("ADULT_HOSTS", "ADULT_HINTS", "SEX_SAFE"):
            body = re.search(rf"const {name} = (?:new Set\()?\[(.*?)\]", source, re.S).group(1)
            self.assertEqual(getattr(content_filter, name), re.findall(r"'([^']+)'", body))

    def test_routes_keep_the_proxy_and_never_fall_back(self):
        self.assertEqual(content_filter.route(None), "DIRECT")
        self.assertEqual(content_filter.route({"type": "http", "host": "p.test", "port": 80}), "PROXY p.test:80")
        self.assertEqual(content_filter.route({"type": "socks5", "host": "::1", "port": 1080}), "SOCKS5 [::1]:1080")
        with self.assertRaises(ValueError):
            content_filter.route({"type": "http", "host": 'x"; DIRECT', "port": 80})

    def test_every_profile_gets_the_filter(self):
        for settings in ({}, {"private_browsing": True}, {"proxy": {"type": "http", "host": "p.test", "port": 80}}):
            profile = create_profile("Filter"); profile["settings"].update(settings)
            preferences = launcher._options_for_profile(profile)[0].preferences
            self.assertEqual(preferences["network.proxy.type"], 2)
            self.assertIn("pornhub.com", preferences["network.proxy.autoconfig_url"])

    def test_every_profile_gets_your_own_sites(self):
        with mock.patch.object(content_filter, "your_rules", return_value=content_filter.Rules(["casino.test"])):
            options = launcher._options_for_profile(create_profile("Own"))[0]
        self.assertIn("casino.test", options.preferences["network.proxy.autoconfig_url"])
        self.assertEqual(options.strictblocker_rules.blocked, ["casino.test"])

    def test_strictblocker_sites_are_remembered_when_it_is_closed(self):
        opener = mock.MagicMock()
        opener.open.return_value.__enter__.return_value.read.return_value = json.dumps(
            {"blockDomains": ["https://www.Example.org/page", "bad value", "casino.test"], "webFilterEnabled": True, "allowedSites": ["ok.test"]}).encode()
        with mock.patch.object(content_filter.urllib.request, "build_opener", return_value=opener):
            expected = content_filter.Rules(["casino.test", "example.org"], ["ok.test"])
            self.assertEqual(content_filter.your_rules(), expected)
            opener.open.side_effect = OSError("closed")
            self.assertEqual(content_filter.your_rules(), expected)
            (Path(content_filter.profiles.PROFILE_ROOT).parent / "strictblocker-sites.json").write_text('["old.test"]')
            self.assertEqual(content_filter.your_rules(), content_filter.Rules(["old.test"]))

    def test_only_stricter_rules_count(self):
        R = content_filter.Rules
        for new, old in ((R(["a.test"]), R()), (R([], ["a.test"]), R()), (R([], []), R([], ["a.test"]))):
            self.assertTrue(new.stricter_than(old)); self.assertFalse(old.stricter_than(new))
        self.assertFalse(R(["a.test"], ["b.test"]).stricter_than(R(["a.test"], ["b.test"])))

    @unittest.skipUnless(shutil.which("node"), "needs Node to run the rule script")
    def test_the_rule_script(self):
        def blocked(rules, host):
            code = content_filter.script(None, rules) + f";console.log(FindProxyForURL('', {json.dumps(host)}))"
            return subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout.strip() != "DIRECT"
        R = content_filter.Rules
        for rules, host, expected in ((R(), "news.test", False), (R(), "www.pornhub.com", True), (R(["a.test"]), "x.a.test", True),
                                      (R([], ["a.test"]), "x.a.test", False), (R([], ["a.test"]), "b.test", True),
                                      (R([], []), "localhost", False), (R(["a.test"], ["a.test"]), "a.test", True)):
            self.assertEqual(blocked(rules, host), expected, (rules, host))


class Recorder(http.server.BaseHTTPRequestHandler):
    seen: list[str] = []

    def do_GET(self):
        self.seen.append(self.path)
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers()
        self.wfile.write(b"<title>reached</title>")

    def do_CONNECT(self):
        self.seen.append(self.path); self.send_error(502)

    def log_message(self, *args):
        pass


@unittest.skipUnless(os.environ.get("TRICKSTER_FIREFOX_TEST"), "needs a real Firefox; runs in CI")
class RealFirefoxTests(unittest.TestCase):
    """Opens real Firefox through a stand-in proxy, so no blocked site is ever contacted."""

    def check(self, private):
        from selenium.common.exceptions import WebDriverException
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, \
             mock.patch("trickster.profiles.PROFILE_ROOT", Path(folder) / "Profiles"), \
             mock.patch.object(content_filter, "your_rules", return_value=content_filter.Rules(["casino.test"])), \
             mock.patch.dict(os.environ, {"MOZ_HEADLESS": "1"}):
            Recorder.seen = []
            server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Recorder)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            profile = create_profile("Real"); profile["settings"]["private_browsing"] = private
            profile["settings"]["proxy"] = {"type": "http", "host": "127.0.0.1", "port": server.server_port}
            driver = launcher.launch_firefox(profile)
            try:
                for url in ("http://allowed.test/", "http://sussex.test/"):
                    driver.get(url); self.assertEqual(driver.title, "reached")
                for url in ("http://www.pornhub.com/", "https://xvideos.com/", "http://my-porn-site.test/", "http://www.casino.test/"):
                    with self.assertRaises(WebDriverException):
                        driver.get(url)
            finally:
                driver.quit(); server.shutdown(); server.server_close()
            for word in ("porn", "xvideos", "casino"):
                self.assertFalse([x for x in Recorder.seen if word in x], Recorder.seen)

    def test_normal_window(self):
        self.check(False)

    def test_private_window(self):
        self.check(True)


if __name__ == "__main__":
    unittest.main()
