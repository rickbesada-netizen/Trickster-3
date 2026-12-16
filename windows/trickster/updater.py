from __future__ import annotations

import json
import platform
import re
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

from .version import BUILD_NUMBER

RELEASE_API = "https://api.github.com/repos/rickbesada-netizen/Trickster-3/releases/tags/desktop"


def latest_release(timeout: int = 8) -> dict[str, Any] | None:
    request = urllib.request.Request(RELEASE_API, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "Trickster-3-Updater",
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
        match = re.search(r"Build\s+(\d+)", data.get("body", ""), re.IGNORECASE)
        if not match:
            return None
        return {"build": int(match.group(1)), "assets": data.get("assets", []), "html_url": data.get("html_url")}
    except Exception:
        return None


def available_update() -> dict[str, Any] | None:
    release = latest_release()
    if not release or release["build"] <= BUILD_NUMBER:
        return None
    wanted = "Trickster-3-Setup.exe" if platform.system() == "Windows" else "Trickster-3-macOS.dmg"
    asset = next((a for a in release["assets"] if a.get("name") == wanted), None)
    if not asset:
        return None
    return {"build": release["build"], "asset": asset, "release_url": release["html_url"]}


def download_and_open(update: dict[str, Any]) -> Path:
    asset = update["asset"]
    filename = asset["name"]
    folder = Path.home() / "Downloads"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / filename
    request = urllib.request.Request(asset["browser_download_url"], headers={"User-Agent": "Trickster-3-Updater"})
    with urllib.request.urlopen(request, timeout=60) as response, target.open("wb") as output:
        while chunk := response.read(1024 * 1024):
            output.write(chunk)
    if platform.system() == "Windows":
        subprocess.Popen([str(target)], close_fds=True)
    elif platform.system() == "Darwin":
        subprocess.Popen(["open", str(target)])
    return target
