import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from trickster import scraper_scheduler as scheduler


class ScraperSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = patch("trickster.scraper_scheduler._root", return_value=Path(self.temp.name))
        self.root.start()

    def tearDown(self):
        self.root.stop()
        self.temp.cleanup()

    def test_add_pause_resume_and_delete_job(self):
        with patch("trickster.scraper_scheduler._validate_public_url", return_value="https://example.com/"):
            job = scheduler.add_job("Example", "https://example.com/", 30, ["price", "stock"])
        self.assertEqual(job["interval_minutes"], 30)
        self.assertTrue(job["enabled"])
        self.assertEqual(scheduler.list_jobs()[0]["keywords"], ["price", "stock"])
        scheduler.update_job(job["id"], enabled=False)
        self.assertFalse(scheduler.list_jobs()[0]["enabled"])
        scheduler.update_job(job["id"], enabled=True, interval_minutes=45)
        self.assertEqual(scheduler.list_jobs()[0]["interval_minutes"], 45)
        scheduler.delete_job(job["id"])
        self.assertEqual(scheduler.list_jobs(), [])

    def test_rejects_short_intervals(self):
        with patch("trickster.scraper_scheduler._validate_public_url", return_value="https://example.com/"):
            with self.assertRaisesRegex(ValueError, "15 minutes"):
                scheduler.add_job("Too frequent", "https://example.com/", 1)

    def test_parser_extracts_title_text_and_links_but_skips_scripts(self):
        parser = scheduler._PageParser()
        parser.feed('<html><title>Example page</title><body><h1>Public price</h1><script>secret()</script><a href="/item">Item</a></body></html>')
        self.assertEqual(" ".join(parser.title), "Example page")
        self.assertIn("Public price", " ".join(parser.text))
        self.assertNotIn("secret()", " ".join(parser.text))
        self.assertEqual(parser.links, ["/item"])

    def test_robots_denial_prevents_fetch(self):
        with patch("trickster.scraper_scheduler._validate_public_url", return_value="https://example.com/"):
            with patch("trickster.scraper_scheduler._robots_allowed", return_value=False):
                with patch("trickster.scraper_scheduler.urllib.request.build_opener") as opener:
                    with self.assertRaisesRegex(PermissionError, "robots.txt"):
                        scheduler.scrape("https://example.com/")
                    opener.assert_not_called()

if __name__ == "__main__":
    unittest.main()
