from __future__ import annotations

import io
import json
import os
import secrets
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.fernet import Fernet, InvalidToken

from .credentials import get_proxy_password, set_proxy_password
from .profiles import PROFILE_ROOT, load_profile, profile_path, validate_profile, now_iso

MAGIC = b"T3BACKUP1"
ITERATIONS = 600_000


def _fernet(password: str, salt: bytes) -> Fernet:
    if len(password) < 10:
        raise ValueError("Use a backup password of at least 10 characters.")
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=ITERATIONS)
    import base64
    return Fernet(base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8"))))


def create_backup(profile_id: str, destination: str | Path, password: str) -> Path:
    """Create a password-encrypted archive of the profile configuration and local Firefox data."""
    load_profile(profile_id)
    folder = profile_path(profile_id)
    firefox_data = folder / "firefox-data"
    if any((firefox_data / name).exists() for name in ("parent.lock", ".parentlock", "lock")):
        raise RuntimeError("Close this Firefox profile before creating a full backup. Live browser databases must not be copied.")
    memory = io.BytesIO()
    with zipfile.ZipFile(memory, "w", zipfile.ZIP_DEFLATED) as archive:
        for item in folder.rglob("*"):
            if item.is_file() and item.name not in {"SingletonLock", "parent.lock", ".parentlock"}:
                archive.write(item, item.relative_to(folder).as_posix())
        proxy = load_profile(profile_id).get("settings", {}).get("proxy") or {}
        if proxy.get("password_ref"):
            secret = get_proxy_password(profile_id)
            if secret:
                archive.writestr("proxy-password.txt", secret)
    salt = secrets.token_bytes(16)
    encrypted = MAGIC + salt + _fernet(password, salt).encrypt(memory.getvalue())
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(encrypted)
    return target


def restore_backup(source: str | Path, password: str, new_name: str | None = None) -> dict[str, Any]:
    raw = Path(source).read_bytes()
    if not raw.startswith(MAGIC) or len(raw) < len(MAGIC) + 17:
        raise ValueError("This is not a Trickster 3 encrypted backup.")
    salt = raw[len(MAGIC):len(MAGIC) + 16]
    try:
        payload = _fernet(password, salt).decrypt(raw[len(MAGIC) + 16:])
    except (InvalidToken, ValueError) as exc:
        raise ValueError("Incorrect backup password or damaged backup.") from exc

    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        names = archive.namelist()
        if not names or any(Path(n).is_absolute() or ".." in Path(n).parts for n in names):
            raise ValueError("The backup contains unsafe paths.")
        profile_file = next((n for n in names if n == "profile.json"), None)
        if profile_file is None:
            raise ValueError("The backup does not contain a profile configuration.")
        data = json.loads(archive.read(profile_file).decode("utf-8"))
        proxy_password = archive.read("proxy-password.txt").decode("utf-8") if "proxy-password.txt" in names else None
        validate_profile(data)
        original_id = data["id"]
        restored_id = secrets.token_hex(6)
        data["id"] = restored_id
        if new_name and new_name.strip():
            data["name"] = new_name.strip()
        data["created_at"] = now_iso()
        data["updated_at"] = data["created_at"]
        data["sync"] = {"enabled": False, "revision": 0, "last_synced_at": None}
        for key in ("cloud_id", "cloud_stamp", "proxy_auth_status"):
            data.pop(key, None)
        if data.get("settings", {}).get("proxy"):
            data["settings"]["proxy"]["password_ref"] = restored_id if proxy_password else None
        validate_profile(data)

        PROFILE_ROOT.mkdir(parents=True, exist_ok=True)
        destination = profile_path(restored_id)
        staging = Path(tempfile.mkdtemp(prefix=".restore-", dir=PROFILE_ROOT))
        try:
            for name in names:
                if name.endswith("/") or name == "proxy-password.txt":
                    continue
                target = staging.joinpath(*Path(name).parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(name))
            (staging / "profile.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
            if destination.exists():
                raise FileExistsError("The new profile ID already exists; try restoring again.")
            staging.replace(destination)
            if proxy_password:
                set_proxy_password(restored_id, proxy_password)
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise
    return data
