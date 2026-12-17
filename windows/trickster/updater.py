from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import subprocess
import urllib.request
from pathlib import Path
from typing import Any

from .version import BUILD_NUMBER

RELEASE_API = "https://api.github.com/repos/rickbesada-netizen/Trickster-3/releases/tags/desktop"


class UpdateError(Exception):
    """A problem worth showing to the person, in plain words."""


def latest_release(timeout: int = 8) -> dict[str, Any]:
    request = urllib.request.Request(RELEASE_API, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "Trickster-3-Updater",
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise UpdateError("Couldn't check for updates. Check your internet connection and try again.") from exc
    match = re.search(r"Build\s+(\d+)", data.get("body") or "", re.IGNORECASE)
    if not match:
        raise UpdateError("Couldn't read the newest version. Try again in a few minutes.")
    return {"build": int(match.group(1)), "assets": data.get("assets", []), "html_url": data.get("html_url")}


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
        with urllib.request.urlopen(request, timeout=60) as response, partial.open("wb") as output:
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


def open_installer(path: Path) -> None:
    if platform.system() == "Windows":
        # The installer needs administrator approval. Only this way of opening it shows that prompt.
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif platform.system() == "Darwin":
        subprocess.Popen(["open", str(path)])
