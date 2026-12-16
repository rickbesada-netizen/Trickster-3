# Trickster 3 feature parity specification

Trickster 3 combines the user's existing Profile Browser and Trickster 2 feature sets in a new repository. Trickster 2 and ProfileBrowser remain unchanged.

## Non-negotiable product requirements

1. Windows and Android use the Gecko engine family: desktop Mozilla Firefox on Windows and Mozilla GeckoView on Android.
2. One shared, versioned profile model is the source of truth for profile identity and settings.
3. Profile IDs, templates, device catalogue entries, proxy settings and portable fingerprint configuration sync across platforms.
4. Every profile has isolated persistent browser storage. Profiles must never share cookies, site storage, history or cache accidentally.
5. Existing profiles and data are not silently overwritten during import, migration or sync. Conflicts must be visible and recoverable.
6. A setting is only marked supported when it is applied and tested on that platform. Unsupported, partial and diagnostic-only settings must be identified in the UI.
7. Never claim that a user-agent or JavaScript override makes a device undetectable, or that Windows and Android fingerprints are identical. OS, GPU, fonts, hardware, Firefox build and GeckoView integration naturally differ.

## Profile Browser functionality to carry forward

- Profile creation, editing, deletion, duplication and grouping.
- Separate cookies, cache, site storage, history and permissions for every profile.
- Multiple tabs within a profile, back/forward, refresh and saved tab sessions.
- Bookmarks and per-profile browsing history.
- Incognito/temporary profiles that erase their own data on close.
- Per-profile HTTP/HTTPS/SOCKS proxy configuration, authentication where supported, connection tests and fail-closed proxy behaviour.
- Tracker/ad request blocking, third-party-cookie controls and mixed-content protections where supported.
- Privacy dashboard with blocked-request counts, observed hosts, permission controls and fingerprint diagnostics.
- Per-site camera, microphone and location permissions, plus download controls.
- Download manager with progress, pause/resume/cancel and download history.
- Encrypted profile backup/restore, profile import/export and safe reset.
- App lock, updater and release pipeline.

## Trickster 2 functionality to carry forward

- Fingerprint device catalogue and realistic device presets/templates (migrated into `shared/device-catalogue.json`; 44 Windows GPU entries, 11 macOS GPU entries, 20 Android phone entries, 5 Android tablet entries, 9 iOS reference entries and 34 locale entries).
- Profile-specific user agent, browser identity, locale/language, timezone and geolocation.
- Screen dimensions, viewport, device scale factor, touch/mobile flags and hardware concurrency/device-memory settings.
- WebGL vendor/renderer, canvas and audio diagnostics/configuration, font inventory and WebRTC leak controls, subject to engine/platform capability.
- Proxy credentials, bulk proxy assignment, proxy testing and profile/proxy consistency checks.
- Template generation, profile cloning and batch profile creation.
- Fingerprint diagnostics, profile health checks and consistency warnings (including proxy exit country/timezone/locale mismatches).
- Cloud profile sync, session/cookie transfer where technically and securely supported, encrypted backup and conflict handling.
- Automation API, local browser control and task/job queue.
- Remote PC/device connection, client/device management, team/organisation access and role-based permissions.
- Windows installer, versioned releases, update detection and in-app update flow.

## Platform capability contract

| Capability | Windows Firefox | Android GeckoView | Contract |
|---|---|---|---|
| Shared profile metadata, templates, IDs | Yes | Yes | Same schema |
| Isolated persistent profile storage | Yes | Yes | Separate storage per profile |
| Cookies, site storage and history | Native Firefox profile | GeckoView profile storage | Never share a live profile directory across platforms |
| UA, language, timezone | Firefox preferences where available | GeckoView settings/preferences where available | Verify actual runtime value |
| Screen, DPR, touch, hardware | Partly | Partly | Do not fake unsupported values in UI |
| WebGL, canvas, audio, fonts | Engine/OS-dependent | Engine/OS-dependent | Diagnostic first; only expose tested controls |
| Proxy | Firefox profile preferences | GeckoView proxy API/settings | Auth and SOCKS support tested independently |
| Extensions | Firefox-supported extensions | GeckoView-supported extension subset | Show compatibility per platform |
| Automation | Firefox WebDriver/BiDi capability | GeckoView app-controlled automation API | Separate adapters, shared task model |
| Cloud sync and backup | Shared backend | Shared backend | Encrypt secrets; conflict-safe sync |

