from __future__ import annotations

import hashlib
import json
import os
import threading
from pathlib import Path

import keyring

PROXY_SERVICE = "Trickster3.Proxy"   # where versions up to build 302 kept them all
SHARED_SERVICE = f"{PROXY_SERVICE}/shared"

_ONE_AT_A_TIME = threading.Lock()   # Windows' vault silently drops changes made at the same moment

# Windows Credential Manager only has room for so much. Keeping a copy of the
# proxy password for every profile filled it up at around a thousand profiles
# ("CredWrite: Not enough memory resources"), even though they all shared one
# password. Now each DIFFERENT password is stored once, and every profile just
# notes which one it uses in proxy-passwords.json (a name, never the password).


def _own(profile_id: str) -> str:
    """Older builds' entry: one per profile."""
    return f"{PROXY_SERVICE}/{profile_id}"


def _key_for(password: str) -> str:
    return hashlib.sha256(("trickster3-proxy:" + password).encode()).hexdigest()[:24]


def _pointers_file() -> Path:
    from .profiles import PROFILE_ROOT   # here, not at the top: profiles imports this module
    return PROFILE_ROOT / "proxy-passwords.json"


def _read_pointers() -> dict[str, str]:
    try:
        return json.loads(_pointers_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_pointers(pointers: dict[str, str]) -> None:
    path = _pointers_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(pointers, indent=0, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)


def _forget_old(profile_id: str) -> None:
    for service in (_own(profile_id), PROXY_SERVICE):
        try:
            keyring.delete_password(service, profile_id)
        except Exception:
            pass


def get_proxy_password(profile_id: str) -> str | None:
    key = _read_pointers().get(profile_id)
    if key:
        password = keyring.get_password(SHARED_SERVICE, key)
        if password is not None:
            return password
    password = keyring.get_password(_own(profile_id), profile_id)
    return password if password is not None else keyring.get_password(PROXY_SERVICE, profile_id)


def set_proxy_password(profile_id: str, password: str) -> None:
    if not password:
        delete_proxy_password(profile_id)
        return
    key = _key_for(password)
    with _ONE_AT_A_TIME:
        if keyring.get_password(SHARED_SERVICE, key) != password:
            keyring.set_password(SHARED_SERVICE, key, password)
        pointers = _read_pointers()
        old = pointers.get(profile_id)
        pointers[profile_id] = key
        _write_pointers(pointers)
        _forget_old(profile_id)                # frees the space the old per-profile copy used
        if old and old != key and old not in pointers.values():
            try:
                keyring.delete_password(SHARED_SERVICE, old)
            except Exception:
                pass


def delete_proxy_password(profile_id: str) -> None:
    with _ONE_AT_A_TIME:
        pointers = _read_pointers()
        key = pointers.pop(profile_id, None)
        if key is not None:
            _write_pointers(pointers)
            if key not in pointers.values():   # nobody else uses that password any more
                try:
                    keyring.delete_password(SHARED_SERVICE, key)
                except Exception:
                    pass
        _forget_old(profile_id)
