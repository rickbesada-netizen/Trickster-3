from __future__ import annotations

import json
import re
import secrets
import shutil
import os
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .credentials import delete_proxy_password

def _profile_root() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share")))
    return base / "Trickster3" / "Profiles"


PROFILE_ROOT = _profile_root()
TEMP_PROFILE_ROOT = Path(tempfile.gettempdir()) / "Trickster3" / "TemporaryProfiles"
PROFILE_ID = re.compile(r"^[a-zA-Z0-9_-]{1,80}$")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def profile_path(profile_id: str) -> Path:
    if not PROFILE_ID.fullmatch(profile_id):
        raise ValueError("Profile ID may contain only letters, numbers, underscores and hyphens.")
    return PROFILE_ROOT / profile_id


def validate_profile(data: dict[str, Any]) -> None:
    if data.get("schema_version") != 2 or data.get("engine") != "gecko":
        raise ValueError("Unsupported profile schema or engine.")
    if not PROFILE_ID.fullmatch(str(data.get("id", ""))):
        raise ValueError("Invalid profile ID.")
    if not str(data.get("name", "")).strip():
        raise ValueError("Profile name cannot be empty.")
    for section in ("settings", "privacy", "fingerprint"):
        if not isinstance(data.get(section), dict):
            raise ValueError(f"Profile is missing its {section} settings.")


def create_profile(name: str, profile_id: str | None = None, *, exist_ok: bool = False) -> dict[str, Any]:
    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Profile name cannot be empty.")
    identifier = profile_id or uuid.uuid4().hex[:12]
    folder = profile_path(identifier)
    folder.mkdir(parents=True, exist_ok=exist_ok)
    timestamp = now_iso()
    data: dict[str, Any] = {
        "schema_version": 2,
        "id": identifier,
        "name": clean_name,
        "group": "General",
        "engine": "gecko",
        "created_at": timestamp,
        "updated_at": timestamp,
        "template_id": None,
        "settings": {
            "user_agent": None,
            "accept_languages": "en-US,en",
            "locale": "en-US",
            "timezone_id": None,
            "geolocation": None,
            "screen": {"width": 1280, "height": 800, "device_scale_factor": 1, "touch": False, "mobile": False},
            "hardware": {"hardware_concurrency": None, "device_memory_gb": None},
            "proxy": None,
            "private_browsing": False,
        },
        "fingerprint": {
            "device_preset_id": None,
            "webgl_vendor": None,
            "webgl_renderer": None,
            "font_profile_id": None,
            "canvas_mode": "native",
            "audio_mode": "native",
            "webrtc_policy": "default",
        },
        "privacy": {
            "block_trackers": True,
            "block_third_party_cookies": True,
            "block_mixed_content": True,
            "permissions": {"camera": False, "microphone": False, "location": False, "notifications": False, "clipboard": False},
        },
        "sync": {"enabled": False, "revision": 0, "last_synced_at": None},
        "platform_fingerprints": {},
    }
    save_profile(data)
    return data


def save_profile(data: dict[str, Any]) -> None:
    validate_profile(data)
    folder = profile_path(str(data["id"]))
    folder.mkdir(parents=True, exist_ok=True)
    data["updated_at"] = now_iso()
    target = folder / "profile.json"
    # A unique temp name per write, so a stale or antivirus-locked .tmp from a
    # past run can't block the save with "Permission denied". Clean up on failure.
    fd, tmp_name = tempfile.mkstemp(prefix="profile.", suffix=".json.tmp", dir=str(folder))
    temporary = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(data, indent=2))
        os.replace(tmp_name, target)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def load_profile(profile_id: str) -> dict[str, Any]:
    path = profile_path(profile_id) / "profile.json"
    if not path.is_file():
        raise FileNotFoundError(f"No Trickster profile named {profile_id!r}.")
    data = json.loads(path.read_text(encoding="utf-8"))
    validate_profile(data)
    return data


def list_profiles() -> list[dict[str, Any]]:
    PROFILE_ROOT.mkdir(parents=True, exist_ok=True)
    profiles = []
    for file in PROFILE_ROOT.glob("*/profile.json"):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
            validate_profile(data)
            profiles.append(data)
        except (OSError, json.JSONDecodeError, ValueError):
            continue
    return sorted(profiles, key=lambda item: item.get("name", "").casefold())


