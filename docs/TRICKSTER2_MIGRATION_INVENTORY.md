# Trickster 2 to Trickster 3 — complete feature preservation inventory

This is the migration checklist for the existing `rickbesada-netizen/Trickster-2` repository. Trickster 2 must remain unchanged. Trickster 3 is the successor and must not silently drop a feature simply because its implementation lives in a different language or platform.

## Preservation rules

- Preserve every user-facing browser, profile, proxy, privacy, backup, automation, cloud, device-management and update capability that belongs to Trickster 2.
- Preserve API compatibility where practical. Where an API changes, provide a documented compatibility adapter or migration note; do not silently remove actions.
- Keep Windows, Android and macOS feature parity as far as each platform's browser engine and operating system allow. A platform limitation must be visible and documented, not represented as a working control.
- Keep the shared profile ID and portable configuration stable across devices. Store platform-specific settings independently.
- Keep browser data isolated per profile. Do not copy live browser databases between different operating systems.
- Never copy secrets into portable profile JSON. Re-encrypt credentials for the receiving device.
- Retain legacy profile import and make migration non-destructive. Trickster 2 remains untouched.

## A. Core browser and profile manager

| Trickster 2 source / capability | Trickster 3 preservation target |
|---|---|
| `launcher.py`, `chromium_engine.py` | Platform browser launch adapters using the supported engine; persistent profile storage and diagnostics |
| `gui/app.py`, `gui/web/*` | Full desktop profile manager UI |
| `profiles/*`, `generate_profiles.py`, `profile_pools.py` | Profile CRUD, batch creation, cloning, random profile generation, templates and groups |
| `bulk_proxy.py` | Bulk proxy assignment and validation |
| `fingerprint_injection.js`, `device_templates/*` | Migrate catalogue and supported profile metadata; do not claim unsupported engine overrides work |
| Profile open/close, batch open/close, tile arrangement | Desktop profile lifecycle and multi-window management |
| Recycle bin, cache/cookie/password clearing | Safe delete, restore/recycle, and per-profile data clearing |
| Tabs, bookmarks, history, downloads, saved sessions | Per-profile browser data and session features |
| Incognito/private browsing and temporary profiles | Temporary isolated profiles with automatic cleanup |
| Extension management and policy | Extension install/enable/disable/update and policy controls where the engine supports them |
| Tracker/ad blocking, third-party cookie controls, mixed-content protection | Privacy controls with platform capability reporting |
| Site permissions (camera, microphone, location, notifications, popups) | Per-site permission manager and reset controls |
| App lock / manager lock | Device-appropriate app lock; distinguish manager lock from already-running browser windows |

## B. Fingerprint, device and network features

- Device templates and catalogue generation for Windows desktop/laptop/GPU, macOS, Android phones/tablets and iOS reference devices.
- Per-profile browser identity and user-agent metadata, locale/language, timezone and geolocation.
- Viewport/screen dimensions, device scale factor, touch/mobile indicators, CPU concurrency and memory metadata.
- WebGL vendor/renderer, canvas/audio diagnostics and configuration, font inventory, WebRTC policy and leak diagnostics.
- Profile fingerprint randomisation and profile cloning with independent per-profile identity values.
- Fingerprint consistency checks and profile health reports.
- Proxy configuration per profile: HTTP, HTTPS, SOCKS4 and SOCKS5 where supported; authentication, credential vault, proxy test and fail-closed behaviour.
- Bulk proxy assignment and proxy/profile consistency checks.
- Proxy exit location, locale, timezone and geolocation consistency diagnostics.
- Android device catalogue selector and live device diagnostics.
- Preserve the difference between stored metadata, diagnostic-only values and settings actually applied by the browser engine.

## C. Cloud, accounts and data portability

