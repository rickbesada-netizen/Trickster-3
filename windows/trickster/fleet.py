from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import uuid
from datetime import datetime, timezone
from pathlib import Path


def _root() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) / "Trickster3" if base else Path.home() / ".config" / "Trickster3")


def _inventory_path() -> Path:
    return _root() / "fleet-devices.json"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def local_device() -> dict:
    system = platform.system().lower()
    platform_id = "windows" if system == "windows" else "macos" if system == "darwin" else system
    return {
        "device_id": f"local-{uuid.getnode():012x}",
        "display_name": platform.node() or "This computer",
        "platform": platform_id,
        "device_class": "laptop" if system in {"windows", "darwin"} else "desktop",
        "status": "online",
        "app_version": None,
        "last_seen_at": _now(),
        "capabilities": ["local_profile_management", "local_browser_qa"],
        "labels": ["This device"],
    }


def list_devices() -> list[dict]:
    path = _inventory_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        devices = data.get("devices", [])
        if not isinstance(devices, list):
            devices = []
    except (OSError, ValueError, TypeError):
        devices = []
    current = local_device()
    rows = [d for d in devices if isinstance(d, dict) and d.get("device_id") != current["device_id"]]
    rows.insert(0, current)
    return rows


def save_device(device: dict) -> list[dict]:
    required = ("device_id", "display_name", "platform", "device_class")
    if not isinstance(device, dict) or any(not str(device.get(k, "")).strip() for k in required):
        raise ValueError("Device ID, name, platform and device class are required.")
    if device["platform"] not in {"windows", "macos", "android"}:
        raise ValueError("Unsupported device platform.")
    if device["device_class"] not in {"desktop", "laptop", "phone", "tablet", "emulator"}:
        raise ValueError("Unsupported device class.")
    rows = list_devices()
    rows = [d for d in rows if d["device_id"] not in {device["device_id"], local_device()["device_id"]}]
    device = {**device, "status": "unpaired", "last_seen_at": None,
              "capabilities": [], "labels": list(device.get("labels", []))}
    rows.append(device)
    _root().mkdir(parents=True, exist_ok=True)
    _inventory_path().write_text(json.dumps({"schema_version": 1, "devices": rows}, indent=2), encoding="utf-8")
    return list_devices()


def remove_device(device_id: str) -> list[dict]:
    current = local_device()["device_id"]
    if device_id == current:
        raise ValueError("The current computer cannot be removed from its own inventory.")
    rows = [d for d in list_devices() if d["device_id"] != device_id]
    _root().mkdir(parents=True, exist_ok=True)
    _inventory_path().write_text(json.dumps({"schema_version": 1, "devices": rows}, indent=2), encoding="utf-8")
    return rows


