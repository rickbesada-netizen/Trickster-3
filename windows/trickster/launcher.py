from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from pathlib import Path
from typing import Any

from selenium import webdriver
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.firefox.service import Service
# Imported by name (not through webdriver.Firefox, which Selenium loads lazily) so the
# packaged app always contains it - it was left out before, and proxy profiles couldn't open.
from selenium.webdriver.firefox.webdriver import WebDriver as FirefoxDriver

from . import content_filter, guard, proxy_relay
from .content_filter import preferences as filter_preferences
from .credentials import get_proxy_password
from .profiles import TEMP_PROFILE_ROOT, profile_path


def _proxy_auth_extension(profile_id: str, username: str, password: str) -> Path:
    """Build a temporary Firefox WebExtension for HTTP proxy authentication."""
    addon_id = f"trickster-proxy-{profile_id}@trickster3.local"
    manifest = {
        "manifest_version": 2,
        "name": "Trickster 3 Proxy Authentication",
        "version": "1.0.0",
        "description": "Supplies credentials only to HTTP proxy authentication challenges.",
        "permissions": ["webRequest", "webRequestBlocking", "<all_urls>"],
        "background": {"scripts": ["background.js"]},
        "applications": {"gecko": {"id": addon_id}},
    }
    credentials = {"username": username, "password": password}
    script = (
        "const credentials = " + json.dumps(credentials) + ";\n"
        "browser.webRequest.onAuthRequired.addListener((details) => {\n"
        "  if (!details.isProxy) return {};\n"
        "  return { authCredentials: credentials };\n"
        "}, { urls: [\"<all_urls>\"] }, [\"blocking\"]);\n"
    )
    handle = tempfile.NamedTemporaryFile(prefix="trickster-proxy-", suffix=".xpi", delete=False)
    handle.close()
    path = Path(handle.name)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("background.js", script)
    return path


