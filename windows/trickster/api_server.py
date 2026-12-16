from __future__ import annotations

import hmac
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

import keyring

from .launcher import open_firefox
from .profiles import create_profile, delete_profile, duplicate_profile, list_profiles, load_profile

SERVICE = "Trickster3.Automation"
ACCOUNT = "loopback-api-token"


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
                if path == "profiles":
                    p = create_profile(str(data.get("name", "")))
                    self.send_json(201, {"id": p["id"], "name": p["name"]}); return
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
