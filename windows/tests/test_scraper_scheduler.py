import json
import tempfile
import threading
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

    def test_fleet_json_save_start_stop_and_preserve_individual_pause(self):
        before = scheduler.fleet_config_read()
        self.assertEqual(json.loads(before["text"]), {"schema_version": 1, "jobs": []})
        self.assertFalse(scheduler.set_fleet_active(False)["active"])
        config = {"schema_version": 1, "jobs": [
            {"name": "Enabled", "url": "https://example.com/", "interval_minutes": 60},
            {"name": "Paused", "url": "https://example.org/", "interval_minutes": 30, "enabled": False}
        ]}
        with patch.object(scheduler, "_validate_public_url", side_effect=lambda url: url):
            saved = scheduler.fleet_config_save(json.dumps(config), before["text"])
            self.assertFalse(saved["status"]["active"])
            self.assertEqual(saved["status"]["enabled"], 1)
            self.assertEqual(saved["status"]["paused"], 1)
            ids = [row["id"] for row in scheduler.list_jobs()]
            started = scheduler.fleet_config_save(saved["text"], saved["text"], start=True)
        self.assertTrue(started["status"]["active"])
        self.assertEqual([row["id"] for row in scheduler.list_jobs()], ids)
        self.assertFalse(scheduler.list_jobs()[1]["enabled"])
        scheduler.set_fleet_active(False)
        self.assertFalse(scheduler.fleet_config_read()["status"]["active"])
        with patch.object(scheduler, "scrape") as scrape:
            self.assertIsNone(scheduler.run_job(ids[0], scheduled=True))
            scrape.assert_not_called()

    def test_fleet_json_validates_all_jobs_without_partial_save(self):
        original = scheduler.fleet_config_read()
        valid = {"name": "Example", "url": "https://example.com/", "interval_minutes": 60}
        invalid = {**valid, "interval_minutes": 1}
        with patch.object(scheduler, "_validate_public_url", return_value="https://example.com/"):
            with self.assertRaisesRegex(ValueError, "Job 2"):
                scheduler.fleet_config_save(json.dumps({"schema_version": 1, "jobs": [valid, invalid]}), original["text"], start=True)
        self.assertEqual(scheduler.fleet_config_read(), original)
        with self.assertRaisesRegex(ValueError, "Invalid configuration JSON"):
            scheduler.fleet_config_save("{", original["text"])
        with self.assertRaisesRegex(ValueError, "at least one enabled"):
            scheduler.fleet_config_save(original["text"], original["text"], start=True)
        with self.assertRaisesRegex(ValueError, "Legacy campaign"):
            scheduler.fleet_config_save('{"machine_index": 0, "campaigns": []}', original["text"])

    def test_stale_json_editor_does_not_overwrite_other_schedule_changes(self):
        original = scheduler.fleet_config_read()
        with patch.object(scheduler, "_validate_public_url", return_value="https://example.com/"):
            scheduler.add_job("Other window", "https://example.com/")
        with self.assertRaisesRegex(ValueError, "changed elsewhere"):
            scheduler.fleet_config_save(original["text"], original["text"])
        self.assertEqual(len(scheduler.list_jobs()), 1)

    def test_stopping_during_request_preserves_pause_and_new_settings(self):
        with patch.object(scheduler, "_validate_public_url", return_value="https://example.com/"):
            job = scheduler.add_job("Before", "https://example.com/")
        entered, finish = threading.Event(), threading.Event()
        errors = []
        def scraping(*args):
            entered.set()
            if not finish.wait(3):
                raise RuntimeError("Test timed out")
            return {"url": "https://example.com/", "title": "Result"}
        def run():
            try:
                scheduler.run_job(job["id"], scheduled=True)
            except Exception as exc:
                errors.append(exc)
        with patch.object(scheduler, "scrape", side_effect=scraping):
            worker = threading.Thread(target=run)
            worker.start()
            try:
                self.assertTrue(entered.wait(3))
                self.assertEqual(scheduler.scheduler_status()["running"], 1)
                scheduler.set_fleet_active(False)
                current = scheduler.fleet_config_read()
                config = json.loads(current["text"])
                config["jobs"][0]["name"] = "After"
                scheduler.fleet_config_save(json.dumps(config), current["text"])
            finally:
                finish.set()
                worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        self.assertFalse(scheduler.scheduler_status()["active"])
        self.assertEqual(scheduler.scheduler_status()["running"], 0)
        self.assertEqual(scheduler.list_jobs()[0]["name"], "After")
        self.assertEqual(scheduler.list_jobs()[0]["last_status"], "succeeded")
        self.assertEqual(scheduler.latest_result(job["id"])["title"], "Result")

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
