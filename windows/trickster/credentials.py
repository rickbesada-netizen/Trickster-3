from __future__ import annotations

import threading

import keyring

PROXY_SERVICE = "Trickster3.Proxy"   # where versions up to build 302 kept them all

_ONE_AT_A_TIME = threading.Lock()   # Windows' vault silently drops changes made at the same moment


def _own(profile_id: str) -> str:
    """Each profile has its own entry. Sharing one service is slow on Windows, because it moves the others around."""
    return f"{PROXY_SERVICE}/{profile_id}"


def get_proxy_password(profile_id: str) -> str | None:
    password = keyring.get_password(_own(profile_id), profile_id)
    return password if password is not None else keyring.get_password(PROXY_SERVICE, profile_id)


def set_proxy_password(profile_id: str, password: str) -> None:
    if password:
        with _ONE_AT_A_TIME:
            keyring.set_password(_own(profile_id), profile_id, password)
    else:
        delete_proxy_password(profile_id)


def delete_proxy_password(profile_id: str) -> None:
    for service in (_own(profile_id), PROXY_SERVICE):
        try:
            with _ONE_AT_A_TIME:
                keyring.delete_password(service, profile_id)
        except Exception:
            pass
