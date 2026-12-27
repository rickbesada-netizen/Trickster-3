"""Profile Task Manager storage.

Tasks are plain to-do items you attach to one or more profiles: a name, an
optional website to open, a schedule that *reminds* you, and a status you move
along by hand. Nothing here drives the browser on its own; opening a task's URL
is a separate, deliberate action in desktop.py. Saved as one JSON file next to
the profiles, with an atomic write, a .bak copy, validation and recovery so a
half-written or corrupted file can't lose everything.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from .profiles import PROFILE_ROOT

TASKS_FILE = PROFILE_ROOT.parent / "tasks.json"
BACKUP_FILE = PROFILE_ROOT.parent / "tasks.json.bak"

STATUSES = ("pending", "ready", "running", "paused", "completed", "failed", "cancelled")
TYPES = ("open_url", "availability_check", "site_test", "reminder")
PRIORITIES = ("low", "normal", "high")
SCHEDULE_MODES = ("none", "once", "daily", "weekly", "monthly")

_STR_FIELDS = ("name", "description", "url", "type", "priority", "status",
               "group", "notes", "scheduled_at", "last_activity", "last_result")


def _now_ms() -> int:
    return int(time.time() * 1000)


def _clean_schedule(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    mode = raw.get("mode")
    if mode not in SCHEDULE_MODES:
        mode = "none"
    out: dict[str, Any] = {"mode": mode}
    # time of day "HH:MM" and the date/day selectors; all optional and free-form,
    # validated loosely so a bad value can never crash loading.
    for key in ("time", "date"):
        val = str(raw.get(key) or "").strip()[:20]
        if val:
            out[key] = val
    weekday = raw.get("weekday")
    if isinstance(weekday, int) and 0 <= weekday <= 6:
        out["weekday"] = weekday
    day = raw.get("day")
    if isinstance(day, int) and 1 <= day <= 31:
        out["day"] = day
    return out


def validate_task(raw: Any) -> dict[str, Any] | None:
    """Return a cleaned task dict, or None if it can't be salvaged."""
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()
    if not name:
        return None
    task: dict[str, Any] = {
        "id": str(raw.get("id") or "").strip() or ("task_" + uuid.uuid4().hex[:12]),
        "name": name[:200],
        "description": str(raw.get("description") or "").strip()[:2000],
        "url": str(raw.get("url") or "").strip()[:2000],
        "type": raw.get("type") if raw.get("type") in TYPES else "open_url",
        "priority": raw.get("priority") if raw.get("priority") in PRIORITIES else "normal",
        "status": raw.get("status") if raw.get("status") in STATUSES else "pending",
        "group": str(raw.get("group") or "").strip()[:80],
        "notes": str(raw.get("notes") or "").strip()[:2000],
        "profiles": [str(p) for p in raw.get("profiles", []) if str(p).strip()][:5000],
        "done": [str(p) for p in raw.get("done", []) if str(p).strip()][:5000],
        "schedule": _clean_schedule(raw.get("schedule")),
        "created_at": int(raw.get("created_at") or _now_ms()),
        "last_activity": int(raw.get("last_activity") or 0),
        "last_result": str(raw.get("last_result") or "").strip()[:500],
        "history": [h for h in raw.get("history", []) if isinstance(h, dict)][-50:],
    }
    return task


