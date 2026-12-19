# Trickster 3 device fleet and test scheduling

## Purpose

The fleet manager is a device inventory and browser quality-assurance system for devices the owner controls or is authorised to test. It is not an account-farming, campaign-spamming, CAPTCHA-bypass, or anti-abuse evasion system.

## Product areas

### Device inventory
- Pair Windows desktops, Windows laptops, macOS computers, Android phones, Android tablets and authorised Android emulators.
- Display online/offline/busy/error state, app version, last heartbeat and supported test capabilities.
- Allow labels, groups, machine aliases and per-device notes.
- Show CPU, memory and free-storage telemetry only when the device agent explicitly reports it.
- Revoke a device pairing and rotate its device credential.

### Fleet dashboard
- Search, filter and group devices by platform, class, status and labels.
- View active jobs, recent results, version drift and devices requiring updates.
- Export inventory and diagnostic reports without exporting credentials.

### Test scheduler
- Schedule browser compatibility, profile-integrity, privacy-regression, performance-smoke and screenshot-capture jobs.
- Target one device, a selected group or all eligible paired devices.
- Support queued, running, succeeded, failed and cancelled states, with per-device logs and retry controls.
- Respect device availability and resource limits; provide pause, cancel and concurrency controls.
- Use explicit owner-authorised schedules. No hidden execution or persistence.

### Android emulator manager
- Discover configured Android SDK emulators on a paired development workstation.
- Create, start, stop and delete emulator instances through the local Android SDK.
- Offer standard device definitions (phone/tablet), Android API level, resolution and RAM settings.
- Clearly label emulators separately from physical phones and report their actual runtime capabilities.
- Do not claim that an emulator is indistinguishable from a physical device.

### Profile and configuration management
- Keep browser profiles isolated and preserve independent Windows, macOS and Android settings.
- Support profile templates, duplicate, bulk creation, safe export/import, encrypted backups and conflict-aware sync.
- Bulk operations are limited to administrative profile maintenance and authorised QA test setup.
- Never bulk-create accounts, automate campaigns or messages, or rotate identities to bypass platform enforcement.

## Security model
- Pair devices using short-lived, one-time pairing codes.
- Store device credentials in OS secure storage; never commit tokens, passwords or private keys.
- Use authenticated transport, per-organisation access control, role-based permissions and audit events.
- Require explicit approval before remote actions that affect user data or launch a test.
- Restrict agents to an allow-listed set of QA job types and validated arguments.
- Redact secrets, cookies, passwords, authorization headers and personal data from logs.
- Support device revocation, job cancellation, retention limits and audit export.

## Capacity and limits
The application should not impose arbitrary low profile/device counts. Actual capacity is bounded by device RAM, CPU, disk, network, OS limits, emulator overhead and backend quotas. The scheduler must use configurable concurrency and back-pressure rather than promising unlimited simultaneous execution.

## Delivery sequence
1. Shared fleet/job schema and validation.
2. Local device inventory and pairing on Windows/macOS/Android.
3. Heartbeats, status dashboard and capability reporting.
4. QA job queue, scheduler, per-device results and cancellation.
5. Android SDK emulator lifecycle manager on supported desktop hosts.
6. Organisation roles, audit trail, encrypted configuration sync and fleet health reporting.
7. Cross-platform UI integration and automated tests.

A stage is complete only after its platform implementation, tests and build artefacts pass. A schema or specification alone is not a completed UI or remote-control feature.
