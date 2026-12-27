import sys
import tempfile
import types
import unittest
from datetime import datetime
from pathlib import Path

for _m in ("tkinter", "tkinter.ttk", "tkinter.font"):
    sys.modules.setdefault(_m, types.ModuleType(_m))
sys.modules["tkinter"].ttk = sys.modules["tkinter.ttk"]
sys.modules["tkinter"].font = sys.modules["tkinter.font"]

from trickster import tasks as T


class TaskStoreTests(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        T.PROFILE_ROOT = root / "Profiles"
        T.PROFILE_ROOT.mkdir(parents=True)
        T.TASKS_FILE = root / "tasks.json"
        T.BACKUP_FILE = root / "tasks.json.bak"

    def test_validate_rejects_nameless(self):
        self.assertIsNone(T.validate_task({"url": "x"}))
        self.assertIsNone(T.validate_task("not a dict"))

    def test_save_load_roundtrip_and_unique_ids(self):
        a = T.validate_task({"name": "A", "profiles": ["p1"]})
        b = T.validate_task({"name": "B", "id": a["id"]})   # duplicate id
        T.save_tasks([a, b])
        got = T.load_tasks()
        self.assertEqual(len(got), 2)
        self.assertEqual(len({x["id"] for x in got}), 2)

    def test_corrupt_main_recovers_from_backup(self):
        T.save_tasks([T.validate_task({"name": "first"})])
        T.save_tasks([T.validate_task({"name": "first"}), T.validate_task({"name": "second"})])
        T.TASKS_FILE.write_text("{ broken", encoding="utf-8")
        got = T.load_tasks()
        self.assertEqual([x["name"] for x in got], ["first"])

    def test_corrupt_both_returns_empty(self):
        T.TASKS_FILE.write_text("broken", encoding="utf-8")
        T.BACKUP_FILE.write_text("also broken", encoding="utf-8")
        self.assertEqual(T.load_tasks(), [])

    def test_daily_next_due(self):
        t = {"name": "d", "schedule": {"mode": "daily", "time": "09:00"}}
        nd = T.next_due(t, datetime(2026, 12, 27, 10, 0))
        self.assertEqual(nd, datetime(2026, 12, 28, 9, 0))
        self.assertTrue(T.is_due(t, datetime(2026, 12, 27, 9, 0)))

    def test_weekly_next_due(self):
        t = {"name": "w", "schedule": {"mode": "weekly", "time": "08:00", "weekday": 0}}
        nd = T.next_due(t, datetime(2026, 12, 27, 10, 0))   # 27th is a Sunday
        self.assertEqual(nd.weekday(), 0)

    def test_once_and_monthly(self):
        once = {"name": "o", "schedule": {"mode": "once", "date": "2026-12-30", "time": "14:30"}}
        self.assertEqual(T.next_due(once, datetime(2026, 12, 27, 0, 0)), datetime(2026, 12, 30, 14, 30))
        mo = {"name": "m", "schedule": {"mode": "monthly", "day": 31, "time": "07:00"}}
        nd = T.next_due(mo, datetime(2026, 2, 1, 0, 0))     # Feb has no 31st -> March
        self.assertEqual((nd.month, nd.day), (3, 31))

    def test_completed_never_due(self):
        t = {"name": "c", "status": "completed", "schedule": {"mode": "daily", "time": "09:00"}}
        self.assertFalse(T.is_due(t, datetime(2026, 12, 27, 9, 0)))


if __name__ == "__main__":
    unittest.main()
