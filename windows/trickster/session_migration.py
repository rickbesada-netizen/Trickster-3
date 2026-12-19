"""Migrate a closed Trickster 2 Chromium profile's cookies into Trickster 3 Firefox.

This is deliberately a local, same-Windows-device operation: Chromium's cookie
values may be protected by Windows DPAPI/App-Bound Encryption. Playwright asks
the installed Chromium build to read its own profile, rather than attempting to
decrypt the database or sending credentials to a server.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any


def _firefox_same_site(value: Any) -> int:
    # Firefox moz_cookies: 0=none, 1=lax, 2=strict.
    return {"None": 0, "Lax": 1, "Strict": 2}.get(str(value), 0)


def migrate_chromium_cookies(
    source_user_data: str | Path,
    target_firefox_data: str | Path,
    chromium_executable: str | Path,
    *,
    profile_directory: str = "Default",
) -> dict[str, int]:
    """Copy cookies from one closed T2 Chromium profile to one closed T3 Firefox profile.

    The caller must supply T2's profiles/user_data/<profile_id> directory and
    T3's firefox-data directory. Neither browser may be using these folders.
    """
    source = Path(source_user_data).resolve()
    target = Path(target_firefox_data).resolve()
    executable = Path(chromium_executable).resolve()
    if not source.is_dir():
        raise FileNotFoundError(f"Trickster 2 browser data was not found: {source}")
    if not executable.is_file():
        raise FileNotFoundError(f"Trickster Chromium was not found: {executable}")
    if not target.is_dir():
        target.mkdir(parents=True, exist_ok=True)
    if any((target / n).exists() for n in ("parent.lock", ".parentlock", "lock")):
        raise RuntimeError("Close the Trickster 3 profile before migrating sessions.")
    if (source / "SingletonLock").exists():
        raise RuntimeError("Close the Trickster 2 profile before migrating sessions.")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("The Trickster migration component requires its bundled Playwright package.") from exc

    # Launching Chromium with its own profile lets Chromium itself unwrap cookies
    # using the Windows account that protected them.
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(source),
            executable_path=str(executable),
            headless=True,
            args=[f"--profile-directory={profile_directory}", "--disable-extensions"],
        )
        try:
            cookies = context.cookies()
        finally:
            context.close()

    db = target / "cookies.sqlite"
    connection = sqlite3.connect(db)
    try:
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS moz_cookies (
                id INTEGER PRIMARY KEY, originAttributes TEXT NOT NULL DEFAULT '',
                name TEXT, value TEXT, host TEXT, path TEXT, expiry INTEGER,
                lastAccessed INTEGER, creationTime INTEGER, isSecure INTEGER,
                isHttpOnly INTEGER, inBrowserElement INTEGER DEFAULT 0,
                sameSite INTEGER DEFAULT 0, rawSameSite INTEGER DEFAULT 0,
                schemeMap INTEGER DEFAULT 0, isPartitioned INTEGER DEFAULT 0
            )
        """)
        # Firefox schema varies slightly by release. We only touch the standard
        # columns present in supported Firefox/GeckoView cookie databases.
        columns = {row[1] for row in connection.execute("PRAGMA table_info(moz_cookies)")}
        required = {"name", "value", "host", "path", "expiry", "lastAccessed", "creationTime", "isSecure", "isHttpOnly"}
        if not required.issubset(columns):
            raise RuntimeError("The target Gecko cookie database has an unsupported schema.")
        inserted = 0
        skipped_partitioned = 0
        now_us = int(time.time() * 1_000_000)
        for cookie in cookies:
            # Do not mark a cookie partitioned while dropping its partition key.
            if cookie.get("partitionKey") and "partitionKey" not in columns:
                skipped_partitioned += 1
                continue
            expiry = int(cookie.get("expires", -1))
            if expiry == -1:
                # Firefox uses a far-future expiry for session cookies only when
                # persistent; session cookies are kept as session cookies here.
                expiry = 0
            host = str(cookie.get("domain") or "")
            if not host:
                continue
            values = {
                "originAttributes": "",
                "name": str(cookie.get("name") or ""),
                "value": str(cookie.get("value") or ""),
                "host": host,
                "path": str(cookie.get("path") or "/"),
                "expiry": expiry,
                "lastAccessed": now_us,
                "creationTime": now_us + inserted,
                "isSecure": int(bool(cookie.get("secure"))),
                "isHttpOnly": int(bool(cookie.get("httpOnly"))),
                "inBrowserElement": 0,
                "sameSite": _firefox_same_site(cookie.get("sameSite")),
                "rawSameSite": _firefox_same_site(cookie.get("sameSite")),
                "schemeMap": 0,
                "isPartitioned": int(bool(cookie.get("partitionKey"))),
            }
            if cookie.get("partitionKey") and "partitionKey" in columns:
                values["partitionKey"] = str(cookie["partitionKey"])
            names = [key for key in values if key in columns]
            # Replace the same cookie identity on repeat imports, preserving other cookies.
            connection.execute(
                "DELETE FROM moz_cookies WHERE originAttributes=? AND name=? AND host=? AND path=?",
                (values["originAttributes"], values["name"], values["host"], values["path"]),
            )
            placeholders = ",".join("?" for _ in names)
            connection.execute(
                f"INSERT INTO moz_cookies ({','.join(names)}) VALUES ({placeholders})",
                [values[key] for key in names],
            )
            inserted += 1
        connection.commit()
        return {"cookies_read": len(cookies), "cookies_imported": inserted, "cookies_skipped_partitioned": skipped_partitioned}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