- Existing account sign-in, organisation membership, team access and role-based access.
- Cloud profile metadata/configuration sync, shared profiles, profile IDs and cross-device conflict detection.
- Cookie/session transfer only through supported, explicit, secure mechanisms; never assume browser database files are portable.
- Password/login transfer with user consent and secure re-encryption on the destination device.
- Encrypted full-profile backup and restore, including browser data where supported.
- JSON profile import/export, profile migration, duplicate handling and safe reset.
- Cloud worker/job queue and device/client registration.
- Offline operation and safe retry for queued sync work.
- Audit/revision history and recoverable conflict copies.

## D. Automation and API compatibility

The Trickster 2 API guide and `trickster_client.py` define the compatibility baseline. Preserve these action families or document an equivalent adapter:

- Health/ping and profile listing/filtering/pagination.
- Opened-profile listing and native-opened-profile listing.
- Open one profile, open with random fingerprint, open profiles in batches.
- Close one profile, close in batches, close all, and reset open state.
- Arrange/tile opened desktop profiles.
- Create profiles, create by copying, update profile settings, delete profiles and empty recycle bin.
- Random fingerprint configuration and batch group updates.
- Read/update profile cookies where supported and explicitly authorised.
- Clear cache, clear cache plus cookies, clear cache while keeping extensions, clear saved passwords.
- Update per-profile proxy and bulk-assign proxies.
- List/create/update/delete groups.
- Local loopback API authentication, token rotation, task status and safe error responses.
- Playwright/WebDriver/browser-control integration only where the platform exposes a supported automation interface.

Trickster 2 documents additional API actions and utilities in `docs/TRICKSTER_API_GUIDE.md`, `docs/api-reference.md` and `trickster_client.py`. Before declaring API parity complete, compare the complete endpoint list and method signatures against the actual Trickster 2 implementation, not just the summary above.

## E. Automation, fleet and productivity modules

The following Trickster 2 source modules are part of the repository inventory and must be individually assessed rather than forgotten:

| Trickster 2 source | Capability family to preserve or explicitly classify |
|---|---|
| `app_api.py`, `trickster_client.py` | Local API and client library |
| `api_server.py` | Local API server |
| `plan_runner.py` | Timed plans / scripted browser tasks |
| `fleet_scheduler.py` | Scheduled fleet jobs |
| `worker.py`, `worker/*` | Background worker and cloud job processing |
| `device_agent.py` | Remote device agent |
| `clients_hub.py`, `clients-site/*` | Client/device management hub and client-facing site |
| `health.py` | Health checks and monitoring |
| `backup.py` | Backup and restore workflows |
| `extension_policy.py`, `extensions/*` | Extension policy and bundled extensions |
| `android-helper/*`, `gui/android_emulator.py` | Android helper / device integration; verify exact dependencies before porting |
| `playlist_navigation.py` | Playlist/navigation workflow |
| `bulk_proxy.py` | Bulk proxy workflows |
| `updater.py` | Update detection and update installation |
| `.github/workflows/*` | Build, release and utility automation pipelines |

Repository-level utility workflows that are not browser features must still be catalogued and either carried forward, replaced by a better integrated equivalent, or explicitly marked out of scope with a reason. They must not disappear accidentally during the rewrite.

## F. Build, release and support

- Windows installer / executable, macOS package and Android APK.
- Version number, update checks, release notes and in-app update flow.
- CI validation, automated tests, smoke tests and downloadable build artifacts.
- Secure signing configuration; no signing keys or credentials committed to source.
- User-facing diagnostics and useful logs.
- Migration documentation and a clear list of platform-specific limitations.

## G. Completion standard

A checklist item is complete only after all of the following are true:

1. The feature exists in the relevant Trickster 3 client or service.
2. The UI/API exposes it where appropriate.
3. Data persists across app restarts and profile reopen.
4. Profile isolation and credential handling are verified.
5. Import/export, backup and cross-device sync preserve the relevant settings.
6. Automated tests cover the behaviour where practical.
7. A platform smoke test verifies the actual runtime behaviour.
8. Documentation states platform limitations accurately.

**Do not label Trickster 3 as feature-complete until every Trickster 2 source module and every documented API action has a recorded disposition and every required feature has passed its completion standard.**