def _options_for_profile(profile: dict[str, Any], firefox_binary: str | None = None, proxy_override: dict | None = None):
    folder = profile_path(str(profile["id"]))
    if profile.get("settings", {}).get("temporary"):
        data_dir = TEMP_PROFILE_ROOT / str(profile["id"])
        profile["_runtime_data_dir"] = str(data_dir)
    else:
        data_dir = folder / "firefox-data"
    data_dir.mkdir(parents=True, exist_ok=True)

    platform_name = "windows" if os.name == "nt" else "macos"
    platform_config = profile.get("platform_fingerprints", {}).get(platform_name, {})
    settings = {**profile.get("settings", {}), **platform_config.get("settings", {})}
    if profile.get("settings", {}).get("proxy_off"):
        settings["proxy"] = None   # switched off in the proxy manager; the saved proxy is kept
    if proxy_override is not None:
        settings["proxy"] = proxy_override
    fingerprint = platform_config.get("fingerprint") or profile.get("fingerprint", {})
    options = Options()
    options.add_argument("-profile")
    options.add_argument(str(data_dir))
    options.set_preference("intl.accept_languages", settings.get("accept_languages", "en-US,en"))
    if settings.get("locale"):
        options.set_preference("intl.locale.requested", settings["locale"])

    user_agent = settings.get("user_agent")
    if user_agent:
        options.set_preference("general.useragent.override", user_agent)
    hardware = settings.get("hardware") or {}
    if hardware.get("hardware_concurrency"):
        options.set_preference("dom.maxHardwareConcurrency", int(hardware["hardware_concurrency"]))

    if settings.get("private_browsing"):
        options.set_preference("browser.privatebrowsing.autostart", True)

    privacy = profile.get("privacy", {})
    options.set_preference("privacy.trackingprotection.enabled", bool(privacy.get("block_trackers", True)))
    if privacy.get("block_third_party_cookies", True):
        options.set_preference("network.cookie.cookieBehavior", 1)
    if privacy.get("block_mixed_content", True):
        options.set_preference("security.mixed_content.block_active_content", True)

    if fingerprint.get("resist_fingerprinting"):
        options.set_preference("privacy.resistFingerprinting", True)
        options.set_preference("privacy.resistFingerprinting.letterboxing", True)
    if fingerprint.get("webgl_vendor"):
        options.set_preference("webgl.enable-debug-renderer-info", True)
        options.set_preference("webgl.override-unmasked-vendor", fingerprint["webgl_vendor"])
    if fingerprint.get("webgl_renderer"):
        options.set_preference("webgl.override-unmasked-renderer", fingerprint["webgl_renderer"])
    if fingerprint.get("webrtc_policy") == "disable":
        options.set_preference("media.peerconnection.enabled", False)
    elif fingerprint.get("webrtc_policy") == "disable_non_proxied_udp":
        options.set_preference("media.peerconnection.ice.proxy_only", True)
        options.set_preference("media.peerconnection.ice.no_host", True)

    proxy = settings.get("proxy")
    if proxy:
        proxy_type = str(proxy.get("type", "http")).lower()
        host = str(proxy.get("host", "")).strip()
        port = int(proxy.get("port", 0))
        if proxy_type not in ("http", "https", "ssl", "socks4", "socks5"):
            raise ValueError(f"Unsupported proxy protocol {proxy_type!r}. Firefox will not fall back to a direct connection.")
        if not host or not 1 <= port <= 65535:
            raise ValueError("The proxy host or port is invalid. Firefox will not start with a broken proxy.")
        options.set_preference("network.proxy.type", 1)
        options.set_preference("network.proxy.failover_direct", False)
        options.set_preference("network.proxy.allow_bypass", False)
        options.set_preference("network.proxy.no_proxies_on", "")
        if proxy_type in ("http", "https", "ssl"):
            options.set_preference("network.proxy.http", host)
            options.set_preference("network.proxy.http_port", port)
            options.set_preference("network.proxy.ssl", host)
            options.set_preference("network.proxy.ssl_port", port)
        else:
            options.set_preference("network.proxy.socks", host)
            options.set_preference("network.proxy.socks_port", port)
            options.set_preference("network.proxy.socks_version", 5 if proxy_type == "socks5" else 4)
            if proxy_type == "socks5":
                options.set_preference("network.proxy.socks_remote_dns", True)

    # Last, so it always wins: the adult-site filter, which also carries the proxy chosen above.
    options.strictblocker_rules = content_filter.your_rules()
    for name, value in filter_preferences(proxy, options.strictblocker_rules).items():
        options.set_preference(name, value)
    options.set_preference("network.proxy.socks5_remote_dns", True)

    screen = settings.get("screen", {})
    width = int(screen.get("width", 1280))
    height = int(screen.get("height", 800))
    options.set_preference("browser.startup.windowWidth", width)
    options.set_preference("browser.startup.windowHeight", height)
    if firefox_binary:
        options.binary_location = str(Path(firefox_binary))
    return options, settings, width, height, data_dir


def _find_firefox() -> str:
    found = shutil.which("firefox")
    if found:
        return found
    if os.name == "nt":
        candidates = [
            Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Mozilla Firefox" / "firefox.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)")) / "Mozilla Firefox" / "firefox.exe",
            Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "Mozilla Firefox" / "firefox.exe",
        ]
    elif sys.platform == "darwin":
        candidates = [Path("/Applications/Firefox.app/Contents/MacOS/firefox")]
    else:
        candidates = [Path("/usr/bin/firefox"), Path("/usr/lib/firefox/firefox")]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    raise FileNotFoundError("Mozilla Firefox was not found. Install Firefox or add it to PATH.")


def _ensure_profile_closed(data_dir: Path) -> None:
    if guard.in_use(data_dir):
        raise RuntimeError("This profile is already open in Firefox. Close it before launching or inspecting it again.")


def _relay_for(profile: dict[str, Any]):
    """For an HTTP proxy with a login: a local relay that logs in for Firefox.
    Returns (relay, proxy settings pointing Firefox at it), or (None, None)."""
    platform_name = "windows" if os.name == "nt" else "macos"
    settings = {**profile.get("settings", {}),
                **profile.get("platform_fingerprints", {}).get(platform_name, {}).get("settings", {})}
    proxy = settings.get("proxy") or {}
    if not proxy.get("password_ref") or profile.get("settings", {}).get("proxy_off"):
        return None, None
    if not proxy_relay.can_relay(proxy):
        raise RuntimeError("This profile's SOCKS proxy needs a login, which Firefox can't do. Use the provider's HTTP port instead.")
    username = proxy.get("username") or ""
    password = get_proxy_password(str(profile["id"]))
    if not username or not password:
        raise RuntimeError("This profile's proxy password is missing. Open the profile's ⚙ (Proxy & start page) and enter it again.")
    relay = proxy_relay.Relay(str(proxy.get("host", "")).strip(), int(proxy.get("port", 0)), username, password)
    return relay, {"type": "http", "host": "127.0.0.1", "port": relay.port}


