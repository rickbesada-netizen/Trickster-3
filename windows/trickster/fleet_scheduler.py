"""Local, operator-authorised fleet QA scheduler with Trickster 2 configuration names.

No campaign engagement, account actions, browser identity rotation or clip playback.
The local API is read-only for profile checks; endpoint checks are loopback-only.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MACHINE_WEIGHTS = (133, 133, 67, 67, 67, 67, 67, 67, 67, 67, 66, 66, 66)
PASS_OFFSETS = (0, 2, 4, 6)
ACTIVE_HOURS = 8
API_LIMIT = 3
ID = re.compile(r"^[a-zA-Z0-9_-]{1,80}$")
KINDS = {"profile_integrity", "privacy_regression", "local_endpoint"}
DEFAULT_CONFIG = {"machine_index": 0, "timezone": "Australia/Melbourne", "operating_hour": 11,
                  "api_url": "http://127.0.0.1:8765", "api_token": "", "profile_ids": [],
                  "campaigns": [{"id": "profile-integrity", "kind": "profile_integrity"}]}


def _atomic_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(value, out, indent=2, ensure_ascii=False)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def _exclusive_lock(path: Path):
    """Prevent two windows/processes from running or editing the same local fleet."""
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            if stream.tell() == 0:
                stream.write(b"0"); stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        stream.close()
        raise ValueError("Another Trickster window has the fleet active or is saving its configuration.") from exc
    return stream


def _text(config: dict) -> str:
    return json.dumps({**config, "api_token": ""}, indent=2, ensure_ascii=False)


def _local_url(value: str, *, base=False) -> str:
    if not isinstance(value, str):
        raise ValueError("Enter a loopback HTTP URL.")
    try:
        u = urllib.parse.urlsplit(value.strip())
        port = u.port
    except ValueError as exc:
        raise ValueError("Invalid loopback URL.") from exc
    if (u.scheme != "http" or u.hostname not in {"127.0.0.1", "localhost"}
            or not port or u.username or u.password or u.fragment or
            (base and (u.path not in ("", "/") or u.query))):
        raise ValueError("Use http://127.0.0.1:<port> for the local API or a local test endpoint.")
    return urllib.parse.urlunsplit(("http", f"127.0.0.1:{port}", "" if base else u.path or "/", u.query, ""))


def _string_id(value) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)) or not ID.fullmatch(str(value)):
        raise ValueError("Profile and campaign IDs must be letters, numbers, underscores or hyphens.")
    return str(value)


def validate_config(raw: str | dict) -> dict:
    try:
        c = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError as exc:
        raise ValueError("Invalid configuration JSON.") from exc
    if not isinstance(c, dict) or set(c) != set(DEFAULT_CONFIG):
        raise ValueError("Use machine_index, timezone, operating_hour, api_url, api_token, profile_ids and campaigns.")
    machine, hour = c["machine_index"], c["operating_hour"]
    if type(machine) is not int or not 0 <= machine < 13:
        raise ValueError("machine_index must be 0 through 12.")
    if type(hour) is not int or not 0 <= hour <= 23:
        raise ValueError("operating_hour must be 0 through 23.")
    try:
        if not isinstance(c["timezone"], str):
            raise ValueError
        ZoneInfo(c["timezone"])
    except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
        raise ValueError("Use a valid IANA timezone, e.g. Australia/Melbourne.") from exc
    url = _local_url(c["api_url"], base=True)
    token = c["api_token"]
    if not isinstance(token, str) or len(token) > 512 or any(ord(ch) < 32 for ch in token):
        raise ValueError("api_token must be a valid local API token or an empty string.")
    if not isinstance(c["profile_ids"], list):
        raise ValueError("profile_ids must be an ordered JSON array.")
    ids = [_string_id(v) for v in c["profile_ids"]]
    if len(ids) != len(set(ids)):
        raise ValueError("profile_ids must be unique.")
    if not isinstance(c["campaigns"], list):
        raise ValueError("campaigns must be an array of authorised QA jobs.")
    if len(c["campaigns"]) > 100:
        raise ValueError("Use at most 100 named QA campaigns per configuration.")
    campaigns = []
    seen = set()
    for item in c["campaigns"]:
        if not isinstance(item, dict) or item.get("kind") not in KINDS:
            raise ValueError("Each campaign must be a profile_integrity, privacy_regression or local_endpoint QA job. Legacy clip-playback campaigns cannot run here.")
        cid = _string_id(item.get("id"))
        if cid in seen:
            raise ValueError("Campaign IDs must be unique.")
        seen.add(cid)
        kind = item["kind"]
        allowed = {"id", "kind", "url", "expected_status", "expected_text"} if kind == "local_endpoint" else {"id", "kind"}
        if set(item) - allowed:
            raise ValueError(f"Unsupported settings in QA campaign {cid}.")
        job = {"id": cid, "kind": kind}
        if kind == "local_endpoint":
            code = item.get("expected_status", 200)
            phrase = item.get("expected_text", "")
            if type(code) is not int or not 200 <= code < 300 or not isinstance(phrase, str) or len(phrase) > 500:
                raise ValueError("Endpoint checks need a 2xx expected_status and optional expected_text up to 500 characters.")
            job.update(url=_local_url(item.get("url")), expected_status=code, expected_text=phrase)
        campaigns.append(job)
    return {"machine_index": machine, "timezone": c["timezone"], "operating_hour": hour,
            "api_url": url, "api_token": token, "profile_ids": ids, "campaigns": campaigns}


def profile_partition(profile_ids: list[str], index: int) -> list[str]:
    """Exact legacy allocation for 1000 IDs; proportional for other list lengths."""
    n = len(profile_ids)
    counts = [n * weight // 1000 for weight in MACHINE_WEIGHTS]
    remainder = n - sum(counts)
    ranked = sorted(range(13), key=lambda i: (-(n * MACHINE_WEIGHTS[i] % 1000), i))
    for i in ranked[:remainder]:
        counts[i] += 1
    offset = sum(counts[:index])
    return profile_ids[offset:offset + counts[index]]


def _check_id(pass_number, pid, job):
    revision = hashlib.sha256(json.dumps(job, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:12]
    return f"{pass_number}:{pid or '@local'}:{job['id']}:{revision}"


def operating_window(now: dt.datetime, timezone: str, hour: int) -> tuple[dt.datetime, dt.datetime]:
    """Use local start time and eight elapsed hours, including midnight/DST transitions."""
    zone = ZoneInfo(timezone)
    today = now.astimezone(zone).date()
    utc_now = now.astimezone(dt.timezone.utc)
    def start(day):
        return dt.datetime.combine(day, dt.time(hour), tzinfo=zone).astimezone(dt.timezone.utc)
    prior = start(today - dt.timedelta(days=1))
    current = start(today)
    if prior <= utc_now < prior + dt.timedelta(hours=ACTIVE_HOURS):
        selected = prior
    elif utc_now < current + dt.timedelta(hours=ACTIVE_HOURS):
        selected = current
    else:
        selected = start(today + dt.timedelta(days=1))
    return selected, selected + dt.timedelta(hours=ACTIVE_HOURS)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _request(url: str, token="", maximum=512 * 1024):
    # Never use environment proxies, forward credentials or follow redirects.
    headers = {"Accept": "application/json, text/plain, text/html"}
    if token:
        headers["Authorization"] = "Bearer " + token
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
    try:
        with opener.open(urllib.request.Request(url, headers=headers), timeout=5) as response:
            body = response.read(maximum + 1)
            if len(body) > maximum:
                raise ValueError("QA response exceeded its size limit.")
            return response.status, body
    except urllib.error.HTTPError as exc:
        raise ValueError(f"Local service returned HTTP {exc.code}.") from None
    except urllib.error.URLError:
        raise ValueError("Could not connect to the local service. Check the port and API.") from None


class LocalApiClient:
    def __init__(self, base: str, token: str):
        self.base, self.token = _local_url(base, base=True), token

    def get(self, path):
        _, body = _request(self.base + path, self.token, maximum=8 * 1024 * 1024)
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeError, ValueError) as exc:
            raise ValueError("Local API returned invalid JSON.") from exc

    def inventory(self) -> list[str]:
        hello = self.get("/health")
        if not isinstance(hello, dict) or hello.get("service") != "Trickster 3 local API" or not hello.get("ok"):
            raise ValueError("The configured API must be Trickster 3's local automation API.")
        rows = self.get("/profiles")
        if not isinstance(rows, list):
            raise ValueError("Invalid local profile inventory.")
        ids = [_string_id(row["id"]) for row in rows if isinstance(row, dict) and "id" in row]
        if len(ids) != len(set(ids)):
            raise ValueError("Local profile inventory contains duplicate IDs.")
        return ids

    def check(self, profile_id, campaign):
        kind = campaign["kind"]
        if kind == "local_endpoint":
            status, body = _request(campaign["url"], maximum=64 * 1024)
            if status != campaign["expected_status"] or campaign["expected_text"] not in body.decode("utf-8", "replace"):
                raise ValueError("Local endpoint response did not match the expected status or text.")
            return
        profile = self.get("/profiles/" + urllib.parse.quote(profile_id, safe=""))
        if (not isinstance(profile, dict) or profile.get("id") != profile_id or
                profile.get("schema_version") != 2 or profile.get("engine") != "gecko" or
                not isinstance(profile.get("name"), str) or not profile["name"].strip() or
                any(not isinstance(profile.get(section), dict) for section in ("settings", "privacy", "fingerprint"))):
            raise ValueError("Profile ID, Gecko engine or required configuration sections failed validation.")
        if kind == "privacy_regression":
            privacy = profile["privacy"]
            if not all(privacy.get(key) is True for key in ("block_trackers", "block_third_party_cookies", "block_mixed_content")):
                raise ValueError("One or more required privacy protections are disabled.")


class FleetController:
    def __init__(self, path: Path, *, client_factory=LocalApiClient, now=None):
        self.path = Path(path)
        self.ledger_path = self.path.with_name("fleet-qa-ledger.json")
        self.lock_path = self.path.with_suffix(".lock")
        self.client_factory = client_factory
        self.now = now or (lambda: dt.datetime.now(dt.timezone.utc))
        self._lock = threading.RLock()
        self._stopping = threading.Event()
        self._thread = None
        self._state = dict(active=False, phase="stopped", machine=None, assigned=0, pass_number=0,
                           running=0, completed=0, failed=0, last_error="", next_start=None)

    def _config(self):
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return validate_config(DEFAULT_CONFIG)
        return validate_config({**raw, "api_token": ""})

    def status(self):
        with self._lock:
            return dict(self._state)

    def read(self):
        with self._lock:
            return {"text": _text(self._config()), "status": self.status()}

    def _validated_edit(self, raw, expected):
        if _text(self._config()) != expected:
            raise ValueError("Fleet configuration changed. Close and reopen the editor.")
        return validate_config(raw)

    def save(self, raw, expected):
        with self._lock:
            if self._state["active"]:
                raise ValueError("Stop the fleet before editing its configuration.")
            stream = _exclusive_lock(self.lock_path)
            try:
                config = self._validated_edit(raw, expected)
                # A manually entered token is used only by Start; never write a bearer token to disk.
                _atomic_json(self.path, {**config, "api_token": ""})
                return self.read()
            finally:
                stream.close()

    def start(self, raw, expected, ensure_api):
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise ValueError("Fleet already active; stop it before restarting.")
            stream = _exclusive_lock(self.lock_path)
            try:
                config = self._validated_edit(raw, expected)
                if not config["campaigns"]:
                    raise ValueError("Add at least one authorised QA campaign before starting.")
                default_token = ensure_api(config["api_url"])
                client = self.client_factory(config["api_url"], config["api_token"] or default_token)
                inventory = client.inventory()
                explicit = config["profile_ids"]
                assigned = profile_partition(explicit, config["machine_index"]) if explicit else sorted(inventory)
                profile_jobs = any(job["kind"] != "local_endpoint" for job in config["campaigns"])
                missing = sorted(set(assigned) - set(inventory))
                if missing:
                    raise ValueError(f"{len(missing)} assigned profile IDs are absent from this computer. Check the common ordered list.")
                if profile_jobs and not assigned:
                    raise ValueError("This machine has no assigned local profiles. Check profile_ids and machine_index.")
                _atomic_json(self.path, {**config, "api_token": ""})
                self._stopping.clear()
                self._state.update(active=True, phase="waiting", machine=config["machine_index"], assigned=len(assigned),
                                   pass_number=0, running=0, completed=0, failed=0, last_error="", next_start=None)
                self._thread = threading.Thread(target=self._loop, args=(config, assigned, client, stream), daemon=True, name="TricksterFleetQA")
                self._thread.start()
            except BaseException:
                stream.close()
                self._state.update(active=False, phase="stopped", running=0)
                raise
            return self.read()

    def stop(self, *, wait=False):
        with self._lock:
            self._stopping.set()
            if self._state["active"]:
                self._state["phase"] = "stopping"
            thread = self._thread
        if wait and thread and thread is not threading.current_thread():
            thread.join(timeout=6)
        return self.status()

    def _set(self, **changes):
        with self._lock:
            self._state.update(changes)

    def _ledger(self):
        try:
            result = json.loads(self.ledger_path.read_text(encoding="utf-8"))
            if not isinstance(result, dict):
                raise ValueError("Invalid fleet QA ledger.")
            return result
        except FileNotFoundError:
            return {}

    def _loop(self, config, assigned, client, stream):
        try:
            while not self._stopping.is_set():
                now = self.now()
                start, end = operating_window(now, config["timezone"], config["operating_hour"])
                local_start = start.astimezone(ZoneInfo(config["timezone"]))
                day = local_start.date().isoformat()
                if now < start:
                    self._set(phase="waiting", pass_number=0, next_start=local_start.isoformat())
                    self._stopping.wait(min(30, max(0, (start - now).total_seconds())))
                    continue
                key = f"{day}:{config['machine_index']}:{config['operating_hour']}"
                ledger = self._ledger()
                oldest = (local_start.date() - dt.timedelta(days=14)).isoformat()
                ledger = {k: v for k, v in ledger.items() if k[:10] >= oldest}
                records = ledger.setdefault(key, {})
                if not isinstance(records, dict):
                    raise ValueError("Invalid fleet QA ledger records.")
                expected_checks = {_check_id(number, pid, job)
                                   for number in range(1, 5) for job in config["campaigns"]
                                   for pid in ([None] if job["kind"] == "local_endpoint" else assigned)}
                current_results = [records[k] for k in expected_checks if k in records]
                self._set(phase="running", next_start=None,
                          completed=current_results.count("succeeded"), failed=current_results.count("failed"))
                for number, offset in enumerate(PASS_OFFSETS, 1):
                    due = start + dt.timedelta(hours=offset)
                    if self._stopping.is_set() or self.now() >= end:
                        break
                    if self.now() < due:
                        self._set(phase="waiting", next_start=due.astimezone(ZoneInfo(config["timezone"])).isoformat())
                        while not self._stopping.is_set() and self.now() < due:
                            self._stopping.wait(min(30, max(0, (due - self.now()).total_seconds())))
                    if self._stopping.is_set() or self.now() >= end:
                        break
                    self._set(phase="running", pass_number=number, next_start=None)
                    tasks = [(pid, job) for job in config["campaigns"]
                             for pid in ([None] if job["kind"] == "local_endpoint" else assigned)]
                    # Only a small batch is submitted at a time; Stop prevents queued future work.
                    pending = [(pid, job) for pid, job in tasks if _check_id(number, pid, job) not in records]
                    with ThreadPoolExecutor(max_workers=API_LIMIT) as pool:
                        for i in range(0, len(pending), API_LIMIT):
                            if self._stopping.is_set() or self.now() >= end:
                                break
                            batch = pending[i:i + API_LIMIT]
                            futures = [(pid, job, pool.submit(self._check, client, pid, job, end)) for pid, job in batch]
                            for pid, job, future in futures:
                                outcome, error = future.result()
                                if outcome is None:
                                    continue
                                records[_check_id(number, pid, job)] = outcome
                                _atomic_json(self.ledger_path, ledger)
                                with self._lock:
                                    self._state["completed" if outcome == "succeeded" else "failed"] += 1
                                    if error:
                                        self._state["last_error"] = error
                if not self._stopping.is_set() and self.now() < end:
                    self._set(phase="idle", next_start=end.astimezone(ZoneInfo(config["timezone"])).isoformat())
                    self._stopping.wait(min(30, max(0, (end - self.now()).total_seconds())))
                    # Remain idle until the window ends, rather than repeatedly revisiting the ledger.
                    while not self._stopping.is_set() and self.now() < end:
                        self._stopping.wait(min(30, max(0, (end - self.now()).total_seconds())))
        except Exception as exc:
            self._set(last_error=str(exc))
        finally:
            stream.close()
            self._set(active=False, phase="stopped", running=0, next_start=None)

    def _check(self, client, pid, campaign, end):
        if self._stopping.is_set() or self.now() >= end:
            return None, ""
        with self._lock:
            self._state["running"] += 1
        try:
            client.check(pid, campaign)
            return "succeeded", ""
        except Exception as exc:
            return "failed", f"{campaign['id']} ({pid or 'local endpoint'}): {str(exc)[:300]}"
        finally:
            with self._lock:
                self._state["running"] -= 1
