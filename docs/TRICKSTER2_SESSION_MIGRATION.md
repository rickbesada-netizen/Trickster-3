# Trickster 2 session migration (Windows)

Trickster 2 stores Chromium browser data separately from its profile JSON, under
`profiles/user_data/<profile_id>`. A JSON-only profile import does **not** carry
website logins.

Trickster 3 now has a local cookie migration bridge in
`windows/trickster/session_migration.py`. It uses the source Chromium executable
to read its own cookies (important because Windows protects Chromium cookie
values with the Windows user account), then writes compatible cookies into the
target Firefox profile's `cookies.sqlite`. No cookie values are sent to cloud
sync.

## Current limits

- This bridge currently migrates cookies only. It does not yet migrate local
  storage, IndexedDB, service-worker state, browser cache, or saved passwords.
- Some sites bind sessions to browser/device characteristics, IP address,
  passkeys, or other state. Those sessions may still ask for sign-in after import.
- The source Trickster 2 profile and target Trickster 3 profile must both be
  closed during migration.
- This is a same-Windows-device migration. Chromium's Windows-protected cookie
  store cannot be transparently decrypted on another device.
- Cross-platform migration to Android needs a separate export/import path;
  Android cannot read Windows DPAPI-protected Chromium cookies.

The migration bridge is a component, not yet a complete user-facing import
workflow. Do not describe the current JSON profile importer as transferring
website sessions until the UI invokes this bridge and the remaining storage
types are handled.
