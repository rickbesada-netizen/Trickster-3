# Trickster 3

A cross-platform multi-profile browser built around the **Firefox/Gecko engine family**.

## Engine strategy

- **Windows:** launch Mozilla Firefox (Gecko) with a dedicated Firefox profile for each Trickster profile. Automation is through Selenium WebDriver and geckodriver.
- **Android:** embed Mozilla GeckoView. Each Trickster profile receives its own GeckoView runtime/profile storage.
- **Shared layer:** one versioned profile format for identity settings, proxy configuration, profile metadata and portable preferences.

Using Gecko on both platforms aligns the browser engine family. It does **not** make the resulting fingerprints identical: Windows and Android still differ in operating-system APIs, graphics, fonts, hardware, browser integration and available preferences.

## Repository layout

- `shared/` — shared profile model and validation.
- `windows/` — Windows desktop application and Firefox launcher.
- `android/` — Android GeckoView application.
- `.github/workflows/` — CI builds and validation.

## Current status

Initial repository foundation. The Windows launcher and Android app are being built in stages; release builds will only be described as available after CI has successfully produced them.

## Windows quick start (once implemented)

1. Install 64-bit Mozilla Firefox.
2. Install Python 3.11 or newer.
3. From `windows/`, run `python -m pip install -r requirements.txt`.
4. Run `python -m trickster --help`.

## Development principles

- Keep Trickster 2 unchanged.
- Never share one live Firefox profile directory between simultaneous browser processes.
- Keep profile data isolated and make backups explicit.
- Do not claim a fingerprint property is supported until it is implemented and tested on both platforms.
- Store secrets (proxy credentials, sync tokens and signing keys) outside source control.


## Full product scope

See [the feature parity specification](docs/FEATURE_PARITY.md) for the complete Profile Browser + Trickster 2 requirements, platform support contract and delivery stages.

The shared profile contract lives in `shared/profile.schema.json`. Per-platform support is tracked in `shared/platform-capabilities.json`; values marked partial, diagnostic-only or not implemented must not be presented as working fingerprint controls.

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
