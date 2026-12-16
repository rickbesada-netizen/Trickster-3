# Trickster 2 → Trickster 3 fingerprint migration

The source catalogue is Trickster 2's profile_pools.py and device templates. Its structured device and locale data has been migrated to shared/device-catalogue.json, then bundled unchanged for both applications.

## Imported catalogue

| Catalogue | Entries |
|---|---:|
| Windows GPU profiles | 44 |
| macOS GPU profiles | 11 |
| Android phones | 20 |
| Android tablets | 5 |
| iOS reference devices | 9 |
| Locale / timezone / geolocation presets | 34 |

The catalogue carries GPU vendor/renderer strings, font lists, device models, viewport dimensions, device scale factor, hardware concurrency and memory reference values, plus locale/timezone/geolocation combinations. The three original named templates (Windows NVIDIA desktop, Windows Intel laptop and macOS Apple M2 desktop) are also migrated without Chromium user-agent strings or placeholder proxy credentials.

## Per-profile and per-platform identity

Each Trickster 3 profile can hold separate configurations under platform_fingerprints.windows, platform_fingerprints.android, platform_fingerprints.macos and platform_fingerprints.ios. This avoids one platform's device preset overwriting another platform's identity when the same profile is synced.

The Windows editor selects a Windows GPU/device class and locale. The Android editor selects an Android phone/tablet and locale. Each application reads its own platform-specific record. Duplicating a profile keeps its selected device family but creates fresh per-profile canvas/audio seeds for each platform record.

## What is deliberately not copied verbatim

Trickster 2's fingerprint_injection.js and Chrome user-agent strings target Chromium. They are not injected into Firefox/GeckoView. Trickster 3 keeps Gecko's native, version-correct user agent by default; its profile records contain a unique canvas/audio seed for future engine work, but both modes remain native until a Gecko implementation is tested.

## Support boundaries

| Setting | Windows Firefox | Android GeckoView |
|---|---|---|
| Per-profile device preset and independent platform record | Implemented foundation | Implemented foundation |
| Locale / accepted languages | Applied through Firefox preferences | Applied through GeckoView runtime/preferences |
| Screen / viewport mode | Window size only; not full screen spoofing | Mobile/desktop viewport mode; not custom physical display |
| WebGL vendor/renderer | Firefox preference applied; requires runtime verification | Gecko preference applied; requires runtime verification |
| Hardware concurrency | Firefox/GeckoView cap preference applied; cannot exceed host cores | Firefox/GeckoView cap preference applied; runtime verification pending |
| Device memory | Stored as reference; not overridden | Stored as reference; not overridden |
| Fonts | Catalogue metadata; OS font inventory is unchanged | Catalogue metadata; OS font inventory is unchanged |
| Timezone / geolocation | Stored; runtime override not implemented | Stored; runtime override not implemented |
| Canvas/audio seeded noise | Custom seeds stored; not applied | Custom seeds stored; not applied |
| Built-in Gecko fingerprint resistance | Optional native Firefox protection | Optional native GeckoView protection |
| WebRTC | Existing proxy privacy preferences | Existing proxy privacy preferences |

macOS presets are included for a future native macOS Firefox build. iOS entries are retained as reference data only: iOS browsers are required to use Apple's WebKit engine, so they cannot be treated as Gecko profiles. No platform is described as having identical fingerprints merely because the profile settings are shared.