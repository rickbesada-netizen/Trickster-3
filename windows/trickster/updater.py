from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import ssl
import subprocess
import urllib.request
from pathlib import Path
from typing import Any

from .version import BUILD_NUMBER


def _ssl_context():
    """SSL context that can verify GitHub's certificate in the packaged app.
    Without a bundled CA store, urlopen fails with
    'CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate'.
    certifi ships a CA bundle that PyInstaller bundles with the exe."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        return ssl.create_default_context()


_SSL = _ssl_context()

RELEASE_API = "https://api.github.com/repos/rickbesada-netizen/Trickster-3/releases/tags/desktop"


class UpdateError(Exception):
    """A problem worth showing to the person, in plain words."""


def latest_release(timeout: int = 8) -> dict[str, Any]:
    request = urllib.request.Request(RELEASE_API, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "Trickster-3-Updater",
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=_SSL) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise UpdateError("Couldn't check for updates. Check your internet connection and try again.") from exc
    build = _build_of(data, timeout)
    if build is None:
        raise UpdateError("Couldn't read the newest version. Try again in a few minutes.")
    return {"build": build, "assets": data.get("assets", []), "html_url": data.get("html_url")}


def _build_of(release: dict[str, Any], timeout: int) -> int | None:
    """The newest build number. The release's latest.json says it outright; the
    title ("... Build 377") and notes ("Build 377" or "build: 3.0.377") are fallbacks,
    since the notes' wording has changed before and broke this check."""
    for asset in release.get("assets", []):
        if asset.get("name") == "latest.json":
            try:
                req = urllib.request.Request(asset["browser_download_url"], headers={"User-Agent": "Trickster-3-Updater"})
                with urllib.request.urlopen(req, timeout=timeout, context=_SSL) as response:
                    return int(json.loads(response.read().decode("utf-8"))["build"])
            except Exception:
                break
    for text in (release.get("name") or "", release.get("body") or ""):
        match = (re.search(r"build\W+\d+\.\d+\.(\d+)", text, re.IGNORECASE)
                 or re.search(r"build\s*:?\s*(\d+)\b", text, re.IGNORECASE))
        if match:
            return int(match.group(1))
    return None


def available_update() -> dict[str, Any] | None:
    """The newer build, or None when this is the newest. Raises UpdateError if it can't tell."""
    release = latest_release()
    if release["build"] <= BUILD_NUMBER:
        return None
    wanted = "Trickster-3-Setup.exe" if platform.system() == "Windows" else "Trickster-3-macOS.dmg"
    asset = next((a for a in release["assets"] if a.get("name") == wanted), None)
    if not asset:
        raise UpdateError("The new version is still being published. Try again in a few minutes.")
    return {"build": release["build"], "asset": asset, "release_url": release["html_url"]}


def download(update: dict[str, Any], folder: Path | None = None) -> Path:
    """Downloads the installer and checks it is complete and matches what GitHub published."""
    asset = update["asset"]
    folder = folder or Path.home() / "Downloads"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / asset["name"]
    partial = target.with_name(target.name + ".part")
    digest = hashlib.sha256()
    request = urllib.request.Request(asset["browser_download_url"], headers={"User-Agent": "Trickster-3-Updater"})
    try:
        with urllib.request.urlopen(request, timeout=60, context=_SSL) as response, partial.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
                digest.update(chunk)
        expected = (asset.get("digest") or "").removeprefix("sha256:")
        if partial.stat().st_size != asset["size"] or (expected and digest.hexdigest() != expected):
            raise UpdateError("The download was incomplete. Try again.")
        partial.replace(target)
    except UpdateError:
        raise
    except Exception as exc:
        raise UpdateError(f"Couldn't download the update: {exc}") from exc
    finally:
        partial.unlink(missing_ok=True)
    return target


def _forget_packaged_settings() -> None:
    """The installer is started from this packaged app, inherits its settings, and
    passes them on to the new Trickster it opens at the end. Those settings point
    at THIS copy's temporary folder, which is gone by then, so the new one crashed
    with "Failed to load Python DLL ... _MEI...\\python312.dll". Clear them first."""
    for key in list(os.environ):
        if key.upper().startswith(("_PYI", "_MEI")):
            os.environ.pop(key, None)
    os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"


def open_installer(path: Path) -> None:
    _forget_packaged_settings()
    if platform.system() == "Windows":
        # The installer needs administrator approval. Only this way of opening it shows that prompt.
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif platform.system() == "Darwin":
        subprocess.Popen(["open", str(path)])
