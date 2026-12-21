"""Trickster-2-compatible endpoints (/api/v2/<action>) so Clip Engine can use Trickster 3 profiles the same way:
ping, profile-open (optionally at a page), profile-close and profile-logins (which social sites each profile is
signed into, read from Firefox cookie names and expiry dates only, never values)."""
from __future__ import annotations

import shutil
import sqlite3
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from . import guard
from .launcher import open_firefox
from .profiles import list_profiles, load_profile, profile_path

# platform -> (cookie domain, cookie names that mean "signed in"); any one alive counts
PLATFORM_COOKIES = {
    "youtube": [("google.com", ("SID", "__Secure-1PSID")), ("youtube.com", ("LOGIN_INFO",))],
    "tiktok": [("tiktok.com", ("sessionid", "sid_tt"))],
    "instagram": [("instagram.com", ("sessionid",))],
    "x": [("x.com", ("auth_token",)), ("twitter.com", ("auth_token",))],
    "facebook": [("facebook.com", ("c_user",))],
}

_OPEN: dict[str, Any] = {}   # profile id -> Firefox process opened through this API
_LOCK = threading.Lock()


def _data_dir(profile: dict[str, Any]) -> Path:
    return profile_path(str(profile["id"])) / "firefox-data"


def states(rows, now: float | None = None) -> dict[str, str]:
    """rows: (host, name, expiry seconds or 0/None for a session cookie)."""
    now = time.time() if now is None else now
    out = {}
    for plat, specs in PLATFORM_COOKIES.items():
        alive = False
        for host, name, exp in rows:
            host = (host or "").lstrip(".").lower()
            for domain, names in specs:
                if name in names and (host == domain or host.endswith("." + domain)) and (not exp or exp > now):
                    alive = True
        out[plat] = "logged_in" if alive else "logged_out"
    return out


def logins(data_dir: Path) -> dict[str, str]:
    db = data_dir / "cookies.sqlite"
    if not db.is_file():
        return {p: "unknown" for p in PLATFORM_COOKIES}
    tmp = Path(tempfile.mkdtemp(prefix="t3_cookies_"))
    try:
        try:
            shutil.copyfile(db, tmp / "c.sqlite")
            wal = data_dir / "cookies.sqlite-wal"
            if wal.is_file():
                shutil.copyfile(wal, tmp / "c.sqlite-wal")
        except OSError:
            return {p: "unknown" for p in PLATFORM_COOKIES}
        try:
            con = sqlite3.connect(str(tmp / "c.sqlite"))
            try:
                rows = con.execute("select host, name, expiry from moz_cookies").fetchall()
            finally:
                con.close()
        except sqlite3.Error:
            return {p: "unknown" for p in PLATFORM_COOKIES}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # Firefox stores expiry in seconds (some versions in milliseconds)
    return states([(h, n, (e / 1000 if e and e > 10**11 else e)) for h, n, e in rows])


def _is_open(profile: dict[str, Any]) -> bool:
    try:
        return guard.in_use(_data_dir(profile))
    except Exception:  # noqa: BLE001
        return False


def handle(action: str, body: dict[str, Any]) -> Any:
    """Returns the "data" of a Trickster-2-style answer; raises ValueError/FileNotFoundError/RuntimeError on errors."""
    if action == "ping":
        return {"app": "Trickster 3", "profiles": len(list_profiles())}
    if action in ("profile-list", "profile-logins"):
        rows = []
        for p in list_profiles():
            d = {"no": p["id"], "profile_id": p["id"], "name": p.get("name"), "group": p.get("group"),
                 "client": None, "account": None, "is_open": _is_open(p)}
            if action == "profile-logins":
                d["logins"] = logins(_data_dir(p))
            rows.append(d)
        return {"list": rows, "total": len(rows)}
    if action == "profile-open":
        p = load_profile(str(body.get("profile_id") or ""))
        url = str(body.get("url") or "")
        if _is_open(p):
            raise RuntimeError("That Trickster 3 profile is already open in Firefox. Close its window and try again.")
        if url:
            if not url.startswith(("http://", "https://")):
                raise ValueError("Only http(s) pages can be opened.")
            p = dict(p, start_url=url)
        try:
            process = open_firefox(p)
        except FileNotFoundError as exc:   # Firefox itself is missing, not the profile
            raise RuntimeError(str(exc) or "Firefox isn't installed on this computer.") from None
        with _LOCK:
            _OPEN[p["id"]] = process
        return {"profile_id": p["id"], "pid": process.pid}
    if action == "profile-close":
        pid = str(body.get("profile_id") or "")
        with _LOCK:
            process = _OPEN.pop(pid, None)
        if process is not None:
            guard.stop_process(process)
        return {"profile_id": pid, "closed": process is not None}
    raise LookupError("Unknown endpoint")
