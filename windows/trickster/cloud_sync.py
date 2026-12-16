from __future__ import annotations

import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request
from importlib.resources import files
from typing import Any

import keyring

from .credentials import delete_proxy_password, set_proxy_password
from .profiles import PROFILE_ROOT, create_profile, list_profiles, save_profile

SERVICE = "Trickster3.Cloud"
CONFIG = json.loads(files("trickster").joinpath("cloud_config.json").read_text(encoding="utf-8"))


class CloudSyncError(RuntimeError):
    pass


class CloudSync:
    """Read-only import from the existing Trickster account. Never writes to Trickster 2."""

    def __init__(self) -> None:
        self.base = CONFIG["supabase_url"].rstrip("/")
        self.anon = CONFIG["supabase_anon_key"]

    def _get(self, key: str) -> str | None:
        try:
            return keyring.get_password(SERVICE, key)
        except Exception as exc:
            raise CloudSyncError(f"Windows/macOS credential vault is unavailable: {exc}") from exc

    def _set(self, key: str, value: str) -> None:
        try:
            keyring.set_password(SERVICE, key, value)
        except Exception as exc:
            raise CloudSyncError(f"Couldn't save the cloud session in the operating-system credential vault: {exc}") from exc

    def _delete(self, key: str) -> None:
        try:
            keyring.delete_password(SERVICE, key)
        except Exception:
            pass

    def signed_in(self) -> bool:
        return bool(self._get("refresh"))

    @property
    def email(self) -> str:
        return self._get("email") or ""

    def _request(self, path: str, payload: dict[str, Any] | None = None, token: str | None = None) -> Any:
        headers = {"apikey": self.anon, "Accept": "application/json", "User-Agent": "Trickster-3-Desktop"}
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(self.base + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read().decode("utf-8")
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            try:
                detail = json.loads(body)
                message = detail.get("message") or detail.get("msg") or detail.get("error_description") or detail.get("error")
            except Exception:
                message = body[:300]
            raise CloudSyncError(f"Cloud request failed ({exc.code}): {message or 'Unknown error'}") from exc
        except urllib.error.URLError as exc:
            raise CloudSyncError(f"Cloud connection failed: {exc.reason}") from exc

    def sign_in(self, email: str, password: str) -> None:
        session = self._request("/auth/v1/token?grant_type=password", {"email": email, "password": password})
        user = self._request("/auth/v1/user", token=session["access_token"])
        user_id = user["id"]
        memberships = self._request(
            "/rest/v1/memberships?select=org_id&user_id=eq." + urllib.parse.quote(user_id) + "&limit=1",
            token=session["access_token"],
        )
        if not memberships:
            raise CloudSyncError("This account has no Trickster organisation. Sign in on Trickster 2 for Windows once first.")
        self._set("access", session["access_token"])
        self._set("refresh", session["refresh_token"])
        self._set("email", email)
        self._set("org", memberships[0]["org_id"])

    def sign_out(self) -> None:
        for key in ("access", "refresh", "email", "org"):
            self._delete(key)

    def _token(self) -> str:
        token = self._get("access")
        if not token:
            raise CloudSyncError("Sign in to your Trickster account first.")
        return token

    def _call(self, path: str) -> Any:
        try:
            return self._request(path, token=self._token())
        except CloudSyncError as exc:
            if not str(exc).startswith("Cloud request failed (401)"):
                raise
        refresh = self._get("refresh")
        if not refresh:
            raise CloudSyncError("Your cloud session expired. Sign in again.")
        session = self._request("/auth/v1/token?grant_type=refresh_token", {"refresh_token": refresh})
        self._set("access", session["access_token"])
        self._set("refresh", session["refresh_token"])
        return self._request(path, token=session["access_token"])

    @staticmethod
    def _local_id(org: str, profile_name: str) -> str:
        return "cloud_" + hashlib.sha256(f"{org}/{profile_name}".encode()).hexdigest()[:32]

    @staticmethod
    def _proxy(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if not row:
            return None
        server = str(row.get("server") or "").strip()
        if not server or "your-proxy-host" in server:
            return None
        if "://" not in server:
            server = "http://" + server
        parsed = urllib.parse.urlsplit(server)
        scheme = parsed.scheme.lower()
        kind = "socks5" if scheme in ("socks5", "socks5h", "socks") else "socks4" if scheme == "socks4" else "http" if scheme in ("http", "https") else None
        if kind is None:
            raise CloudSyncError(f"Unsupported proxy protocol: {scheme}. The profile will not be switched to a direct connection.")
        if not parsed.hostname:
            raise CloudSyncError("The account contains a proxy without a valid hostname. Refusing to import it as a direct connection.")
        return {
            "type": kind, "host": parsed.hostname, "port": parsed.port or (443 if scheme == "https" else 8080),
            "username": row.get("username") or urllib.parse.unquote(parsed.username or "") or None,
            "password_ref": None,
        }

    def sync_profiles(self) -> dict[str, int]:
        org = self._get("org")
        if not org:
            raise CloudSyncError("Sign in first.")
        rows: list[dict[str, Any]] = []
        offset = 0
        while True:
            path = ("/rest/v1/browser_profiles?select=profile_id,config,proxy&org_id=eq."
                    + urllib.parse.quote(org) + f"&order=profile_id.asc&limit=500&offset={offset}")
            page = self._call(path)
            rows.extend(page)
            if len(page) < 500:
                break
            offset += len(page)

        local = {p["id"]: p for p in list_profiles()}
        added = updated = 0
        removed_file = PROFILE_ROOT / ".cloud-removed.json"
        try:
            removed = set(json.loads(removed_file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            removed = set()
        for row in rows:
            remote_name = str(row.get("profile_id") or "").strip()
            if not remote_name:
                continue
            identifier = self._local_id(org, remote_name)
            if identifier in removed:
                continue
            config = row.get("config") or {}
            proxy = self._proxy(row.get("proxy"))
            stamp_source = json.dumps({"name": remote_name, "config": config, "proxy": row.get("proxy")}, sort_keys=True)
            stamp = hashlib.sha256(stamp_source.encode()).hexdigest()
            profile = local.get(identifier)
            if profile is None:
                profile = create_profile(remote_name[:120], identifier)
                added += 1
            elif profile.get("cloud_stamp") == stamp:
                continue
            else:
                updated += 1

            profile["name"] = remote_name[:120]
            profile["group"] = str(config.get("group") or "General")[:80]
            profile["client"] = str(config.get("client") or "")
            start_url = str(config.get("start_url") or "")
            profile["start_url"] = start_url if start_url.startswith(("http://", "https://")) else ""
            profile["cloud_id"] = remote_name
            profile["cloud_stamp"] = stamp
            if row.get("proxy") and (row["proxy"].get("password") or row["proxy"].get("username")):
                profile["proxy_auth_status"] = "Credentials from the account are not applied by the desktop Firefox adapter yet."
            remote_proxy = row.get("proxy") or {}
            remote_server = str(remote_proxy.get("server") or "")
            embedded_password = urllib.parse.urlsplit(remote_server if "://" in remote_server else "http://" + remote_server).password
            remote_password = str(remote_proxy.get("password") or urllib.parse.unquote(embedded_password or ""))
            if proxy and proxy.get("type") == "http" and proxy.get("username") and remote_password:
                set_proxy_password(identifier, remote_password)
                proxy["password_ref"] = identifier
                profile.pop("proxy_auth_status", None)
            else:
                delete_proxy_password(identifier)
                if proxy and (remote_password or proxy.get("username")):
                    profile["proxy_auth_status"] = "Authenticated proxy details are present in the account, but this proxy type cannot use them in the desktop build."
                else:
                    profile.pop("proxy_auth_status", None)
            profile.setdefault("settings", {})["proxy"] = proxy
            profile.setdefault("sync", {}).update({"enabled": True})
            save_profile(profile)
        return {"added": added, "updated": updated, "total": len(rows)}

    def forget(self, profile_id: str) -> None:
        PROFILE_ROOT.mkdir(parents=True, exist_ok=True)
        path = PROFILE_ROOT / ".cloud-removed.json"
        try:
            removed = set(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            removed = set()
        removed.add(profile_id)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(sorted(removed), indent=2), encoding="utf-8")
        temporary.replace(path)
