from __future__ import annotations

import base64
import hashlib
import hmac
import secrets

import keyring

SERVICE = "Trickster3.AppLock"
ACCOUNT = "pin"
ITERATIONS = 600_000


def has_app_pin() -> bool:
    return bool(keyring.get_password(SERVICE, ACCOUNT))


def set_app_pin(pin: str) -> None:
    if len(pin) < 6:
        raise ValueError("The app PIN must contain at least 6 characters.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, ITERATIONS)
    keyring.set_password(SERVICE, ACCOUNT, base64.b64encode(salt + digest).decode("ascii"))


def verify_app_pin(pin: str) -> bool:
    stored = keyring.get_password(SERVICE, ACCOUNT)
    if not stored:
        return False
    try:
        raw = base64.b64decode(stored, validate=True)
        salt, expected = raw[:16], raw[16:]
        actual = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, ITERATIONS)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def remove_app_pin() -> None:
    try:
        keyring.delete_password(SERVICE, ACCOUNT)
    except Exception:
        pass
