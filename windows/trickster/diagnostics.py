from __future__ import annotations

from typing import Any
import os

from .launcher import launch_firefox
from .profiles import profile_path


PROBE = r"""
return (() => {
  const canvas = document.createElement('canvas');
  const gl = canvas.getContext('webgl') || canvas.getContext('experimental-webgl');
  let webgl = { vendor: null, renderer: null };
  if (gl) {
    const ext = gl.getExtension('WEBGL_debug_renderer_info');
    if (ext) webgl = {
      vendor: gl.getParameter(ext.UNMASKED_VENDOR_WEBGL),
      renderer: gl.getParameter(ext.UNMASKED_RENDERER_WEBGL)
    };
  }
  const fonts = ['Arial','Arial Black','Calibri','Cambria','Comic Sans MS','Courier New','Georgia','Helvetica','Impact','Noto Sans','Roboto','Times New Roman','Trebuchet MS','Verdana'];
  const ctx = canvas.getContext('2d');
  ctx.font = '16px monospace';
  const baseline = ctx.measureText('mmmmmmmmmmlli').width;
  const detectedFonts = fonts.filter(font => {
    ctx.font = '16px "' + font + '", monospace';
    return ctx.measureText('mmmmmmmmmmlli').width !== baseline;
  });
  return {
    userAgent: navigator.userAgent,
    platform: navigator.platform,
    languages: navigator.languages,
    language: navigator.language,
    timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    screen: { width: screen.width, height: screen.height, dpr: devicePixelRatio },
    viewport: { width: innerWidth, height: innerHeight },
    hardwareConcurrency: navigator.hardwareConcurrency,
    deviceMemory: navigator.deviceMemory ?? null,
    webgl,
    fonts: detectedFonts,
    canvasAvailable: !!ctx,
    audioAvailable: !!(window.AudioContext || window.webkitAudioContext),
    webdriver: navigator.webdriver,
    cookieEnabled: navigator.cookieEnabled
  };
})();
"""


def collect_diagnostics(profile: dict[str, Any]) -> dict[str, Any]:
    """Open the actual configured Firefox profile, inspect its runtime and compare supported values."""
    data_dir = profile_path(str(profile["id"])) / "firefox-data"
    if any((data_dir / name).exists() for name in ("parent.lock", ".parentlock", "lock")):
        raise RuntimeError("Close this profile's Firefox window before running diagnostics.")
    driver = launch_firefox(profile)
    try:
        actual = driver.execute_script(PROBE)
        platform_name = "windows" if os.name == "nt" else "macos"
        platform_config = profile.get("platform_fingerprints", {}).get(platform_name, {})
        settings = {**profile.get("settings", {}), **platform_config.get("settings", {})}
        fingerprint = platform_config.get("fingerprint") or profile.get("fingerprint", {})
        checks: list[dict[str, Any]] = []

        expected_languages = settings.get("accept_languages")
        if expected_languages:
            checks.append({
                "property": "Languages",
                "expected": expected_languages,
                "actual": ", ".join(actual.get("languages") or []),
                "status": "match" if actual.get("language", "").lower().startswith(expected_languages.split(",")[0].lower()) else "review",
            })

        screen = settings.get("screen") or {}
        if screen:
            expected = f'{screen.get("width")}×{screen.get("height")}'
            observed = f'{actual.get("screen", {}).get("width")}×{actual.get("screen", {}).get("height")}'
            checks.append({"property": "Physical screen", "expected": expected, "actual": observed, "status": "diagnostic_only"})

        expected_tz = settings.get("timezone_id")
        if expected_tz:
            observed = actual.get("timezone")
            checks.append({"property": "Timezone", "expected": expected_tz, "actual": observed, "status": "match" if expected_tz == observed else "not_applied"})

        for key, label in (("webgl_vendor", "WebGL vendor"), ("webgl_renderer", "WebGL renderer")):
            expected = fingerprint.get(key)
            if expected:
                observed = (actual.get("webgl") or {}).get("vendor" if key.endswith("vendor") else "renderer")
                checks.append({"property": label, "expected": expected, "actual": observed, "status": "match" if expected == observed else "different_or_masked"})

        hardware = settings.get("hardware") or {}
        for key, label, actual_key in (
            ("hardware_concurrency", "CPU threads", "hardwareConcurrency"),
            ("device_memory_gb", "Device memory (GB)", "deviceMemory"),
        ):
            expected = hardware.get(key)
            if expected is not None:
                observed = actual.get(actual_key)
                status = "match" if observed == expected else "host_limited" if observed is not None and observed < expected else "not_applied"
                checks.append({"property": label, "expected": expected, "actual": observed, "status": status})

        return {"profile": profile.get("name"), "actual": actual, "checks": checks, "probe_note": "This diagnostic probe is launched through Selenium, so navigator.webdriver may be true here. Normal desktop browsing launches Firefox directly without WebDriver."}
    finally:
        driver.quit()
