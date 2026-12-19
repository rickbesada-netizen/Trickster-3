from __future__ import annotations

import json
import os
import secrets
import sys
import tempfile
from pathlib import Path
from typing import Any

from . import profiles as profile_store

CATALOGUE_PATH = Path(__file__).with_name("device-catalogue.json")


def load_catalogue() -> dict[str, Any]:
    return json.loads(CATALOGUE_PATH.read_text(encoding="utf-8"))


def available_presets(platform: str, device_class: str | None = None) -> list[dict[str, Any]]:
    catalogue = load_catalogue()
    item = catalogue["platforms"].get(platform)
    if not item or item.get("support") == "unsupported_gecko_engine":
        return []
    if item["kind"] == "desktop":
        return list(item.get("gpus", []))
    if device_class not in ("phone", "tablet"):
        return []
    return list(item.get("phones" if device_class == "phone" else "tablets", []))


def available_locales() -> list[dict[str, Any]]:
    return load_catalogue()["locales"]


def _saved_path() -> Path:
    return profile_store.PROFILE_ROOT.parent / "FingerprintPresets.json"


def load_saved_presets() -> list[dict[str, str]]:
    path = _saved_path()
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [item for item in data if isinstance(item, dict) and all(
            isinstance(item.get(key), str) for key in ("name", "platform", "device_class", "preset_label", "locale_label")
        )]
    except (OSError, ValueError, TypeError):
        return []


def save_named_preset(name: str, platform: str, device_class: str, preset_label: str, locale_label: str) -> list[dict[str, str]]:
    name = " ".join(name.split())[:80]
    if not name:
        raise ValueError("Enter a name for this saved fingerprint configuration.")
    if platform not in ("windows", "macos", "android"):
        raise ValueError("That platform is not supported by the Gecko builds.")
    if not any(x.get("label") == preset_label for x in available_presets(platform, device_class)):
        raise ValueError("Choose a device preset from the catalogue.")
    if not any(x.get("label") == locale_label for x in available_locales()):
        raise ValueError("Choose a locale from the catalogue.")
    items = [x for x in load_saved_presets() if not (x["platform"] == platform and x["name"].casefold() == name.casefold())]
    items.append({"name": name, "platform": platform, "device_class": device_class, "preset_label": preset_label, "locale_label": locale_label})
    path = _saved_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix="fingerprints-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(items, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return items


def delete_named_preset(name: str, platform: str) -> list[dict[str, str]]:
    items = [x for x in load_saved_presets() if not (x["platform"] == platform and x["name"] == name)]
    path = _saved_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    return items


def apply_random_device_preset(profile: dict[str, Any], platform: str) -> dict[str, str]:
    """Choose and apply an independently random supported device and locale."""
    classes = ("phone", "tablet") if platform == "android" else ("desktop", "laptop")
    device_class = secrets.choice(classes)
    presets = available_presets(platform, device_class)
    locales = available_locales()
    if not presets or not locales:
        raise ValueError(f"No random fingerprint choices are available for {platform}.")
    preset = secrets.choice(presets)
    locale = secrets.choice(locales)
    apply_device_preset(profile, platform, device_class, preset["label"], locale["label"])
    return {"device_class": device_class, "preset_label": preset["label"], "locale_label": locale["label"]}


