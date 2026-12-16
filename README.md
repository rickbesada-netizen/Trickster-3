# Trickster 3

A cross-platform multi-profile browser built around the **Firefox/Gecko engine family**.

## Engine strategy

- **Windows:** launch Mozilla Firefox (Gecko) with a dedicated Firefox profile for each Trickster profile. Automation is through Selenium WebDriver and geckodriver.
- **Android:** embed Mozilla GeckoView. Each profile runs in its own GeckoView storage folder, one profile at a time.
- **Shared layer:** one versioned profile format for identity settings, proxy configuration, profile metadata and portable preferences.

Using Gecko on both platforms aligns the browser engine family. It does **not** make the resulting fingerprints identical: Windows and Android still differ in operating-system APIs, graphics, fonts, hardware, browser integration and available preferences.

## Repository layout

- `shared/` — shared profile model and validation.
- `windows/` — Windows desktop application and Firefox launcher.
- `android/` — Android GeckoView application.
- `.github/workflows/` — CI builds and validation.

## Current status

- Windows: persistent Firefox profile directories, profile CRUD, a Tkinter desktop manager, Firefox launcher and an initial per-profile fingerprint editor using the migrated Windows GPU/device catalogue.
- Android: GeckoView multi-profile browser with isolated storage, optional proxy, tabs, downloads, saved passwords, app lock, privacy controls, encrypted backup and in-app updates. It includes an initial per-profile Android phone/tablet and locale selector; Gecko applies locale, viewport mode and WebGL preferences where supported. Hardware values, fonts, timezone, geolocation and canvas/audio seeds are not fully overridden.
- Shared profiles store separate Windows, Android, macOS and iOS-reference fingerprint configurations. macOS is catalogue-only until a native macOS build exists; iOS cannot run the Gecko engine. Not yet tested across devices.
- Automated Windows tests and Android debug APK builds run through GitHub Actions. Signed Android builds are published under the `android` release. There is no Windows installer yet.

## Windows quick start

1. Install 64-bit Mozilla Firefox.
2. Install Python 3.11 or newer.
3. From `windows/`, run `python -m pip install -r requirements.txt`.
4. Run `python -m trickster gui` to open the desktop manager, or `python -m trickster --help` for commands.

## Development principles

- Keep Trickster 2 unchanged.
- Never share one live Firefox profile directory between simultaneous browser processes.
- Keep profile data isolated and make backups explicit.
- Do not claim a fingerprint property is supported until it is implemented and tested on both platforms.
- Store secrets (proxy credentials, sync tokens and signing keys) outside source control.


## Full product scope

See [the feature parity specification](docs/FEATURE_PARITY.md) for the complete Profile Browser + Trickster 2 requirements, platform support contract and delivery stages.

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

JSON export currently includes profile configuration only, not browser cookies or live Firefox databases. Encrypted full-profile backup/restore is a later milestone.
