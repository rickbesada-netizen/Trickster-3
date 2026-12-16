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