def duplicate_profile(profile_id: str, new_name: str | None = None) -> dict[str, Any]:
    source = load_profile(profile_id)
    duplicate = json.loads(json.dumps(source))
    duplicate["id"] = uuid.uuid4().hex[:12]
    duplicate["name"] = (new_name or f"{source['name']} copy").strip()
    duplicate["created_at"] = now_iso()
    duplicate["updated_at"] = duplicate["created_at"]
    duplicate["sync"] = {"enabled": False, "revision": 0, "last_synced_at": None}
    for key in ("cloud_id", "cloud_stamp", "proxy_auth_status"):
        duplicate.pop(key, None)
    if duplicate.get("settings", {}).get("proxy"):
        duplicate["settings"]["proxy"]["password_ref"] = None
    for platform_config in duplicate.get("platform_fingerprints", {}).values():
        proxy = platform_config.get("settings", {}).get("proxy")
        if proxy:
            proxy["password_ref"] = None
    if duplicate.get("settings", {}).get("temporary"):
        duplicate["settings"]["temporary"] = False
    # A duplicate starts with fresh per-profile entropy while retaining the
    # selected device family/model. Canvas/audio modes remain native today.
    seed_records = [duplicate.get("fingerprint", {})]
    seed_records.extend(
        (duplicate.get("platform_fingerprints", {}).get(platform, {}).get("fingerprint") or {})
        for platform in ("windows", "macos", "android", "ios")
    )
    for record in seed_records:
        if "canvas_seed" in record:
            seed = secrets.randbelow(2_000_000_000) + 1
            record["canvas_seed"] = seed
            record["audio_seed"] = (seed * 1103515245 + 12345) % 2_000_000_000
    # A duplicate must not share live browser storage with its source.
    save_profile(duplicate)
    return duplicate


def delete_profile(profile_id: str, delete_browser_data: bool = True) -> None:
    folder = profile_path(profile_id)
    if not folder.exists():
        raise FileNotFoundError(f"No Trickster profile named {profile_id!r}.")
    for data_dir in (folder / "firefox-data", TEMP_PROFILE_ROOT / profile_id):
        if any((data_dir / name).exists() for name in ("parent.lock", ".parentlock", "lock")):
            raise RuntimeError("Close this profile's Firefox window before deleting it.")
    delete_proxy_password(profile_id)
    shutil.rmtree(TEMP_PROFILE_ROOT / profile_id, ignore_errors=True)
    if delete_browser_data:
        shutil.rmtree(folder)
    else:
        (folder / "profile.json").unlink(missing_ok=True)
        # Keep browser data only if the user explicitly asks; it is no longer listed.



def cleanup_temporary_profiles() -> int:
    """Remove temporary profiles left behind after Firefox has exited or the app crashed."""
    removed = 0
    for profile in list_profiles():
        if not profile.get("settings", {}).get("temporary"):
            continue
        data_dir = TEMP_PROFILE_ROOT / profile["id"]
        from .guard import in_use
        if in_use(data_dir):
            continue
        shutil.rmtree(data_dir, ignore_errors=True)
        delete_profile(profile["id"])
        removed += 1
    return removed


def export_profile(profile_id: str, destination: str | Path) -> Path:
    data = load_profile(profile_id)
    # Config exports are portable; never include local cloud or OS-vault references.
    for key in ("cloud_id", "cloud_stamp", "proxy_auth_status", "last_opened", "number"):
        data.pop(key, None)
    if data.get("settings", {}).get("proxy"):
        data["settings"]["proxy"]["password_ref"] = None
    for platform_config in data.get("platform_fingerprints", {}).values():
        proxy = platform_config.get("settings", {}).get("proxy")
        if proxy:
            proxy["password_ref"] = None
    data["sync"] = {"enabled": False, "revision": 0, "last_synced_at": None}
    # Browser databases/cookies are not included in plain JSON exports.
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return target


