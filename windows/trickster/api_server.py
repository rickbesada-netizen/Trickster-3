from __future__ import annotations

import hmac
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

import keyring

from .launcher import open_firefox
from .fleet import create_emulator, delete_emulator, discover_emulators, list_devices, remove_device, save_device, start_emulator, stop_emulator
from .scraper_scheduler import add_job, delete_job as delete_scrape_job, latest_result, list_jobs, run_job, update_job
from .site_automation import delete_plan as delete_site_plan, list_plans as list_site_plans, save_plan as save_site_plan
from .profiles import create_profile, delete_profile, duplicate_profile, list_profiles, load_profile

SERVICE = "Trickster3.Automation"
ACCOUNT = "loopback-api-token"
_TASKS: dict[str, dict] = {}
_TASK_LOCK = threading.Lock()


def _enqueue(action: str, data: dict) -> dict:
    task_id = secrets.token_hex(8)
    task = {"id": task_id, "action": action, "status": "queued", "result": None, "error": None}
    with _TASK_LOCK:
        _TASKS[task_id] = task

    def run():
        with _TASK_LOCK:
            task["status"] = "running"
        try:
            if action == "create_profile":
                profile = create_profile(str(data.get("name", "")))
                result = {"id": profile["id"], "name": profile["name"]}
            elif action == "duplicate_profile":
                profile = duplicate_profile(str(data["profile_id"]), data.get("name"))
                result = {"id": profile["id"], "name": profile["name"]}
            elif action == "delete_profile":
                delete_profile(str(data["profile_id"]))
                result = {"deleted": data["profile_id"]}
            elif action == "launch_profile":
                profile = load_profile(str(data["profile_id"]))
                process = open_firefox(profile)
                result = {"pid": process.pid, "profile_id": profile["id"]}
            else:
                raise ValueError("Unsupported task action.")
            with _TASK_LOCK:
                task["result"] = result
                task["status"] = "succeeded"
        except Exception as exc:
            with _TASK_LOCK:
                task["error"] = str(exc)
                task["status"] = "failed"

    threading.Thread(target=run, name=f"TricksterTask-{task_id}", daemon=True).start()
    return task


def _token() -> str:
    current = keyring.get_password(SERVICE, ACCOUNT)
    if current:
        return current
    value = secrets.token_urlsafe(36)
    keyring.set_password(SERVICE, ACCOUNT, value)
    return value


