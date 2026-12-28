import re
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from trickster import appearance


def contrast(a, b):
    def light(colour):
        parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        parts = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in parts]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
    low, high = sorted((light(a), light(b)))
    return (high + 0.05) / (low + 0.05)


class AppearanceTests(unittest.TestCase):
    def test_appearance_settings_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory) / "appearance.json"
            with mock.patch.object(appearance, "_FILE", settings):
                appearance.save("midnight", "compact")
                self.assertEqual(appearance.load(), ("midnight", "compact"))

    def test_malformed_appearance_values_fall_back_independently(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory) / "appearance.json"
            settings.write_text('{"theme": [], "layout": "compact"}', encoding="utf-8")
            with mock.patch.object(appearance, "_FILE", settings):
                self.assertEqual(appearance.load(), ("trickster", "compact"))
                settings.write_text('{"theme": "midnight", "layout": {}}', encoding="utf-8")
                self.assertEqual(appearance.load(), ("midnight", "table"))

    def test_failed_replacement_preserves_previous_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Path(directory) / "appearance.json"
            with mock.patch.object(appearance, "_FILE", settings):
                appearance.save("midnight", "compact")
                with mock.patch.object(appearance.os, "replace", side_effect=OSError("simulated write failure")):
                    with self.assertRaises(OSError):
                        appearance.save("plum", "cards")
                self.assertEqual(appearance.load(), ("midnight", "compact"))
                self.assertEqual(list(settings.parent.iterdir()), [settings])

    def test_every_theme_is_readable(self):
        for key, theme in appearance.THEMES.items():
            pairs = [(text, back) for text in ("text", "muted", "accent", "warn", "bad") for back in ("bg", "panel", "raised", "sidebar")]
            for text, back in pairs + [("on_accent", "accent"), ("text", "chosen")]:
                self.assertGreaterEqual(contrast(theme[text], theme[back]), 4.5, f"{key}: {text} on {back}")

    def test_android_has_the_same_themes(self):
        kotlin = Path(__file__).parents[2] / "android/app/src/main/java/com/trickster/browser/Theme.kt"
        found = re.findall(r'Theme\("(\w+)", "[^"]+", \w+, (.+?), R\.style', kotlin.read_text(encoding="utf-8"))
        android = {key: ["#" + x for x in re.findall(r"0xFF([0-9A-F]{6})", rest)] for key, rest in found}
        desktop = {key: [v for k, v in theme.items() if k not in ("name", "light")] for key, theme in appearance.THEMES.items()}
        self.assertEqual(android, desktop)


if __name__ == "__main__":
    unittest.main()