def _migrate_trickster2_profile(data: dict[str, Any]) -> dict[str, Any]:
    """Convert a legacy Chromium profile while retaining its complete source document."""
    import copy
    legacy = copy.deepcopy(data)
    raw = legacy.get("fingerprint") or legacy.get("fingerprint_config") or legacy.get("device") or legacy
    if not isinstance(raw, dict): raw = {}
    platform_text = str(raw.get("device_platform") or raw.get("platform") or legacy.get("platform") or "windows").lower()
    platform = "android" if "android" in platform_text else "ios" if "ios" in platform_text or "iphone" in platform_text else "macos" if "mac" in platform_text else "windows"
    device_class = str(raw.get("device_class") or ("phone" if platform in ("android", "ios") else "desktop"))
    viewport = raw.get("viewport") if isinstance(raw.get("viewport"), dict) else raw.get("screen")
    settings: dict[str, Any] = {}
    if isinstance(viewport, dict):
        settings["screen"] = {"width": int(viewport.get("width", 1280)), "height": int(viewport.get("height", 800)), "device_scale_factor": float(viewport.get("device_scale_factor", 1)), "touch": bool(viewport.get("touch", platform in ("android", "ios"))), "mobile": bool(viewport.get("mobile", platform in ("android", "ios")))}
    for key in ("locale", "timezone_id", "geolocation", "accept_languages"):
        if key in raw: settings[key] = copy.deepcopy(raw[key])
    hardware = {}
    for source, target in (("hardware_concurrency", "hardware_concurrency"), ("device_memory", "device_memory_gb")):
        if source in raw: hardware[target] = raw[source]
    if hardware: settings["hardware"] = hardware
    fingerprint = {key: copy.deepcopy(raw[key]) for key in ("webgl_vendor", "webgl_renderer", "fonts", "canvas_seed", "audio_seed", "canvas_mode", "audio_mode") if key in raw}
    fingerprint.update({"device_platform": platform, "device_class": device_class, "device_model": raw.get("device_model") or raw.get("label") or legacy.get("profile_id", "Imported T2 device"), "canvas_mode": fingerprint.get("canvas_mode", "native"), "audio_mode": fingerprint.get("audio_mode", "native"), "webrtc_policy": "default"})
    now = now_iso()
    return {"schema_version": 2, "id": str(legacy.get("id") or legacy.get("profile_id") or uuid.uuid4().hex[:12]), "name": str(legacy.get("name") or legacy.get("profile_id") or "Imported Trickster 2 profile")[:120], "group": str(legacy.get("group") or "General")[:80], "engine": "gecko", "created_at": now, "updated_at": now, "template_id": legacy.get("template_id"), "settings": {"user_agent": None, "accept_languages": settings.get("accept_languages", "en-US,en"), "locale": settings.get("locale", "en-US"), "timezone_id": settings.get("timezone_id"), "geolocation": settings.get("geolocation"), "screen": settings.get("screen", {"width": 1280, "height": 800, "device_scale_factor": 1, "touch": False, "mobile": False}), "hardware": settings.get("hardware", {}), "proxy": None, "private_browsing": False}, "fingerprint": {"device_preset_id": raw.get("profile_id") or raw.get("device_preset_id"), "webgl_vendor": fingerprint.get("webgl_vendor"), "webgl_renderer": fingerprint.get("webgl_renderer"), "font_profile_id": None, "canvas_mode": fingerprint["canvas_mode"], "audio_mode": fingerprint["audio_mode"], "webrtc_policy": "default"}, "privacy": {"block_trackers": True, "block_third_party_cookies": True, "block_mixed_content": True, "permissions": {"camera": False, "microphone": False, "location": False, "notifications": False, "clipboard": False}}, "sync": {"enabled": False, "revision": 0, "last_synced_at": None}, "platform_fingerprints": {platform: {"settings": settings, "fingerprint": fingerprint, "imported_from": "trickster2"}}, "legacy_trickster2": legacy}

def import_profile(source: str | Path, new_name: str | None = None, preserve_id: bool = False) -> dict[str, Any]:
    data = json.loads(Path(source).read_text(encoding="utf-8"))
    if data.get("schema_version") != 2 or data.get("engine") != "gecko":
        if not any(key in data for key in ("fingerprint", "fingerprint_config", "device", "profile_id")):
            validate_profile(data)
        data = _migrate_trickster2_profile(data)
    validate_profile(data)
    if preserve_id:
        if profile_path(data["id"]).exists():
            raise ValueError("A profile with this ID already exists. Import without preserving the ID to create a separate copy.")
    else:
        data["id"] = uuid.uuid4().hex[:12]
    if new_name:
        data["name"] = new_name.strip()
    data["created_at"] = now_iso()
    data["updated_at"] = data["created_at"]
    data["sync"] = {"enabled": False, "revision": 0, "last_synced_at": None}
    for key in ("cloud_id", "cloud_stamp", "proxy_auth_status"):
        data.pop(key, None)
    if data.get("settings", {}).get("proxy"):
        data["settings"]["proxy"]["password_ref"] = None
    for platform_config in data.get("platform_fingerprints", {}).values():
        proxy = platform_config.get("settings", {}).get("proxy")
        if proxy:
            proxy["password_ref"] = None
    if data.get("settings", {}).get("temporary"):
        data["settings"]["temporary"] = False
    save_profile(data)
    return data