def start_api_server(port: int = 8765) -> tuple[ThreadingHTTPServer, str]:
    """Start a token-protected local API bound to loopback only."""
    token = _token()

    class Handler(BaseHTTPRequestHandler):
        server_version = "Trickster3LocalAPI/1.0"

        def log_message(self, _format, *_args):
            return

        def send_json(self, status: int, value):
            raw = json.dumps(value, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def authorized(self) -> bool:
            supplied = self.headers.get("Authorization", "")
            return hmac.compare_digest(supplied, "Bearer " + token)

        def body(self):
            length = int(self.headers.get("Content-Length", "0"))
            if length < 0 or length > 64 * 1024:
                raise ValueError("Request body is too large.")
            return json.loads(self.rfile.read(length).decode("utf-8")) if length else {}

        def do_GET(self):
            if not self.authorized():
                self.send_json(401, {"error": "Bearer token required"}); return
            path = urlparse(self.path).path.strip("/")
            if path == "health":
                self.send_json(200, {"ok": True, "service": "Trickster 3 local API"}); return
            if path == "profiles":
                self.send_json(200, [{"id": p["id"], "name": p["name"], "group": p.get("group", "General"),
                    "engine": "gecko", "proxy_configured": bool(p.get("settings", {}).get("proxy"))} for p in list_profiles()]); return
            if path == "fleet/devices":
                self.send_json(200, list_devices()); return
            if path == "fleet/android/emulators":
                rows, error = discover_emulators()
                self.send_json(200, {"devices": rows, "error": error}); return
            if path == "scraper/jobs":
                self.send_json(200, list_jobs()); return
            if path == "site-qa/plans":
                self.send_json(200, list_site_plans()); return
            if path.startswith("scraper/jobs/") and path.endswith("/result"):
                job_id = path.split("/")[2]
                self.send_json(200, latest_result(job_id) or {}); return
            if path == "tasks":
                with _TASK_LOCK:
                    self.send_json(200, list(_TASKS.values()))
                return
            if path.startswith("tasks/"):
                task_id = path.split("/", 1)[1]
                with _TASK_LOCK:
                    task = _TASKS.get(task_id)
                    self.send_json(200 if task else 404, task or {"error": "Task not found"})
                return
            if path.startswith("profiles/"):
                profile_id = unquote(path.split("/", 1)[1])
                try:
                    p = load_profile(profile_id)
                    proxy = p.get("settings", {}).get("proxy")
                    if proxy:
                        proxy.pop("password_ref", None)
                    self.send_json(200, p)
                except FileNotFoundError:
                    self.send_json(404, {"error": "Profile not found"})
                return
            self.send_json(404, {"error": "Route not found"})

        def do_POST(self):
            if not self.authorized():
                self.send_json(401, {"error": "Bearer token required"}); return
            try:
                data = self.body()
                path = urlparse(self.path).path.strip("/")
                if path == "fleet/devices":
                    rows = save_device(data)
                    self.send_json(201, rows); return
                if path == "fleet/android/emulators/create":
                    name = str(data.get("name", ""))
                    create_emulator(name, str(data.get("system_image", "")), str(data.get("device", "pixel_8")))
                    self.send_json(201, {"created": name}); return
                if path == "fleet/android/emulators/start":
                    name = str(data.get("name", ""))
                    process = start_emulator(name)
                    self.send_json(202, {"started": name, "pid": process.pid}); return
                if path == "fleet/android/emulators/stop":
                    serial = str(data.get("serial", ""))
                    stop_emulator(serial)
                    self.send_json(200, {"stopped": serial}); return
                if path == "fleet/android/emulators/delete":
                    name = str(data.get("name", ""))
                    delete_emulator(name)
                    self.send_json(200, {"deleted": name}); return
                if path == "profiles":
                    p = create_profile(str(data.get("name", "")))
                    self.send_json(201, {"id": p["id"], "name": p["name"]}); return
                if path == "site-qa/plans":
                    plan = save_site_plan(data)
                    self.send_json(201, plan); return
                if path.startswith("site-qa/plans/") and path.endswith("/save"):
                    plan_id = path.split("/")[2]
                    plan = save_site_plan(data, plan_id)
                    self.send_json(200, plan); return
                if path == "scraper/jobs":
                    terms = data.get("keywords", [])
                    if isinstance(terms, str): terms = [part.strip() for part in terms.split(",") if part.strip()]
                    job = add_job(str(data.get("name", "")), str(data.get("url", "")), int(data.get("interval_minutes", 60)), terms)
                    self.send_json(201, job); return
                if path.startswith("scraper/jobs/"):
                    parts = path.split("/")
                    job_id = parts[2]
                    if len(parts) == 4 and parts[3] == "run":
                        self.send_json(200, run_job(job_id)); return
                    if len(parts) == 4 and parts[3] == "toggle":
                        self.send_json(200, update_job(job_id, enabled=bool(data.get("enabled")))); return
                if path == "tasks":
                    action = str(data.get("action", ""))
                    if action not in {"create_profile", "duplicate_profile", "delete_profile", "launch_profile"}:
                        self.send_json(400, {"error": "Unsupported task action"}); return
                    task = _enqueue(action, data)
                    self.send_json(202, task); return
                if path.startswith("profiles/"):
                    parts = path.split("/")
                    profile_id = unquote(parts[1])
                    if len(parts) == 3 and parts[2] == "duplicate":
                        p = duplicate_profile(profile_id, data.get("name"))
                        self.send_json(201, {"id": p["id"], "name": p["name"]}); return
                    if len(parts) == 3 and parts[2] == "launch":
                        p = load_profile(profile_id)
                        process = open_firefox(p)
                        self.send_json(202, {"pid": process.pid, "profile_id": profile_id}); return
                self.send_json(404, {"error": "Route not found"})
            except FileNotFoundError:
                self.send_json(404, {"error": "Profile not found"})
            except Exception as exc:
                self.send_json(400, {"error": str(exc)})

        def do_DELETE(self):
            if not self.authorized():
                self.send_json(401, {"error": "Bearer token required"}); return
            path = urlparse(self.path).path.strip("/")
            if path.startswith("site-qa/plans/"):
                plan_id = path.split("/", 2)[2]
                try:
                    delete_site_plan(plan_id)
                    self.send_json(200, {"deleted": plan_id})
                except KeyError:
                    self.send_json(404, {"error": "Site QA plan not found"})
                return
            if path.startswith("scraper/jobs/"):
                job_id = path.split("/", 2)[2]
                try:
                    delete_scrape_job(job_id)
                    self.send_json(200, {"deleted": job_id})
                except KeyError:
                    self.send_json(404, {"error": "Scheduled scrape not found"})
                return
            if path.startswith("fleet/devices/"):
                device_id = unquote(path.split("/", 2)[2])
                try:
                    self.send_json(200, remove_device(device_id))
                except ValueError as exc:
                    self.send_json(400, {"error": str(exc)})
                return
            if path.startswith("profiles/"):
                profile_id = unquote(path.split("/", 1)[1])
                try:
                    delete_profile(profile_id)
                    self.send_json(200, {"deleted": profile_id})
                except FileNotFoundError:
                    self.send_json(404, {"error": "Profile not found"})
                return
            self.send_json(404, {"error": "Route not found"})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="Trickster3LocalAPI", daemon=True).start()
    return server, token
