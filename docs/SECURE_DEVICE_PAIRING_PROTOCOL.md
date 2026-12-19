# Secure device pairing protocol (implementation contract)

Status: design contract; this document does not claim that remote pairing is implemented.

## Trust boundaries

- The existing Windows automation API is loopback-only and uses a locally stored bearer token. It is not a remote fleet transport.
- Inventory registration is metadata only. A registered device remains `unpaired` until the pairing handshake completes.
- A device agent may execute only explicitly supported, allow-listed fleet jobs. Pairing must never grant arbitrary shell access.

## Pairing flow

1. An already authenticated owner session requests a pairing invitation for a specific fleet and role.
2. The coordinator generates a cryptographically random, single-use code with at least 128 bits of entropy, a short expiry (target: five minutes), and a strict attempt limit. Store only a keyed hash of the code.
3. The target agent displays the code and its device identity. The owner enters/approves it on the trusted coordinator UI and verifies the platform, device class and display name.
4. The agent creates a device key pair in OS-backed secure storage where available. Private keys never leave the device.
5. The coordinator and agent exchange ephemeral keys and establish an authenticated channel. Bind the handshake transcript to fleet ID, device ID, both nonces, key fingerprints, protocol version and requested capabilities.
6. The coordinator issues a revocable device credential scoped to that device and the approved capabilities. The one-time invitation is consumed atomically.
7. The device reports a first heartbeat. Only then may the dashboard show it as online/paired.

## Transport and credential requirements

- Use TLS 1.3 for network transport; validate the coordinator certificate and hostname. Do not disable certificate validation.
- Use a mutually authenticated device identity (client certificate or an equivalent signed challenge protocol) after enrollment.
- Keep refresh credentials in Windows Credential Manager/DPAPI, macOS Keychain, or Android Keystore. Never store secrets in inventory JSON, logs, app preferences in plaintext, or Git.
- Scope every request to fleet ID, device ID, allowed capabilities and credential expiry. Reject cross-device credential reuse.
- Rotate credentials and support immediate revocation. Revocation must invalidate active sessions, not merely hide a row in the UI.
- Use request IDs, timestamps and nonces; reject stale/replayed commands. Make mutating job submission idempotent.

## Heartbeat and liveness

Heartbeat payload:
- protocol version, device ID, app version, agent version;
- current status and a bounded capability list;
- UTC observation timestamp and monotonically increasing sequence number;
- optional CPU, memory and free-storage measurements with units.

The coordinator must derive liveness from receipt time, not trust the agent's claimed timestamp. Suggested initial policy: online while a valid heartbeat was received within 90 seconds; mark stale/offline after that threshold. Make the threshold configurable and expose the last successful receipt time. Missing telemetry is unknown, not zero.

## Remote command safety

- Commands are typed jobs from an allow-list (browser compatibility, profile integrity, privacy regression, performance smoke, screenshot capture).
- Validate schema, target device, profile ownership, resource budget and expiry before queueing.
- Require owner approval for destructive operations, profile deletion, data export, or actions that affect personal browsing data.
- Support cancellation, bounded execution time, concurrency limits and audit events.
- Do not expose arbitrary command execution, hidden persistence, account creation, messaging campaigns, CAPTCHA bypass or anti-abuse evasion.

## Required tests before enabling remote pairing

- expired, reused, brute-forced and revoked invitation rejection;
- wrong fleet/device binding and tampered handshake rejection;
- invalid certificate, expired credential and key rotation handling;
- replayed heartbeat/command rejection and sequence rollback;
- offline transition, reconnect and clock-skew handling;
- least-privilege capability enforcement and cross-device authorization denial;
- secret redaction and credential absence from exported inventory;
- agent restart and secure-storage failure behavior.

## Completion criteria

Pairing is not complete until Windows, macOS and Android agents implement the handshake, secure key storage and authenticated transport; integration tests exercise two independent installations; the dashboard shows heartbeat-derived liveness; revocation is enforced; and CI produces successful platform build artifacts. Documentation, inventory rows, local API tokens and emulator discovery do not satisfy these criteria.
