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


_STATE_LOCK = threading.RLock()
_RUNNING: set[str] = set()
_STOP = threading.Event()
_THREAD: threading.Thread | None = None
_CONFIG_FIELDS = ("id", "name", "url", "interval_minutes", "keywords", "enabled")


def _read_state() -> dict:
    try:
        value = json.loads(_jobs_path().read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("Invalid scheduler configuration.")
        return {"active": value.get("active", True) is not False,
                "jobs": [row for row in value.get("jobs", []) if isinstance(row, dict)]}
    except FileNotFoundError:
        return {"active": True, "jobs": []}


def _read_jobs() -> list[dict]:
    return _read_state()["jobs"]


def _write_state(rows: list[dict], active: bool) -> None:
    _root().mkdir(parents=True, exist_ok=True)
    tmp = _jobs_path().with_suffix(".tmp")
    tmp.write_text(json.dumps({"schema_version": 1, "active": active, "jobs": rows}, indent=2), encoding="utf-8")
    tmp.replace(_jobs_path())


def _write_jobs(rows: list[dict]) -> None:
    _write_state(rows, _read_state()["active"])


def list_jobs() -> list[dict]:
    with _STATE_LOCK:
        return sorted(_read_jobs(), key=lambda row: row.get("created_at", ""))


def _settings(name, url, interval_minutes, keywords, enabled=True, *, previous=None) -> dict:
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
        raise ValueError("Give this scheduled scrape a name (up to 100 characters).")
    if type(interval_minutes) is not int or not 15 <= interval_minutes <= 10080:
        raise ValueError("Choose an interval between 15 minutes and 7 days.")
    if not isinstance(url, str):
        raise ValueError("Website URL must be a string.")
    if not previous or url != previous.get("url"):
        url = _validate_public_url(url)
    if not isinstance(keywords, list) or any(not isinstance(k, str) for k in keywords):
        raise ValueError("Keywords must be a JSON array of strings.")
    terms = [k.strip()[:80] for k in keywords if k.strip()]
    if len(terms) > 30:
        raise ValueError("Use no more than 30 keyword filters.")
    if type(enabled) is not bool:
        raise ValueError("Enabled must be true or false.")
    return {"name": name.strip(), "url": url, "interval_minutes": interval_minutes,
            "keywords": terms, "enabled": enabled}


def _new_job(settings: dict) -> dict:
    return {"id": uuid.uuid4().hex, **settings, "created_at": _iso(), "next_run_at": _iso(),
            "last_run_at": None, "last_status": "queued", "last_error": None, "last_result": None}


def add_job(name: str, url: str, interval_minutes: int = 60, keywords: list[str] | None = None) -> dict:
    job = _new_job(_settings(name, url, interval_minutes, keywords or []))
    with _STATE_LOCK:
        rows = _read_jobs()
        rows.append(job)
        _write_jobs(rows)
    return job


def update_job(job_id: str, **changes) -> dict:
    allowed = {"enabled", "interval_minutes", "name"}
    if set(changes) - allowed:
        raise ValueError("Unsupported scheduled-scrape setting.")
    with _STATE_LOCK:
        rows = _read_jobs()
        for row in rows:
            if row.get("id") == job_id:
                if "interval_minutes" in changes:
                    value = changes["interval_minutes"]
                    if type(value) is not int or not 15 <= value <= 10080:
                        raise ValueError("Interval must be between 15 minutes and 7 days.")
                if "name" in changes and (not str(changes["name"]).strip() or len(str(changes["name"])) > 100):
                    raise ValueError("Invalid job name.")
                if "enabled" in changes and type(changes["enabled"]) is not bool:
                    raise ValueError("Enabled must be true or false.")
                row.update(changes)
                if changes.get("enabled"):
                    row["next_run_at"] = _iso()
                _write_jobs(rows)
                return row
    raise KeyError("Scheduled scrape not found.")


def delete_job(job_id: str) -> None:
    with _STATE_LOCK:
        rows = _read_jobs()
        kept = [row for row in rows if row.get("id") != job_id]
        if len(kept) == len(rows):
            raise KeyError("Scheduled scrape not found.")
        _write_jobs(kept)


def _config_text(rows: list[dict]) -> str:
    editable = [{key: row[key] for key in _CONFIG_FIELDS if key in row} for row in rows]
    return json.dumps({"schema_version": 1, "jobs": editable}, indent=2, ensure_ascii=False)


def scheduler_status() -> dict:
    with _STATE_LOCK:
        state = _read_state()
        rows = state["jobs"]
        enabled = sum(bool(row.get("enabled")) for row in rows)
        return {"active": state["active"], "scheduled": len(rows), "enabled": enabled,
                "paused": len(rows) - enabled, "running": len(_RUNNING),
                "completed": sum(row.get("last_status") == "succeeded" for row in rows),
                "failed": sum(row.get("last_status") == "failed" for row in rows)}


def fleet_config_read() -> dict:
    with _STATE_LOCK:
        return {"text": _config_text(_read_jobs()), "status": scheduler_status()}


def fleet_config_save(text: str, expected_text: str, *, start: bool = False) -> dict:
    """Validate the complete editable JSON before saving; never replace live result metadata."""
    try:
        config = json.loads(text)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Invalid configuration JSON: {exc}") from exc
    if (not isinstance(config, dict) or set(config) != {"schema_version", "jobs"}
            or type(config["schema_version"]) is not int or config["schema_version"] != 1
            or not isinstance(config["jobs"], list)):
        raise ValueError("Use Trickster 3's schema_version 1 and jobs array. Legacy campaign configuration is not supported.")
    with _STATE_LOCK:
        state = _read_state()
        if _config_text(state["jobs"]) != expected_text:
            raise ValueError("Website schedules changed elsewhere. Close and reopen Fleet Schedule before editing again.")
        previous = {row["id"]: row for row in state["jobs"]}
        rows = []
        seen = set()
        for number, item in enumerate(config["jobs"], 1):
            try:
                if not isinstance(item, dict) or set(item) - set(_CONFIG_FIELDS):
                    raise ValueError("Only id, name, url, interval_minutes, keywords and enabled are supported.")
                job_id = item.get("id")
                old = None
                if job_id is not None:
                    if not isinstance(job_id, str) or job_id not in previous or job_id in seen:
                        raise ValueError("Use an existing unique job id, or omit id for a new job.")
                    seen.add(job_id)
                    old = previous[job_id]
                settings = _settings(item.get("name"), item.get("url"), item.get("interval_minutes", 60),
                                     item.get("keywords", []), item.get("enabled", True), previous=old)
                row = {**old, **settings} if old else _new_job(settings)
                if old and (old.get("url") != settings["url"] or old.get("keywords") != settings["keywords"]):
                    row.update(last_run_at=None, last_status="queued", last_error=None, last_result=None, next_run_at=_iso())
                elif old and (old.get("interval_minutes") != settings["interval_minutes"] or (settings["enabled"] and not old.get("enabled"))):
                    row["next_run_at"] = _iso()
                rows.append(row)
            except ValueError as exc:
                raise ValueError(f"Job {number}: {exc}") from exc
        if start and not any(row.get("enabled") for row in rows):
            raise ValueError("Add at least one enabled website job before starting the fleet.")
        _write_state(rows, True if start else state["active"])
        return fleet_config_read()


def set_fleet_active(active: bool) -> dict:
    """Pause future scheduled jobs without cancelling an in-flight request or disabling individual jobs."""
    with _STATE_LOCK:
        state = _read_state()
        _write_state(state["jobs"], active)
        return scheduler_status()


def run_job(job_id: str, *, scheduled: bool = False) -> dict | None:
    with _STATE_LOCK:
        state = _read_state()
        job = next((row for row in state["jobs"] if row.get("id") == job_id), None)
        if scheduled and (not state["active"] or not job or not job.get("enabled")):
            return None
        if job is None:
            raise KeyError("Scheduled scrape not found.")
        if scheduled and datetime.fromisoformat(job.get("next_run_at") or _iso()) > _now():
            return None
        if job_id in _RUNNING:
            if scheduled:
                return None
            raise RuntimeError("This job is already running.")
        _RUNNING.add(job_id)
    result = None
    failure = None
    try:
        result = scrape(job["url"], job.get("keywords", []))
        _results_path().mkdir(parents=True, exist_ok=True)
        result_path = _results_path() / f"{job_id}-{int(time.time())}.json"
        result_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception as exc:
        failure = exc
    finally:
        with _STATE_LOCK:
            try:
                rows = _read_jobs()
                current = next((row for row in rows if row.get("id") == job_id), None)
                if current and current.get("url") == job.get("url") and current.get("keywords") == job.get("keywords"):
                    current.update(last_run_at=_iso(), last_status="failed" if failure else "succeeded",
                                   last_error=str(failure) if failure else None,
                                   next_run_at=_iso(_now() + timedelta(minutes=int(current["interval_minutes"]))))
                    if not failure:
                        current["last_result"] = str(result_path)
                    _write_jobs(rows)
            finally:
                _RUNNING.discard(job_id)
    if failure:
        raise failure
    return result


def latest_result(job_id: str) -> dict | None:
    with _STATE_LOCK:
        job = next((row for row in _read_jobs() if row.get("id") == job_id), None)
    path = Path(job.get("last_result", "")) if job and job.get("last_result") else None
    if not path or not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _scheduler_loop() -> None:
    while not _STOP.wait(20):
        try:
            state = _read_state()
        except (OSError, ValueError, TypeError):
            continue
        if not state["active"]:
            continue
        for job in state["jobs"]:
            if _STOP.is_set():
                return
            try:
                run_job(job["id"], scheduled=True)
            except Exception:
                pass


def start_scheduler() -> None:
    global _THREAD
    if _THREAD and _THREAD.is_alive():
        return
    _STOP.clear()
    _THREAD = threading.Thread(target=_scheduler_loop, name="TricksterScraperScheduler", daemon=True)
    _THREAD.start()


def stop_scheduler() -> None:
    _STOP.set()
