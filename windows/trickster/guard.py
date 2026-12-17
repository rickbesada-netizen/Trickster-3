"""Keeps the StrictBlocker filter on while a profile is open.

Each open profile is watched. If its filter settings are changed, or an add-on that can take over the
connection (such as a VPN add-on) is switched on, the profile is closed. It only ever looks at
Trickster's own profile folders, so the person's normal Firefox is never affected.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

from . import content_filter

CHANGED = "the StrictBlocker filter was changed"
RULES = "StrictBlocker now blocks more sites"
ADDON = "an add-on that can bypass the StrictBlocker filter was turned on"
_PREF = re.compile(r'^user_pref\("(network\.proxy\.(?:type|autoconfig_url))", (.*)\);\s*$', re.M)

#: Called with (profile name, reason) when a profile is closed. The app sets this to show a message.
on_closed: Callable[[str, str], None] | None = None
_open: dict[int, "Watch"] = {}
_lock = threading.Lock()


def _stamp(path: Path) -> int:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return 0


def _bypass_addons(data_dir: Path) -> list[str]:
    """Add-ons that are on and allowed to control the connection."""
    try:
        addons = json.loads((data_dir / "extensions.json").read_text(encoding="utf-8")).get("addons", [])
    except (OSError, ValueError, AttributeError):
        return []
    found = []
    for addon in addons:
        if not isinstance(addon, dict) or addon.get("type") != "extension" or not addon.get("active"):
            continue
        if addon.get("location") in ("app-builtin", "app-system-defaults", "app-system-addons", "app-builtin-addons"):
            continue   # Firefox's own parts
        if "proxy" in ((addon.get("userPermissions") or {}).get("permissions") or []):
            found.append(str(addon.get("id", "")))
    return found


def remove_bypass_addons(data_dir: Path) -> None:
    """Run before opening. Otherwise a profile with a VPN add-on would open and close forever."""
    for addon_id in _bypass_addons(data_dir):
        if re.fullmatch(r"[A-Za-z0-9@{}._-]+", addon_id):
            (data_dir / "extensions" / f"{addon_id}.xpi").unlink(missing_ok=True)


class Watch:
    def __init__(self, name: str, data_dir: Path, filter_url: str, alive: Callable[[], bool], close: Callable[[], None]) -> None:
        self.name, self.data_dir, self.filter_url = name, data_dir, filter_url
        self.alive, self.close = alive, close
        self.prefs = data_dir / "prefs.js"
        self.first = _stamp(self.prefs)   # the file from last time, until Firefox writes a new one
        self.reason: str | None = None
        self.rules: content_filter.Rules | None = None   # what this window was opened with
        self.next_report = 0.0

    def problem(self) -> str | None:
        if _bypass_addons(self.data_dir):
            return ADDON
        if _stamp(self.prefs) in (0, self.first):
            return None
        try:
            values = dict(_PREF.findall(self.prefs.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            return None   # Firefox is saving the file right now
        try:
            url = json.loads(values.get("network.proxy.autoconfig_url", '""'))
        except ValueError:
            url = ""
        return None if values.get("network.proxy.type") == "2" and url == self.filter_url else CHANGED

    def report(self) -> str | None:
        """Every 10 seconds: tells StrictBlocker the filter is on, and picks up stricter rules."""
        if self.rules is None or time.monotonic() < self.next_report:
            return None
        if content_filter.your_rules().stricter_than(self.rules):
            return RULES   # checked again next second, then the profile closes
        content_filter.tell_strictblocker(self.data_dir)
        self.next_report = time.monotonic() + 10
        return None

    def run(self, every: float = 1.0) -> None:
        bad = 0
        try:
            while self.alive():
                found = self.problem() or self.report()
                bad = bad + 1 if found else 0
                if bad >= 2:   # twice in a row, so a half-saved file never closes anything
                    self.reason = found
                    self.close()
                    if on_closed:
                        on_closed(self.name, found or CHANGED)
                    return
                time.sleep(every)
        finally:
            with _lock:
                _open.pop(id(self), None)


def watch(profile: dict[str, Any], data_dir: Path, filter_url: str, first: int, alive, close, rules=None) -> Watch:
    item = Watch(str(profile.get("name", "Profile")), data_dir, filter_url, alive, close)
    item.first, item.rules = first, rules
    with _lock:
        _open[id(item)] = item
    threading.Thread(target=item.run, name="strictblocker-guard", daemon=True).start()
    return item


def open_count() -> int:
    with _lock:
        return len(_open)


def close_all() -> None:
    """Profiles never stay open without the watcher, so they close together with Trickster."""
    with _lock:
        items = list(_open.values())
    threads = [threading.Thread(target=item.close, daemon=True) for item in items]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(15)


def stop_process(process: subprocess.Popen) -> None:
    """Asks Firefox to close so it can save, then insists."""
    if process.poll() is not None:
        return
    def ask(force: bool) -> None:
        if os.name == "nt":   # Firefox runs as several processes there
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", *(["/F"] if force else [])], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
        elif force:
            process.kill()
        else:
            process.terminate()
    ask(False)
    try:
        process.wait(5)
    except subprocess.TimeoutExpired:
        ask(True)
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            pass


def in_use(data_dir: Path) -> bool:
    """Whether Firefox has this profile open now. The lock file can stay behind, so test the lock itself."""
    lock = data_dir / ("parent.lock" if os.name == "nt" else ".parentlock")
    if not lock.exists():
        return False
    try:
        with lock.open("r+b") as handle:   # on Windows, Firefox lets nobody else open it
            if os.name != "nt":
                import fcntl
                fcntl.lockf(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except FileNotFoundError:
        return False
    except OSError:
        return True
