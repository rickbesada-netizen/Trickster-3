from __future__ import annotations

import html
import ipaddress
import json
import os
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.robotparser import RobotFileParser


def _root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) / "Trickster3" if base else Path.home() / ".config" / "Trickster3")


def _jobs_path() -> Path:
    return _root() / "scraper-jobs.json"


def _results_path() -> Path:
    return _root() / "scraper-results"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None = None) -> str:
    return (value or _now()).isoformat()


def _validate_public_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Enter a full http:// or https:// website URL.")
    if parsed.username or parsed.password:
        raise ValueError("Website URLs must not contain embedded usernames or passwords.")
    host = parsed.hostname.encode("idna").decode("ascii")
    try:
        addresses = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError(f"Website host could not be resolved: {exc}") from exc
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0].split("%", 1)[0])
        if not ip.is_global:
            raise ValueError("For safety, scheduled scraping is limited to publicly routable websites.")
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", parsed.query, ""))


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = []
        self.text = []
        self.links = []
        self._in_title = False
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag.lower() == "title":
            self._in_title = True
        if tag.lower() in {"script", "style", "noscript", "svg"}:
            self._skip += 1
        if tag.lower() == "a" and attrs.get("href"):
            self.links.append(attrs["href"])

    def handle_endtag(self, tag):
        if tag.lower() == "title":
            self._in_title = False
        if tag.lower() in {"script", "style", "noscript", "svg"} and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        value = " ".join(data.split())
        if not value:
            return
        if self._in_title:
            self.title.append(value)
        if not self._skip:
            self.text.append(value)


def _robots_allowed(url: str) -> bool:
    parsed = urllib.parse.urlsplit(url)
    robots_url = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, "/robots.txt", "", ""))
    parser = RobotFileParser()
    parser.set_url(robots_url)
    request = urllib.request.Request(robots_url, headers={"User-Agent": "Trickster3ResearchBot/1.0"})
    opener = urllib.request.build_opener(_SafeRedirect)
    try:
        with opener.open(request, timeout=12) as response:
            data = response.read(256 * 1024).decode("utf-8", "replace")
        parser.parse(data.splitlines())
        return parser.can_fetch("Trickster3ResearchBot", url)
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403}:
            return False
        if exc.code == 404:
            return True
        raise RuntimeError(f"Could not read robots.txt: HTTP {exc.code}") from exc


def scrape(url: str, keywords: list[str] | None = None) -> dict:
    url = _validate_public_url(url)
    if not _robots_allowed(url):
        raise PermissionError("robots.txt does not allow this page to be scraped.")
    request = urllib.request.Request(url, headers={
        "User-Agent": "Trickster3ResearchBot/1.0 (+https://github.com/rickbesada-netizen/Trickster-3)",
        "Accept": "text/html,application/xhtml+xml",
    })
    opener = urllib.request.build_opener(_SafeRedirect)
    try:
        with opener.open(request, timeout=20) as response:
            content_type = response.headers.get_content_type()
            if content_type not in {"text/html", "application/xhtml+xml"}:
                raise ValueError(f"Expected an HTML page, received {content_type}.")
            body = response.read(2 * 1024 * 1024 + 1)
            if len(body) > 2 * 1024 * 1024:
                raise ValueError("Page exceeds the 2 MB scrape limit.")
            final_url = _validate_public_url(response.geturl())
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Website returned HTTP {exc.code}.") from exc
    parser = _PageParser()
    parser.feed(body.decode("utf-8", "replace"))
    text = "\n".join(parser.text)
    terms = [str(k).strip() for k in (keywords or []) if str(k).strip()]
    matches = [term for term in terms if term.casefold() in text.casefold()]
    links = []
    for link in parser.links:
        absolute = urllib.parse.urljoin(final_url, html.unescape(link))
        parsed = urllib.parse.urlsplit(absolute)
        if parsed.scheme in {"http", "https"} and parsed.hostname:
            links.append(absolute)
    return {
        "url": final_url,
        "fetched_at": _iso(),
        "title": " ".join(parser.title)[:500],
        "text": text[:100000],
        "links": links[:500],
        "keywords": terms,
        "keyword_matches": matches,
    }


def _read_jobs() -> list[dict]:
    try:
        value = json.loads(_jobs_path().read_text(encoding="utf-8"))
        rows = value.get("jobs", []) if isinstance(value, dict) else []
        return [row for row in rows if isinstance(row, dict)]
    except (OSError, ValueError, TypeError):
        return []


