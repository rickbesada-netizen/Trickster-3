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

## Current implementation status
- Windows/macOS main desktop app: Separate Fleet Schedule, Website Scheduler and Android Emulator entries in the sidebar. Fleet Schedule provides a themed JSON editor, Save configuration, Stop fleet, Start fleet and live status.
- Device inventory: local machine shown; manually added devices remain explicitly marked as inventory-only until secure pairing exists.
- Android emulators on Windows/macOS development hosts: discover installed AVDs; create from an installed SDK system image; start, stop and delete from the dedicated Android Emulator screen. This controls the desktop host's Android SDK, not emulators running on a remote phone.
- Website research scheduler: add public URLs, run immediately or at 15-minute to 7-day intervals, pause/resume/delete schedules, and view saved results. Captures page title, readable text, links and optional keyword matches. Jobs run while Trickster is open and the fleet is active. Stop fleet persists the paused state and prevents new automatic requests; in-flight requests may finish. Per-job enabled settings are retained. The editable JSON is schema_version 1 with a jobs array (name, url, interval_minutes, keywords, enabled, and existing id). A missing id adds a job; removing an entry removes its schedule but not its stored result files. The older Trickster 2 campaign JSON is not supported.
- Scraper safeguards: public-routable hosts only, robots.txt checks, descriptive user agent, 2 MB page limit, request timeouts and no login/CAPTCHA/access-control bypass.
- Local automation API: authenticated loopback routes for emulator lifecycle and scraper schedules.

## Not yet implemented
- Authenticated cross-device pairing, heartbeat/online status, remote device commands and remote fleet job execution.
- A multi-device QA job scheduler with device targeting, concurrency, retries and cancellation.
- Browser-rendered scraping for JavaScript-heavy pages, custom CSS/XPath selectors, authenticated sessions or structured field mapping.
- Android-phone-side emulator hosting (Android devices are clients; Android SDK emulators are created on a desktop host).

A stage is complete only after its platform implementation, tests and build artefacts pass. A schema or specification alone is not a completed UI or remote-control feature.