def _android_sdk_tools() -> tuple[str | None, str | None]:
    # Same places the Android Emulator screen looks, including Android Studio's
    # default (%LOCALAPPDATA%\\Android\\Sdk) when ANDROID_HOME isn't set.
    from .android_emulator import sdk_root
    found = sdk_root()
    sdk = str(found) if found else None
    candidates = [Path(sdk) / "emulator" / ("emulator.exe" if os.name == "nt" else "emulator")] if sdk else []
    emulator = next((str(p) for p in candidates if p.is_file()), None) or shutil.which("emulator")
    adb_candidates = [Path(sdk) / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")] if sdk else []
    adb = next((str(p) for p in adb_candidates if p.is_file()), None) or shutil.which("adb")
    return emulator, adb


def discover_emulators() -> tuple[list[dict], str | None]:
    emulator, adb = _android_sdk_tools()
    if not emulator:
        return [], "Android Emulator not found. Install Android Studio/SDK and set ANDROID_HOME."
    try:
        result = subprocess.run([emulator, "-list-avds"], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], str(exc)
    if result.returncode:
        return [], (result.stderr or "Unable to list Android virtual devices.").strip()
    running: dict[str, str] = {}
    if adb:
        try:
            devices = subprocess.run([adb, "devices"], capture_output=True, text=True, timeout=10, check=False)
            if devices.returncode == 0:
                serials = [line.split("\t", 1)[0] for line in devices.stdout.splitlines()
                           if line.startswith("emulator-") and "\tdevice" in line]
                for serial in serials:
                    try:
                        avd = subprocess.run([adb, "-s", serial, "emu", "avd", "name"],
                                             capture_output=True, text=True, timeout=5, check=False)
                        lines = avd.stdout.splitlines()
                        name = lines[0].strip() if avd.returncode == 0 and lines else ""
                        if name and name != "OK":
                            running[name] = serial
                    except (OSError, subprocess.TimeoutExpired):
                        continue
        except (OSError, subprocess.TimeoutExpired):
            pass
    rows = []
    for name in result.stdout.splitlines():
        name = name.strip()
        if name:
            rows.append({"name": name, "status": "running" if name in running else "available",
                         "serial": running.get(name)})
    return rows, None


def start_emulator(name: str) -> subprocess.Popen:
    if not name or len(name) > 128 or any(c in name for c in "\r\n\0"):
        raise ValueError("Invalid emulator name.")
    emulator, _ = _android_sdk_tools()
    if not emulator:
        raise RuntimeError("Android Emulator SDK was not found.")
    available, error = discover_emulators()
    if error:
        raise RuntimeError(error)
    match = next((row for row in available if row["name"] == name), None)
    if match is None:
        raise ValueError("That emulator is not in the installed Android Virtual Device list.")
    if match["status"] == "running":
        raise RuntimeError(f"{name} is already running ({match.get('serial') or 'connected'}).")
    return subprocess.Popen([emulator, "-avd", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)



def delete_emulator(name: str) -> None:
    if not name or len(name) > 128 or any(c in name for c in "\r\n\0"):
        raise ValueError("Invalid emulator name.")
    emulator, _ = _android_sdk_tools()
    if not emulator:
        raise RuntimeError("Android Emulator SDK was not found.")
    available, error = discover_emulators()
    if error:
        raise RuntimeError(error)
    match = next((row for row in available if row["name"] == name), None)
    if match is None:
        raise ValueError("That emulator is not in the installed Android Virtual Device list.")
    if match["status"] == "running":
        raise RuntimeError("Stop the emulator before deleting it.")
    result = subprocess.run([emulator, "-delete-avd", name], capture_output=True, text=True, timeout=30, check=False)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout or "Unable to delete Android virtual device.").strip())


def stop_emulator(serial: str) -> None:
    _, adb = _android_sdk_tools()
    if not adb:
        raise RuntimeError("Android Debug Bridge was not found.")
    if not serial.startswith("emulator-") or not serial[9:].isdigit():
        raise ValueError("Invalid emulator serial.")
    subprocess.run([adb, "-s", serial, "emu", "kill"], capture_output=True, text=True, timeout=10, check=True)


def create_emulator(name: str, system_image: str, device: str = "pixel_8") -> None:
    """Create an Android Virtual Device using an already-installed SDK system image."""
    import re
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name or ""):
        raise ValueError("Use 1–64 letters, numbers, dots, underscores or hyphens for the emulator name.")
    if not re.fullmatch(r"system-images;android-[0-9]+;[A-Za-z0-9_.-]+;[A-Za-z0-9_.-]+", system_image or ""):
        raise ValueError("Choose a valid installed Android SDK system-image package.")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", device or ""):
        raise ValueError("Invalid Android device definition.")
    sdk = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
    candidates = [Path(sdk) / "cmdline-tools" / "latest" / "bin" / ("avdmanager.bat" if os.name == "nt" else "avdmanager")] if sdk else []
    candidates += [Path(sdk) / "tools" / "bin" / ("avdmanager.bat" if os.name == "nt" else "avdmanager")] if sdk else []
    manager = next((str(p) for p in candidates if p.is_file()), None) or shutil.which("avdmanager")
    if not manager:
        raise RuntimeError("Android SDK Command-line Tools (avdmanager) were not found. Install them in Android Studio > SDK Tools.")
    existing, error = discover_emulators()
    if error:
        raise RuntimeError(error)
    if any(row["name"].casefold() == name.casefold() for row in existing):
        raise ValueError("An emulator with that name already exists.")
    result = subprocess.run(
        [manager, "create", "avd", "-n", name, "-k", system_image, "-d", device, "-f"],
        input="no\n", capture_output=True, text=True, timeout=120, check=False,
    )
    if result.returncode:
        detail = (result.stderr or result.stdout or "Android Virtual Device creation failed.").strip()
        raise RuntimeError(detail[-2000:])
