import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from trickster import site_automation as sites


class SiteAutomationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch("trickster.site_automation._root", return_value=Path(self.temp.name))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.temp.cleanup()

    def test_normalizes_origin_and_saves_plan(self):
        plan = sites.save_plan({
            "name": "Storefront smoke test",
            "start_url": "https://Example.com/catalog?sort=new",
            "steps": [{"kind": "wait_for_selector", "selector": "main h1"}],
        })
        self.assertEqual(plan["allowed_origins"], ["https://example.com"])
        self.assertEqual(sites.list_plans()[0]["id"], plan["id"])

    def test_navigation_outside_allowed_origin_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "outside the allowed origins"):
            sites.validate_plan({
                "name": "Bad plan",
                "start_url": "https://example.com/",
                "steps": [{"kind": "navigate", "url": "https://other.example/"}],
            })

    def test_rejects_credentials_in_url(self):
        with self.assertRaisesRegex(ValueError, "embedded credentials"):
            sites.validate_plan({"name": "Bad", "start_url": "https://user:pass@example.com/"})

    def test_rejects_unsupported_actions(self):
        with self.assertRaisesRegex(ValueError, "unsupported QA action"):
            sites.validate_plan({
                "name": "Bad",
                "start_url": "https://example.com/",
                "steps": [{"kind": "play_media"}],
            })

    def test_rejects_invalid_selector_timeout(self):
        with self.assertRaisesRegex(ValueError, "1–120 seconds"):
            sites.validate_plan({
                "name": "Bad",
                "start_url": "https://example.com/",
                "steps": [{"kind": "wait_for_selector", "selector": "main", "timeout_seconds": 0}],
            })

    def test_update_and_delete_plan(self):
        plan = sites.save_plan({"name": "Initial", "start_url": "https://example.com/"})
        updated = sites.save_plan({"name": "Updated", "start_url": "https://example.com/"}, plan["id"])
        self.assertEqual(updated["name"], "Updated")
        sites.delete_plan(plan["id"])
        self.assertEqual(sites.list_plans(), [])


if __name__ == "__main__":
    unittest.main()
