from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROFILE_ROOT = Path.home() / "AppData" / "Local" / "Trickster3" / "Profiles"
PROFILE_ID = re.compile(r"^[a-zA-Z0-9_-]{1,80}$")


def profile_path(profile_id: str) -> Path:
    if not PROFILE_ID.fullmatch(profile_id):
        raise ValueError("Profile ID may contain only letters, numbers, underscores and hyphens.")
    return PROFILE_ROOT / profile_id


def create_profile(name: str, profile_id: str | None = None) -> dict[str, Any]:
    import uuid

    clean_name = name.strip()
    if not clean_name:
        raise ValueError("Profile name cannot be empty.")
    identifier = profile_id or uuid.uuid4().hex[:12]
    folder = profile_path(identifier)
    folder.mkdir(parents=True, exist_ok=False)
    data: dict[str, Any] = {
        "schema_version": 1,
        "id": identifier,
        "name": clean_name,
        "engine": "gecko",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "settings": {
            "user_agent": None,
            "accept_languages": "en-US,en",
            "proxy": None,
            "window": {"width": 1280, "height": 800},
            "private_browsing": False,
        },
    }
    save_profile(data)
    return data


def save_profile(data: dict[str, Any]) -> None:
    if data.get("schema_version") != 1 or data.get("engine") != "gecko":
        raise ValueError("Unsupported profile schema or browser engine.")
    folder = profile_path(str(data.get("id", "")))
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "profile.json"
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
    temporary.replace(target)


def load_profile(profile_id: str) -> dict[str, Any]:
    path = profile_path(profile_id) / "profile.json"
    if not path.is_file():
        raise FileNotFoundError(f"No Trickster profile named {profile_id!r}.")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or data.get("engine") != "gecko":
        raise ValueError("This profile uses an unsupported schema or engine.")
    return data


def list_profiles() -> list[dict[str, Any]]:
    PROFILE_ROOT.mkdir(parents=True, exist_ok=True)
    profiles = []
    for file in PROFILE_ROOT.glob("*/profile.json"):
        try:
            profiles.append(json.loads(file.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    return sorted(profiles, key=lambda item: item.get("name", "").casefold())
