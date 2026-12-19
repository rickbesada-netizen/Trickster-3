# Trickster 3

A cross-platform multi-profile browser built around the **Firefox/Gecko engine family**.

## Engine strategy

- **Windows/macOS:** launch Mozilla Firefox directly with a dedicated Firefox profile and profile-specific `user.js` preferences. Normal browsing does not use WebDriver; Selenium is reserved for diagnostics and authenticated HTTP proxy sessions.
- **Android:** embed Mozilla GeckoView. Each profile runs in its own GeckoView storage folder, one profile at a time.
- **Shared layer:** one versioned profile format for identity settings, proxy configuration, profile metadata and portable preferences.

Using Gecko on both platforms aligns the browser engine family. It does **not** make the resulting fingerprints identical: Windows and Android still differ in operating-system APIs, graphics, fonts, hardware, browser integration and available preferences.

## Repository layout

- `shared/` — shared profile model and validation.
- `windows/` — Windows desktop application and Firefox launcher.
- `android/` — Android GeckoView application.
- `.github/workflows/` — CI builds and validation.

## Current status

- Windows: persistent Firefox profile directories, CRUD/rename/group/duplicate/delete, profile fingerprint selection, per-profile HTTP/SOCKS proxy configuration (HTTP authentication via the OS vault), WebRTC privacy controls, optional Gecko built-in fingerprint resistance, private browsing and temporary private profiles with automatic cleanup, an OS-vault-backed desktop manager PIN lock (it does not lock already-open Firefox windows), live runtime diagnostics, read-only Trickster account profile import, local token-protected automation API, JSON configuration import/export and password-encrypted full-profile backup/restore. A PyInstaller desktop build and Inno Setup installer are now built by CI; the latest installer artifact still needs a successful run.
- Android: GeckoView multi-profile browser with isolated storage, optional proxy, tabs, private and temporary profiles, downloads, saved passwords, app lock, privacy, WebRTC and built-in fingerprint-resistance controls, encrypted full-profile backup/restore (including Gecko data, bookmarks, history, saved logins and proxy credentials) and in-app updates. It includes an Android phone/tablet and locale selector plus a live device/fingerprint diagnostics screen. Gecko applies locale, viewport mode and WebGL preferences where supported. Hardware concurrency is capped where Gecko permits (it cannot exceed host cores); device memory, OS fonts, timezone, geolocation and seeded canvas/audio output are not overridden.
- Shared profiles store separate Windows, Android, macOS and iOS-reference fingerprint configurations. A native macOS Firefox manager and DMG build have been added to CI; iOS cannot run the Gecko engine. Cross-device runtime verification remains outstanding.
- Windows installer, macOS DMG and Android APK build pipelines run through GitHub Actions. Windows/macOS packages are unsigned; Android release signing still depends on the repository signing secret. Desktop builds include automatic update checks against the published desktop release.

## Windows quick start

1. Install 64-bit Mozilla Firefox (Windows or macOS).
2. Install Python 3.11 or newer.
3. From `windows/`, run `python -m pip install -r requirements.txt`.
4. Run `python -m trickster gui` to open the desktop manager, or `python -m trickster --help` for commands. Normal browsing opens Firefox directly; authenticated HTTP proxy profiles use the managed WebDriver path.

## Development principles

- Keep Trickster 2 unchanged.
- Never share one live Firefox profile directory between simultaneous browser processes.
- Keep profile data isolated and make backups explicit.
- Do not claim a fingerprint property is supported until it is implemented and tested on both platforms.
- Store secrets (proxy credentials, sync tokens and signing keys) outside source control.


## Device fleet and QA scheduling

The secure device inventory, fleet dashboard, authorised browser QA scheduler, Android SDK emulator management and capacity model are specified in [Fleet Management](docs/FLEET_MANAGEMENT.md). The shared fleet/job contract is `shared/fleet.schema.json`. These are the implementation contract and schema; UI and remote-agent delivery are staged separately and must not be described as complete until tested.

## Full product scope

See [the local automation API](docs/AUTOMATION_API.md) and [the feature parity specification](docs/FEATURE_PARITY.md) for the complete Profile Browser + Trickster 2 requirements, platform support contract and delivery stages.

The shared profile contract lives in `shared/profile.schema.json`. The Trickster 2 device catalogue is migrated to `shared/device-catalogue.json` and bundled with both apps. It includes Windows/macOS GPU pools, Android phone/tablet presets, iOS reference data and locale/timezone/geolocation presets. Windows has an initial per-profile fingerprint editor; Android has an initial per-profile Android device and locale selector. Each profile stores separate Windows, Android, macOS and iOS reference configurations so one platform's selection does not overwrite another's. See [the fingerprint migration notes](docs/FINGERPRINT_MIGRATION.md) for exact counts and limitations. Per-platform support is tracked in `shared/platform-capabilities.json`; values marked partial, diagnostic-only or not implemented must not be presented as working fingerprint controls. Gecko keeps its native, version-correct user agent; Chromium UA strings and Chromium-specific injection are not copied into Firefox.

## Windows profile commands

From the `windows/` directory after installing the package dependencies:

```powershell
python -m pip install -e .
trickster create "Work profile"
trickster list
trickster duplicate PROFILE_ID
trickster export PROFILE_ID .\profile-export.json
trickster import .\profile-export.json
trickster launch PROFILE_ID
trickster delete PROFILE_ID
```

JSON export includes profile configuration only. Use the encrypted `.t3backup` option in the desktop manager to back up the complete local profile folder and Firefox data.

## StrictBlocker filter

Every profile on every platform has the adult-site filter, including private windows. It can't be switched off in the app.

- Android: a built-in browser add-on. A profile closes if it can't start.
- While a Windows or macOS profile is open, `windows/trickster/guard.py` watches it. Changing the filter settings, or turning on an
  add-on that controls the connection (such as a VPN add-on), closes the profile. Closing Trickster closes its open profiles.
  Only Trickster's own profile folders are watched, never the person's normal Firefox.
- Windows and macOS: connection rules written into each Firefox profile at every launch (`windows/trickster/content_filter.py`).
  Firefox refuses unsigned add-ons, so this isn't one. Blocked sites show "The proxy server is refusing connections".
  It also follows the StrictBlocker app's own block list and website allow-list. An open profile closes if those get stricter.
  Page exceptions are not supported: the whole site stays blocked.
- While StrictBlocker is installed, every page on Android is also checked by that app (`StrictBlockerLink.kt`), and desktop
  profiles report to it (`guard.py`) so it doesn't close their Firefox windows.

The lists in `content_filter.py` and the Android `background.js` must stay the same; a test checks this.

## Windows and macOS screen

`windows/trickster/desktop.py` opens a native window (pywebview) around the screen in `windows/trickster/web/`, the same approach as Trickster 2.
The screen calls `Api.call(name, args)`. The older window (`run_gui.py --classic`) is kept for the fingerprint and diagnostics screens, and as a
fallback if the new one can't start. The build opens the finished app on both systems before it is published.
