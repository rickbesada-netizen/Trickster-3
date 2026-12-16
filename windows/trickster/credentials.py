from __future__ import annotations

import keyring

PROXY_SERVICE = "Trickster3.Proxy"


def get_proxy_password(profile_id: str) -> str | None:
    return keyring.get_password(PROXY_SERVICE, profile_id)


def set_proxy_password(profile_id: str, password: str) -> None:
    if password:
        keyring.set_password(PROXY_SERVICE, profile_id, password)
    else:
        delete_proxy_password(profile_id)


def delete_proxy_password(profile_id: str) -> None:
    try:
        keyring.delete_password(PROXY_SERVICE, profile_id)
    except keyring.errors.PasswordDeleteError:
        pass