def apply_device_preset(
    profile: dict[str, Any],
    platform: str,
    device_class: str,
    preset_label: str,
    locale_label: str = "Melbourne, AU",
) -> dict[str, Any]:
    """Apply a migrated Trickster 2 hardware preset to one Trickster 3 profile.

    Chromium UA strings and Chromium-only JS injection are intentionally not
    carried across. Firefox/GeckoView keeps its native, version-correct UA.
    Values that Gecko cannot currently override remain profile metadata and
    are reported in platform-capabilities.json.
    """
    if platform == "ios":
        raise ValueError("iOS uses Apple's WebKit engine; Trickster 3's Gecko build cannot run there.")
    if platform not in ("windows", "macos", "android"):
        raise ValueError("Choose Windows, macOS or Android.")
    if platform == "windows" and sys.platform != "win32":
        raise ValueError("A Windows device preset can only be applied by the Windows Gecko build.")
    if platform == "macos" and sys.platform != "darwin":
        raise ValueError("A macOS device preset can only be applied by the macOS Gecko build.")
    if platform == "android":
        if device_class not in ("phone", "tablet"):
            raise ValueError("Android presets must be a phone or tablet.")
    elif device_class not in ("desktop", "laptop"):
        raise ValueError("Desktop Gecko presets must be a desktop or laptop.")

    candidates = available_presets(platform, device_class)
    preset = next((item for item in candidates if item.get("label") == preset_label), None)
    if preset is None:
        raise ValueError(f"Unknown {platform} {device_class} preset: {preset_label}")

    catalogue = load_catalogue()
    locale = next((x for x in catalogue["locales"] if x["label"] == locale_label), None)
    if locale is None:
        raise ValueError(f"Unknown locale preset: {locale_label}")

    base_settings = profile.setdefault("settings", {})
    base_fingerprint = profile.setdefault("fingerprint", {})
    existing_platform = profile.get("platform_fingerprints", {}).get(platform, {})
    settings = {**base_settings, **existing_platform.get("settings", {})}
    fingerprint = {**base_fingerprint, **existing_platform.get("fingerprint", {})}
    if platform == "android":
        viewport = preset["viewport"]
        settings["screen"] = {
            "width": viewport["width"], "height": viewport["height"],
            "device_scale_factor": preset["device_scale_factor"],
            "touch": True, "mobile": device_class == "phone",
        }
        settings["hardware"] = {
            "hardware_concurrency": preset["hardware_concurrency"],
            "device_memory_gb": preset["device_memory"],
        }
        gpu_vendor, gpu_renderer = preset["gpu_vendor"], preset["gpu_renderer"]
        model = preset["label"]
        fonts = catalogue["platforms"]["android"]["fonts"]
    else:
        gpu_vendor, gpu_renderer = preset["vendor"], preset["renderer"]
        cls = catalogue["desktop_classes"][device_class]
        width, height = cls["screens"][0]
        settings["screen"] = {"width": width, "height": height, "device_scale_factor": 1, "touch": False, "mobile": False}
        settings["hardware"] = {
            "hardware_concurrency": cls["hardware_concurrency"][0],
            "device_memory_gb": cls["device_memory_gb"][0],
        }
        model = preset["label"]
        fonts = catalogue["platforms"][platform]["fonts"]

    settings["device_platform"] = platform
    settings["device_class"] = device_class
    settings["device_model"] = model
    settings["fonts"] = list(fonts)
    settings["locale"] = locale["locale"]
    settings["accept_languages"] = locale["locale"] + "," + locale["locale"].split("-")[0]
    settings["timezone_id"] = locale["timezone_id"]
    settings["geolocation"] = dict(locale["geolocation"])
    # Do not carry over Chromium UA strings: Gecko supplies its own accurate UA.
    settings["user_agent"] = None

    seed = secrets.randbelow(2_000_000_000) + 1
    fingerprint.update({
        "device_platform": platform,
        "device_class": device_class,
        "device_model": model,
        "device_preset_id": f"{platform}:{device_class}:{model.lower().replace(' ', '-')}",
        "webgl_vendor": gpu_vendor,
        "webgl_renderer": gpu_renderer,
        "fonts": list(fonts),
        "canvas_seed": seed,
        "audio_seed": (seed * 1103515245 + 12345) % 2_000_000_000,
        # Engine-level seeded canvas/audio overrides are not ported yet.
        "canvas_mode": "native",
        "audio_mode": "native",
    })
    profile.setdefault("platform_fingerprints", {})[platform] = {
        "settings": {key: settings.get(key) for key in (
            "device_platform", "device_class", "device_model", "screen", "hardware",
            "fonts", "locale", "accept_languages", "timezone_id", "geolocation", "user_agent"
        )},
        "fingerprint": {key: fingerprint.get(key) for key in (
            "device_platform", "device_class", "device_model", "device_preset_id",
            "webgl_vendor", "webgl_renderer", "fonts", "canvas_seed", "audio_seed",
            "canvas_mode", "audio_mode", "webrtc_policy"
        )},
    }
    # Device-specific settings live only in this platform's record. Shared
    # proxy/privacy/profile settings remain in the top-level profile.
    return profile