def _write_jobs(rows: list[dict]) -> None:
    _root().mkdir(parents=True, exist_ok=True)
    tmp = _jobs_path().with_suffix(".tmp")
    tmp.write_text(json.dumps({"schema_version": 1, "jobs": rows}, indent=2), encoding="utf-8")
    tmp.replace(_jobs_path())


def list_jobs() -> list[dict]:
    return sorted(_read_jobs(), key=lambda row: row.get("created_at", ""))


def add_job(name: str, url: str, interval_minutes: int = 60, keywords: list[str] | None = None) -> dict:
    name = name.strip()
    if not name or len(name) > 100:
        raise ValueError("Give this scheduled scrape a name (up to 100 characters).")
    if not isinstance(interval_minutes, int) or not 15 <= interval_minutes <= 10080:
        raise ValueError("Choose an interval between 15 minutes and 7 days.")
    url = _validate_public_url(url)
    terms = [str(k).strip()[:80] for k in (keywords or []) if str(k).strip()]
    if len(terms) > 30:
        raise ValueError("Use no more than 30 keyword filters.")
    job = {
        "id": uuid.uuid4().hex,
        "name": name,
        "url": url,
        "interval_minutes": interval_minutes,
        "keywords": terms,
        "enabled": True,
        "created_at": _iso(),
        "next_run_at": _iso(),
        "last_run_at": None,
        "last_status": "queued",
        "last_error": None,
        "last_result": None,
    }
    rows = _read_jobs()
    rows.append(job)
    _write_jobs(rows)
    return job


def update_job(job_id: str, **changes) -> dict:
    allowed = {"enabled", "interval_minutes", "name"}
    if set(changes) - allowed:
        raise ValueError("Unsupported scheduled-scrape setting.")
    rows = _read_jobs()
    for row in rows:
        if row.get("id") == job_id:
            if "interval_minutes" in changes:
                value = changes["interval_minutes"]
                if not isinstance(value, int) or not 15 <= value <= 10080:
                    raise ValueError("Interval must be between 15 minutes and 7 days.")
            if "name" in changes and (not str(changes["name"]).strip() or len(str(changes["name"])) > 100):
                raise ValueError("Invalid job name.")
            row.update(changes)
            if changes.get("enabled"):
                row["next_run_at"] = _iso()
            _write_jobs(rows)
            return row
    raise KeyError("Scheduled scrape not found.")


def delete_job(job_id: str) -> None:
    rows = _read_jobs()
    kept = [row for row in rows if row.get("id") != job_id]
    if len(kept) == len(rows):
        raise KeyError("Scheduled scrape not found.")
    _write_jobs(kept)


def run_job(job_id: str) -> dict:
    rows = _read_jobs()
    job = next((row for row in rows if row.get("id") == job_id), None)
    if job is None:
        raise KeyError("Scheduled scrape not found.")
    try:
        result = scrape(job["url"], job.get("keywords", []))
        _results_path().mkdir(parents=True, exist_ok=True)
        result_path = _results_path() / f"{job_id}-{int(time.time())}.json"
        result_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        job.update(last_run_at=_iso(), last_status="succeeded", last_error=None,
                   last_result=str(result_path), next_run_at=_iso(_now() + timedelta(minutes=int(job["interval_minutes"]))))
    except Exception as exc:
        job.update(last_run_at=_iso(), last_status="failed", last_error=str(exc),
                   next_run_at=_iso(_now() + timedelta(minutes=int(job["interval_minutes"]))))
        _write_jobs(rows)
        raise
    _write_jobs(rows)
    return result


def latest_result(job_id: str) -> dict | None:
    job = next((row for row in _read_jobs() if row.get("id") == job_id), None)
    path = Path(job.get("last_result", "")) if job and job.get("last_result") else None
    if not path or not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


_STOP = threading.Event()
_THREAD: threading.Thread | None = None
_RUN_LOCK = threading.Lock()


def _scheduler_loop() -> None:
    while not _STOP.wait(20):
        now = _now()
        for job in _read_jobs():
            if not job.get("enabled") or not _RUN_LOCK.acquire(blocking=False):
                continue
            try:
                due = datetime.fromisoformat(job.get("next_run_at") or _iso())
                if due <= now:
                    try:
                        run_job(job["id"])
                    except Exception:
                        pass
            except (ValueError, TypeError, KeyError):
                continue
            finally:
                _RUN_LOCK.release()


def start_scheduler() -> None:
    global _THREAD
    if _THREAD and _THREAD.is_alive():
        return
    _STOP.clear()
    _THREAD = threading.Thread(target=_scheduler_loop, name="TricksterScraperScheduler", daemon=True)
    _THREAD.start()


def stop_scheduler() -> None:
    _STOP.set()
