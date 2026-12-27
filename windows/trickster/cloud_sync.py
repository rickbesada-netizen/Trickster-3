from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from importlib.resources import files
from typing import Any, Callable

import keyring

from . import netfix
from .credentials import delete_proxy_password, set_proxy_password
from .profiles import PROFILE_ROOT, create_profile, list_profiles, load_profile, save_profile

SERVICE = "Trickster3.Cloud"
netfix.install()
CONFIG = json.loads(files("trickster").joinpath("cloud_config.json").read_text(encoding="utf-8"))


class CloudSyncError(RuntimeError):
    pass


class CloudSync:
    """Read-only import from the existing Trickster account. Never writes to Trickster 2."""

    def __init__(self) -> None:
        self.base = CONFIG["supabase_url"].rstrip("/")
        self.anon = CONFIG["supabase_anon_key"]
        self._access: str | None = None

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

    def _keep_session(self, session: dict[str, Any]) -> None:
        """Windows' vault refuses long values, so the hourly access token may only be kept in memory. The refresh token replaces it."""
        self._access = session["access_token"]
        self._set("refresh", session["refresh_token"])
        try:
            self._set("access", self._access)
        except CloudSyncError:
            self._delete("access")

    def signed_in(self) -> bool:
        return bool(self._get("refresh"))

    @property
    def email(self) -> str:
        return self._get("email") or ""

    def _request(self, path: str, payload: dict[str, Any] | None = None, token: str | None = None, method: str | None = None, extra_headers: dict[str, str] | None = None) -> Any:
        headers = {"apikey": self.anon, "Accept": "application/json", "User-Agent": "Trickster-3-Desktop"}
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if extra_headers:
            headers.update(extra_headers)
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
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
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            raise CloudSyncError("Couldn't reach your Trickster account (" + (str(getattr(exc, 'reason', '') or exc) or type(exc).__name__) + "). Check your internet connection, or whether StrictBlocker or a firewall is blocking Trickster 3, and try again.") from exc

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
        self._keep_session(session)
        self._set("email", email)
        self._set("org", memberships[0]["org_id"])
        self._set("user", user_id)

    def sign_out(self) -> None:
        self._access = None
        for key in ("access", "refresh", "email", "org", "user"):
            self._delete(key)

    # ---- writing to the account: My Computers and Team (same tables as Trickster 2) ----
    def _send(self, path: str, payload: Any = None, method: str = "POST", prefer: str | None = None) -> Any:
        headers = {"Prefer": prefer} if prefer else None
        try:
            return self._request(path, payload, token=self._token(), method=method, extra_headers=headers)
        except CloudSyncError as exc:
            if not str(exc).startswith("Cloud request failed (401)"):
                raise
        return self._request(path, payload, token=self._refresh(), method=method, extra_headers=headers)

    def org(self) -> str:
        org = self._get("org")
        if not org:
            raise CloudSyncError("Sign in to your Trickster account first.")
        return org

    def user_id(self) -> str:
        user = self._get("user")
        if not user:
            user = self._call("/auth/v1/user")["id"]
            self._set("user", user)
        return user

    # computers
    def report_device(self, device_id: str, name: str, open_profiles: list[str], version: str) -> None:
        self._send("/rest/v1/devices?on_conflict=org_id,device_id",
                   {"org_id": self.org(), "device_id": device_id, "name": name, "open_profiles": open_profiles,
                    "jobs_running": 0, "app_version": version},
                   prefer="resolution=merge-duplicates,return=minimal")

    def claim_commands(self, device_id: str) -> list[dict[str, Any]]:
        return self._send("/rest/v1/rpc/claim_commands", {"p_device": device_id}) or []

    def finish_command(self, command_id: str, ok: bool, message: str) -> None:
        self._send("/rest/v1/device_commands?id=eq." + urllib.parse.quote(command_id),
                   {"status": "done" if ok else "failed", "result": {"message": message},
                    "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                   method="PATCH", prefer="return=minimal")

    def list_devices(self) -> list[dict[str, Any]]:
        try:
            return self._send("/rest/v1/rpc/list_devices_status", {}) or []
        except CloudSyncError:
            return self._call("/rest/v1/devices?select=*&order=name.asc") or []

    def add_command(self, device_id: str, command: str, profile_id: str | None = None, args: dict[str, Any] | None = None) -> None:
        row: dict[str, Any] = {"org_id": self.org(), "device_id": device_id, "command": command}
        if profile_id:
            row["profile_id"] = profile_id
        if args:
            row["args"] = args
        self._send("/rest/v1/device_commands", row, prefer="return=minimal")

    def recent_commands(self, limit: int = 15) -> list[dict[str, Any]]:
        return self._call(f"/rest/v1/device_commands?select=*&order=created_at.desc&limit={int(limit)}") or []

    def remove_device(self, device_id: str) -> None:
        self._send("/rest/v1/devices?org_id=eq." + urllib.parse.quote(self.org()) + "&device_id=eq." + urllib.parse.quote(device_id),
                   method="DELETE", prefer="return=minimal")

    # team
    def members(self) -> list[dict[str, Any]]:
        org, me = self.org(), self.user_id()
        rows = self._call("/rest/v1/memberships?select=user_id,role&org_id=eq." + urllib.parse.quote(org)) or []
        ids = [r["user_id"] for r in rows]
        emails: dict[str, str] = {}
        if ids:
            for d in self._call("/rest/v1/user_directory?select=id,email&id=in.(" + ",".join(ids) + ")") or []:
                emails[d["id"]] = d.get("email") or ""
        return [{"user_id": r["user_id"], "email": emails.get(r["user_id"]) or "(unknown)", "role": r.get("role") or "staff",
                 "you": r["user_id"] == me} for r in rows]

    def my_role(self) -> str:
        me = self.user_id()
        rows = self._call("/rest/v1/memberships?select=role&user_id=eq." + urllib.parse.quote(me) + "&org_id=eq." + urllib.parse.quote(self.org()) + "&limit=1") or []
        return rows[0]["role"] if rows else "staff"

    def invites(self) -> list[dict[str, Any]]:
        return self._call("/rest/v1/invites?select=id,code,role,created_at,expires_at,used_by&org_id=eq."
                          + urllib.parse.quote(self.org()) + "&used_by=is.null&order=created_at.desc") or []

    def create_invite(self, role: str) -> str:
        if role not in ("admin", "staff"):
            raise CloudSyncError("Choose admin or staff.")
        import secrets
        code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
        expires = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 7 * 86400))
        self._send("/rest/v1/invites", {"org_id": self.org(), "code": code, "role": role, "created_by": self.user_id(),
                                        "expires_at": expires}, prefer="return=minimal")
        return code

    def delete_invite(self, invite_id: str) -> None:
        self._send("/rest/v1/invites?id=eq." + urllib.parse.quote(invite_id), method="DELETE", prefer="return=minimal")

    def set_role(self, user: str, role: str) -> None:
        if role not in ("admin", "staff"):
            raise CloudSyncError("Choose admin or staff.")
        self._send("/rest/v1/memberships?org_id=eq." + urllib.parse.quote(self.org()) + "&user_id=eq." + urllib.parse.quote(user),
                   {"role": role}, method="PATCH", prefer="return=minimal")

    def remove_member(self, user: str) -> None:
        self._send("/rest/v1/memberships?org_id=eq." + urllib.parse.quote(self.org()) + "&user_id=eq." + urllib.parse.quote(user),
                   method="DELETE", prefer="return=minimal")

    def join_team(self, code: str) -> str:
        result = self._send("/rest/v1/rpc/redeem_invite", {"invite_code": code.strip().upper()}) or {}
        if not result.get("ok"):
            raise CloudSyncError(result.get("message") or "That code didn't work.")
        rows = self._call("/rest/v1/memberships?select=org_id&user_id=eq." + urllib.parse.quote(self.user_id()) + "&limit=1") or []
        if rows:
            self._set("org", rows[0]["org_id"])
        return result.get("message") or "Joined the team."

    # ---- Managed accounts: track the client accounts you run (shared with Trickster 2) ----
    def managed_accounts(self) -> list:
        return self._call("/rest/v1/managed_accounts?select=*&order=client.asc,platform.asc&org_id=eq."
                          + urllib.parse.quote(self.org())) or []

    def add_managed_account(self, fields: dict) -> dict:
        row = {"org_id": self.org()}
        row.update(self._clean_managed(fields))
        out = self._send("/rest/v1/managed_accounts", row, prefer="return=representation")
        return out[0] if isinstance(out, list) and out else {}

    def update_managed_account(self, account_id: str, fields: dict) -> None:
        patch = self._clean_managed(fields)
        patch["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self._send("/rest/v1/managed_accounts?id=eq." + urllib.parse.quote(account_id),
                   patch, method="PATCH", prefer="return=minimal")

    def delete_managed_account(self, account_id: str) -> None:
        self._send("/rest/v1/managed_accounts?id=eq." + urllib.parse.quote(account_id),
                   method="DELETE", prefer="return=minimal")

    @staticmethod
    def _clean_managed(fields: dict) -> dict:
        allowed = ("client", "platform", "profile_ref", "twofa", "recovery_email_client", "status", "notes", "taken_on")
        out: dict = {}
        for key in allowed:
            if key not in fields:
                continue
            value = fields[key]
            if key == "recovery_email_client":
                out[key] = bool(value)
            elif key == "taken_on":
                out[key] = (str(value).strip() or None)
            else:
                out[key] = str(value or "").strip()[:400]
        return out

    def _token(self) -> str:
        token = self._access or self._get("access")
        return token or self._refresh()

    def _refresh(self) -> str:
        refresh = self._get("refresh")
        if not refresh:
            raise CloudSyncError("Sign in to your Trickster account first.")
        session = self._request("/auth/v1/token?grant_type=refresh_token", {"refresh_token": refresh})
        self._keep_session(session)
        return session["access_token"]

    def _call(self, path: str) -> Any:
        try:
            return self._request(path, token=self._token())
        except CloudSyncError as exc:
            if not str(exc).startswith("Cloud request failed (401)"):
                raise
        return self._request(path, token=self._refresh())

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

    def sync_profiles(self, progress: Callable[[str, int, int], None] = lambda stage, done, total: None) -> dict[str, int]:
        """Copies the profiles first, then their proxy passwords: the system's password vault is far slower than the rest.

        A profile only gets its cloud_stamp once it is complete, so an interrupted copy carries on next time.
        """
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
        added = updated = skipped = 0
        secrets: list[tuple[str, str, str, dict[str, Any]]] = []
        removed_file = PROFILE_ROOT / ".cloud-removed.json"
        try:
            removed = set(json.loads(removed_file.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            removed = set()
        for done, row in enumerate(rows):
            if done % 25 == 0:
                progress("profiles", done, len(rows))
            remote_name = str(row.get("profile_id") or "").strip()
            if not remote_name:
                continue
            identifier = self._local_id(org, remote_name)
            if identifier in removed:
                continue
            config = row.get("config") or {}
            try:
                proxy = self._proxy(row.get("proxy"))
            except (CloudSyncError, ValueError):   # leave it out rather than open it without its proxy, and carry on with the others
                skipped += 1
                continue
            stamp_source = json.dumps({"name": remote_name, "config": config, "proxy": row.get("proxy")}, sort_keys=True)
            stamp = hashlib.sha256(stamp_source.encode()).hexdigest()
            profile = local.get(identifier)
            if profile is None:
                profile = create_profile(remote_name[:120], identifier, exist_ok=True)
                added += 1
            elif profile.get("cloud_stamp") == stamp:
                continue
            else:
                updated += 1
            new = identifier not in local

            profile["name"] = remote_name[:120]
            profile["group"] = str(config.get("group") or "General")[:80]
            profile["client"] = str(config.get("client") or "")
            if "phone_number" in config:   # the TrickLine number linked to it in Trickster 2
                profile["phone_number"] = str(config.get("phone_number") or "")[:20]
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
                profile["proxy_auth_status"] = "The proxy password is still being copied from your account."
                profile.pop("cloud_stamp", None)
                secrets.append((identifier, remote_password, stamp, proxy))
            else:
                if not new:
                    delete_proxy_password(identifier)
                if proxy and (remote_password or proxy.get("username")):
                    profile["proxy_auth_status"] = "Authenticated proxy details are present in the account, but this proxy type cannot use them in the desktop build."
                else:
                    profile.pop("proxy_auth_status", None)
            profile.setdefault("settings", {})["proxy"] = proxy
            profile.setdefault("sync", {}).update({"enabled": True})
            save_profile(profile)

        if secrets:
            progress("passwords", 0, len(secrets))
            pool = ThreadPoolExecutor(8)
            try:
                for done, job in enumerate(as_completed([pool.submit(self._finish, *item) for item in secrets]), start=1):
                    job.result()
                    progress("passwords", done, len(secrets))
            finally:
                pool.shutdown(cancel_futures=True)
        return {"added": added, "updated": updated, "skipped": skipped, "total": len(rows)}

    @staticmethod
    def _finish(identifier: str, password: str, stamp: str, proxy: dict[str, Any]) -> None:
        try:
            if load_profile(identifier)["settings"].get("proxy") != proxy:
                return   # changed here in the meantime, so this password no longer belongs to it
            set_proxy_password(identifier, password)
            profile = load_profile(identifier)   # again: the vault is slow, and it may have been renamed or opened
        except FileNotFoundError:
            return
        if profile["settings"].get("proxy") != proxy:
            return
        profile["settings"]["proxy"]["password_ref"] = identifier
        profile["cloud_stamp"] = stamp
        profile.pop("proxy_auth_status", None)
        save_profile(profile)

    @staticmethod
    def _portable_profile(profile: dict[str, Any]) -> dict[str, Any]:
        """Keep all platform fingerprints while removing device-local secret references."""
        data = json.loads(json.dumps(profile))
        for key in ("cloud_stamp", "proxy_auth_status", "last_opened", "number", "cloud_id", "cloud_sync", "updated_at"):
            data.pop(key, None)
        proxy = data.get("settings", {}).get("proxy")
        if isinstance(proxy, dict):
            proxy.pop("password_ref", None)
        for platform in ("windows", "macos", "android", "ios"):
            config = data.get("platform_fingerprints", {}).get(platform, {})
            proxy = config.get("settings", {}).get("proxy")
            if isinstance(proxy, dict):
                proxy.pop("password_ref", None)
        data.setdefault("sync", {}).update({"enabled": True})
        return data

    @staticmethod
    def _content_hash(profile: dict[str, Any]) -> str:
        raw = json.dumps(profile, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def publish_profile(self, profile_id: str) -> dict[str, Any]:
        """Publish a full T3 profile with revision checks; never overwrite a concurrent edit."""
        org = self._get("org")
        if not org:
            raise CloudSyncError("Sign in first.")
        profile = load_profile(profile_id)
        portable = self._portable_profile(profile)
        digest = self._content_hash(portable)
        query = ("/rest/v1/trickster3_profiles?org_id=eq." + urllib.parse.quote(org)
                 + "&profile_id=eq." + urllib.parse.quote(profile_id))
        rows = self._call(query)
        if rows:
            remote = rows[0]
            base = profile.get("cloud_sync") or {}
            if int(base.get("revision", 0)) != int(remote["revision"]):
                if remote.get("content_hash") == digest:
                    return {"revision": int(remote["revision"]), "created": False, "unchanged": True}
                raise CloudSyncError("Sync conflict: this profile has changed on another device. Your local copy has been kept.")
            revision = int(remote["revision"]) + 1
            payload = {"profile_json": portable, "revision": revision, "content_hash": digest}
            self._request(query + "&revision=eq." + str(remote["revision"]), payload,
                          token=self._token(), method="PATCH",
                          extra_headers={"Prefer": "return=representation"})
        else:
            revision = 1
            payload = {"org_id": org, "profile_id": profile_id, "profile_json": portable,
                       "revision": revision, "content_hash": digest}
            self._request("/rest/v1/trickster3_profiles", payload, token=self._token(),
                          method="POST", extra_headers={"Prefer": "return=representation"})
        profile["cloud_sync"] = {"revision": revision, "content_hash": digest}
        save_profile(profile)
        return {"revision": revision, "created": not bool(rows), "unchanged": False}

    def pull_native_profiles(self) -> dict[str, int]:
        """Pull T3 profiles; keep local edits when both devices changed the same profile."""
        from .profiles import create_profile
        org = self._get("org")
        if not org:
            raise CloudSyncError("Sign in first.")
        path = ("/rest/v1/trickster3_profiles?select=profile_id,profile_json,revision,content_hash"
                "&org_id=eq." + urllib.parse.quote(org) + "&order=updated_at.asc&limit=500")
        rows = self._call(path)
        local = {p["id"]: p for p in list_profiles()}
        added = updated = conflicts = 0
        for row in rows:
            pid, remote = str(row.get("profile_id") or ""), row.get("profile_json")
            if not pid or not isinstance(remote, dict):
                continue
            current = local.get(pid)
            if current is None:
                imported = self._portable_profile(remote)
                imported["cloud_sync"] = {"revision": int(row["revision"]), "content_hash": row["content_hash"]}
                create_profile(str(imported.get("name") or "Synced profile"), pid)
                save_profile(imported)
                added += 1
                continue
            base = current.get("cloud_sync") or {}
            local_hash = self._content_hash(self._portable_profile(current))
            remote_hash = str(row.get("content_hash") or "")
            if local_hash == remote_hash:
                current["cloud_sync"] = {"revision": int(row["revision"]), "content_hash": remote_hash}
                save_profile(current)
                continue
            if not base or (local_hash != base.get("content_hash") and remote_hash != base.get("content_hash")):
                conflicts += 1
                continue
            if int(row["revision"]) > int(base.get("revision", 0)):
                imported = self._portable_profile(remote)
                imported["cloud_sync"] = {"revision": int(row["revision"]), "content_hash": remote_hash}
                # "last opened" is a local-only field (not synced); keep the
                # newest so a pull doesn't blank out a recent open on this PC.
                try:
                    newest = max(float(current.get("last_opened") or 0),
                                 float(imported.get("last_opened") or 0))
                    if newest:
                        imported["last_opened"] = newest
                except Exception:  # noqa: BLE001
                    pass
                save_profile(imported)
                updated += 1
        return {"added": added, "updated": updated, "conflicts": conflicts, "total": len(rows)}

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