def _dedupe(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out = []
    for t in tasks:
        tid = t["id"]
        while tid in seen:                       # never allow a duplicate id
            tid = "task_" + uuid.uuid4().hex[:12]
        t["id"] = tid
        seen.add(tid)
        out.append(t)
    return out


def _parse(text: str) -> list[dict[str, Any]] | None:
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    if isinstance(data, dict):
        data = data.get("tasks", [])
    if not isinstance(data, list):
        return None
    cleaned = [t for t in (validate_task(x) for x in data) if t]
    return _dedupe(cleaned)


def load_tasks() -> list[dict[str, Any]]:
    """Read tasks, falling back to the backup if the main file is corrupted."""
    for path in (TASKS_FILE, BACKUP_FILE):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            continue
        parsed = _parse(text)
        if parsed is not None:
            return parsed
    return []


def save_tasks(tasks: list[dict[str, Any]]) -> None:
    """Write atomically (unique temp + replace) and keep a .bak of the last good file."""
    tasks = _dedupe([t for t in (validate_task(x) for x in tasks) if t])
    PROFILE_ROOT.parent.mkdir(parents=True, exist_ok=True)
    # Back up the current good file first, so an interrupted write still leaves one copy.
    try:
        if TASKS_FILE.is_file():
            BACKUP_FILE.write_text(TASKS_FILE.read_text(encoding="utf-8"), encoding="utf-8")
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(prefix="tasks.", suffix=".json.tmp", dir=str(PROFILE_ROOT.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"tasks": tasks}, indent=2))
        os.replace(tmp, TASKS_FILE)
    except BaseException:
        try:
            Path(tmp).unlink()
        except OSError:
            pass
        raise


# ---- scheduling (reminders only: these say whether a task is DUE, they never act) ----
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def _hm(value: str) -> tuple[int, int]:
    try:
        h, m = value.split(":")[:2]
        return max(0, min(23, int(h))), max(0, min(59, int(m)))
    except (ValueError, AttributeError):
        return 9, 0


def next_due(task: dict[str, Any], now: datetime | None = None) -> datetime | None:
    """When this task's reminder next comes due, in local time. None = no schedule."""
    sch = task.get("schedule") or {}
    mode = sch.get("mode", "none")
    now = now or datetime.now()
    if mode == "none":
        return None
    if mode == "once":
        stamp = (sch.get("date") or "").strip()
        if not stamp:
            return None
        hh, mm = _hm(sch.get("time") or "09:00")
        try:
            d = datetime.strptime(stamp[:10], "%Y-%m-%d").replace(hour=hh, minute=mm)
        except ValueError:
            return None
        return d
    hh, mm = _hm(sch.get("time") or "09:00")
    base = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if mode == "daily":
        return base if base > now else base + timedelta(days=1)
    if mode == "weekly":
        target = sch.get("weekday", 0)
        ahead = (target - now.weekday()) % 7
        cand = base + timedelta(days=ahead)
        return cand if cand > now else cand + timedelta(days=7)
    if mode == "monthly":
        day = sch.get("day", 1)
        y, m = now.year, now.month
        for _ in range(3):
            try:
                cand = base.replace(year=y, month=m, day=day)
            except ValueError:          # e.g. day 31 in a short month → skip to next month
                cand = None
            if cand and cand > now:
                return cand
            m += 1
            if m > 12:
                m, y = 1, y + 1
        return None
    return None


def is_due(task: dict[str, Any], now: datetime | None = None) -> bool:
    """True when a recurring/one-off reminder's moment has arrived and it's still open."""
    if task.get("status") in ("completed", "cancelled"):
        return False
    now = now or datetime.now()
    sch = task.get("schedule") or {}
    if sch.get("mode", "none") == "none":
        return False
    nd = next_due(task, now - timedelta(minutes=1))
    return bool(nd and nd <= now)


# ---- run state + per-assignment checklist (pure helpers, unit-tested) ----
def start(task: dict[str, Any]) -> dict[str, Any]:
    """Begin running. Re-starting a finished task clears its progress."""
    if task.get("status") in ("completed", "cancelled"):
        task["done"] = []
    task["status"] = "running"
    return task


def set_assignment(task: dict[str, Any], profile_id: str, done: bool) -> dict[str, Any]:
    """Tick/untick one assigned profile. Only still-assigned profiles are kept,
    in assignment order, so progress stays consistent after edits."""
    doneset = set(task.get("done", []))
    pid = str(profile_id)
    if done:
        doneset.add(pid)
    else:
        doneset.discard(pid)
    task["done"] = [p for p in task.get("profiles", []) if p in doneset]
    return task


def progress(task: dict[str, Any]) -> tuple[int, int]:
    """(# completed assignments, # total assignments)."""
    profs = task.get("profiles", [])
    done = set(task.get("done", []))
    return sum(1 for p in profs if p in done), len(profs)