## Delivery stages

### Stage 0 — Foundation (in progress)
- Trickster 2 device catalogue imported and shared across Windows and Android builds.
- Shared profile schema and capability reporting.
- Windows Firefox launcher with persistent per-profile Firefox directories.
- Android GeckoView multi-profile browser with a persistent profile catalogue and separate Gecko profile storage for each profile.
- CI for Windows tests and Android debug APK.

### Stage 1 — Profile Browser parity
- Windows desktop profile CRUD, rename/group/duplicate/delete and Firefox launching.
- Android GeckoView multi-profile CRUD, profile switching, tabs, private browsing profiles and session-related tools.
- Windows/macOS profile-level private browsing mode and disposable temporary profiles with browser-data cleanup on exit.
- Android temporary private profiles are erased after Gecko shuts down; stale temporary profiles are cleaned when the manager resumes.
- Persistent per-profile Gecko storage.
- Tabs, bookmarks, history, saved sessions and downloads.
- Temporary profiles and safe deletion/reset.
- Permissions, tracker protection and privacy dashboard.

### Stage 2 — Trickster fingerprint and proxy parity
- Shared device catalogue transferred from Trickster 2 and bundled for Windows and Android.
- Initial Windows fingerprint editor and Android device/locale preset selector.
- Per-profile fingerprint records include device family/model, GPU strings, font list, screen/DPR, CPU/memory metadata, locale, timezone, geolocation and unique canvas/audio seeds.
- Gecko applies only the currently supported preferences; seeded canvas/audio, OS font substitution, hardware concurrency/device memory and custom timezone/geolocation overrides remain unsupported or diagnostic-only.
- Windows/macOS per-profile HTTP proxy authentication through OS credential vault and a temporary Firefox extension; SOCKS4/5 routing and fail-closed proxy checks.
- Per-profile WebRTC policies on desktop and Android; authenticated SOCKS5, bulk proxy assignment and proxy test UI remain outstanding.
- Diagnostics and profile health/consistency reports.

### Stage 3 — Data portability and sync
- Windows/macOS/Android: portable JSON profile config import/export with profile-ID preservation when the ID is free. The shared bundle carries each platform's independent fingerprint settings, but not cookies, browser databases or saved passwords.
- Windows/macOS: password-encrypted full-folder backups including Firefox profile data.
- Android: password-encrypted full-profile archives including Gecko profile files, bookmarks, history, tab sets, saved logins and proxy credentials; restore creates a new local profile and re-encrypts secrets with the receiving device's Android Keystore.
- Android cloud profile metadata/config sync is present; conflict-aware cross-platform sync and safe session transfer still need verification.
- Session transfer using supported browser export mechanisms; never copy a live profile database between OSes.
- Conflict detection and restore points.

### Stage 4 — Automation and fleet
- Local automation API and task queue.
- Remote Windows device agent and device/client inventory.
- Team/organisation roles, audit history and job monitoring.

### Stage 5 — Packaging and releases
- Signed Windows installer and automatic update flow.
- Android signed APK and release update flow.
- CI tests, smoke tests, release artifacts and version changelog.

## Definition of done

A feature is not complete because its control appears in the interface. It is complete only when:
- the setting is persisted in the shared profile model;
- it is applied by the platform adapter or clearly marked unsupported;
- it survives closing and reopening the profile;
- it does not leak data into another profile;
- it has automated tests where practical and a documented device smoke test;
- sync/import/export handles it without silently dropping or overwriting data.
