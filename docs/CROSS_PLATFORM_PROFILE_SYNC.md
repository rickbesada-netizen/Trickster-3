# Trickster 3 cross-platform profile synchronisation

## Contract

All native Trickster 3 clients use the same profile-v2 JSON document defined by
`shared/profile.schema.json`. The complete document is synchronised, not a
platform-specific projection. In particular, `platform_fingerprints.windows`,
`platform_fingerprints.macos`, `platform_fingerprints.android`, and
`platform_fingerprints.ios` must be preserved when any client reads or writes
a profile.

A profile created on Windows therefore remains visible on Android and macOS.
Each client applies only the configuration for its own runtime; it must not
delete or replace configurations belonging to other platforms.

## Cloud storage

The migration `202612170001_trickster3_profiles.sql` creates
`public.trickster3_profiles`, separate from Trickster 2's legacy
`browser_profiles` table. The row key is `(org_id, profile_id)`; the
JSONB document stores the complete profile. Row-level security restricts
access to members of the owning organisation.

Apply the migration to the configured Supabase project before enabling native
cloud writes. The migration file being present in GitHub does not mean it has
been deployed to the live database.

## Synchronisation rules

1. Use the same organisation membership and authenticated account on all clients.
2. Upload and download the entire profile document, including all platform
   fingerprint records and custom preset references.
3. Never write native Trickster 3 data to the legacy Trickster 2 table.
4. Never sync OS credential-vault references or proxy passwords. Keep secrets
   in each device's secure credential store and re-prompt when unavailable.
5. Use `revision` and `content_hash` for optimistic concurrency. If the
   remote revision changed since the local base revision, retain both versions
   as a conflict instead of silently overwriting either.
6. Deletions must use explicit tombstones; absence from one device's local list
   is not a deletion instruction.
7. Cache the last successfully downloaded document for offline viewing and
   queue local edits for upload when connectivity returns.
8. Browser cookies, sessions, cache, and other live browsing data are not part
   of a fingerprint/profile configuration sync.

## Runtime honesty

A shared profile means shared configuration and metadata. It does not mean that
every browser engine can emulate every hardware property. Each client must
report which values are applied, approximated, stored only, or unsupported.
Never describe a saved device preset as a verified device-level spoof.
