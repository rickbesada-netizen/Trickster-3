# Trickster 3 Android

The Android client embeds Mozilla GeckoView, so Android and Windows both use the Gecko engine family.

## Build

Open this `android/` directory in Android Studio, or run:

```bash
gradle :app:assembleDebug
```

Requires JDK 17 and Android SDK 36. GeckoView is fetched from Mozilla's Maven repository.

## Current implementation

- GeckoView-based browser surface.
- Basic address/search bar.
- One browser session for the initial app shell.

## Next Android milestones

- Shared profile model and profile picker.
- Separate persistent Gecko runtime data for each profile.
- Per-profile proxy and locale settings.
- Import/export and secure profile backup.
- Android instrumentation tests.

The initial screen is a foundation, not yet the full multi-profile browser.