def open_firefox(profile: dict[str, Any], firefox_binary: str | None = None) -> subprocess.Popen:
    """Launch normal Firefox directly, without WebDriver automation being exposed to websites.
    Proxies with a login go through a local relay (proxy_relay), so they open this way too."""
    relay, relay_proxy = _relay_for(profile)
    try:
        options, settings, width, height, data_dir = _options_for_profile(profile, firefox_binary, relay_proxy)
        _ensure_profile_closed(data_dir)
    except Exception:
        if relay:
            relay.stop()
        raise
    preferences = options.preferences
    user_js = "\n".join(
        f"user_pref({json.dumps(key)}, {json.dumps(value)});"
        for key, value in sorted(preferences.items())
    ) + "\n"
    (data_dir / "user.js").write_text(user_js, encoding="utf-8")
    binary = firefox_binary or _find_firefox()
    guard.remove_bypass_addons(data_dir)
    before = guard._stamp(data_dir / "prefs.js")
    args = [binary, *(["-wait-for-browser"] if os.name == "nt" else []), "-no-remote", "-new-instance", "-profile", str(data_dir)]
    start_url = str(profile.get("start_url") or "")
    if start_url.startswith(("http://", "https://")):
        args.append(start_url)
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True
    try:
        process = subprocess.Popen(args, **kwargs)
    except Exception:
        if relay:
            relay.stop()
        raise
    if relay:   # the relay lives exactly as long as this Firefox
        def stop_relay_when_closed():
            process.wait()
            relay.stop()
        threading.Thread(target=stop_relay_when_closed, daemon=True).start()
    guard.watch(profile, data_dir, preferences["network.proxy.autoconfig_url"], before,
                alive=lambda: process.poll() is None, close=lambda: guard.stop_process(process), rules=options.strictblocker_rules)
    return process


def _geckodriver() -> Service:
    """The Firefox driver for proxy-with-login profiles. The app ships its own copy,
    so it never has to be downloaded on the person's computer (that download is what
    failed silently before, so those profiles never opened)."""
    name = "geckodriver.exe" if os.name == "nt" else "geckodriver"
    here = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    for candidate in (here / "trickster" / "bin" / name, Path(__file__).resolve().parent / "bin" / name):
        if candidate.is_file():
            return Service(executable_path=str(candidate))
    found = shutil.which("geckodriver")
    return Service(executable_path=found) if found else Service()


def launch_firefox(profile: dict[str, Any], firefox_binary: str | None = None) -> FirefoxDriver:
    """Launch Firefox under WebDriver for diagnostics or profiles requiring proxy authentication.

    Normal browsing uses open_firefox() directly so navigator.webdriver is not enabled.
    """
    options, settings, width, height, data_dir = _options_for_profile(profile, firefox_binary)
    _ensure_profile_closed(data_dir)
    guard.remove_bypass_addons(data_dir)
    before = guard._stamp(data_dir / "prefs.js")
    try:
        driver = FirefoxDriver(service=_geckodriver(), options=options)
    except Exception as exc:
        first = (str(exc).strip().splitlines() or [type(exc).__name__])[0]
        raise RuntimeError(f"Firefox couldn't be started for this proxy profile ({first}). "
                           "Close any Firefox window using this profile and try again.") from exc
    closing = driver.service.process
    guard.watch(profile, data_dir, options.preferences["network.proxy.autoconfig_url"], before,
                alive=lambda: closing.poll() is None and guard.in_use(data_dir), close=driver.quit, rules=options.strictblocker_rules)
    try:
        proxy = settings.get("proxy") or {}
        password_ref = proxy.get("password_ref")
        if password_ref:
            username = proxy.get("username") or ""
            password = get_proxy_password(str(profile["id"]))
            if not username or not password:
                raise RuntimeError("This profile references an authenticated proxy but its password is missing from the operating-system credential vault.")
            extension = _proxy_auth_extension(str(profile["id"]), username, password)
            try:
                driver.install_addon(str(extension), temporary=True)
            finally:
                extension.unlink(missing_ok=True)
        driver.set_window_size(width, height)
        return driver
    except Exception:
        driver.quit()
        raise
