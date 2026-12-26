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
- Windows/macOS main desktop app: Separate Fleet Schedule, Website Scheduler and Android Emulator entries in the sidebar. Fleet Schedule provides the seven Trickster 2 configuration fields, a themed JSON editor, Save configuration, Stop fleet, Start fleet and live QA status. Each laptop independently runs its assigned portion.
- Device inventory: local machine shown; manually added devices remain explicitly marked as inventory-only until secure pairing exists.
- Android emulators on Windows/macOS development hosts: discover installed AVDs; create from an installed SDK system image; start, stop and delete from the dedicated Android Emulator screen. This controls the desktop host's Android SDK, not emulators running on a remote phone.
- Website research scheduler: add public URLs, run immediately or at 15-minute to 7-day intervals, pause/resume/delete schedules, and view saved results. Captures page title, readable text, links and optional keyword matches. Website jobs run while Trickster is open and automatic website scheduling is enabled. Separate Pause all/Resume all controls preserve the individual enabled settings, and requests in progress may finish. The website scraper is independent of the fleet QA scheduler.
- Scraper safeguards: public-routable hosts only, robots.txt checks, descriptive user agent, 2 MB page limit, request timeouts and no login/CAPTCHA/access-control bypass.
- Local automation API: authenticated loopback routes for emulator lifecycle and scraper schedules.

## Fleet Schedule configuration

The editor uses the familiar Trickster 2 keys. Example for local authorised QA:

```json
{
  "machine_index": 0,
  "timezone": "Australia/Melbourne",
  "operating_hour": 11,
  "api_url": "http://127.0.0.1:8765",
  "api_token": "",
  "profile_ids": [],
  "campaigns": [
    {"id": "integrity", "kind": "profile_integrity"},
    {"id": "privacy", "kind": "privacy_regression"}
  ]
}
```

- Set machine_index from 0 to 12, using the same ordered list of profile IDs on all participating laptops. With exactly 1,000 IDs, the partition sizes match Trickster 2 (133, 133, eight groups of 67, and three groups of 66); other counts are apportioned proportionally. An empty profile_ids array uses all profiles on this computer only. Assigned explicit IDs must exist locally.
- The daily window starts at operating_hour in the selected IANA timezone and lasts eight elapsed hours. QA passes are due at offsets 0, 2, 4 and 6 hours. Timezone data is included in packaged builds. On a daylight-saving transition the elapsed idle time may vary. Start during the window to catch up on the due passes, or wait for the next window. The app must remain open.
- api_url sets the native authenticated loopback API (default port 8765; custom loopback ports are supported). Leave api_token blank to use the OS credential vault. An explicitly entered token is used only for the current Start operation; it is never persisted or printed in diagnostics. Start enables the native local API if needed. Stop the fleet before changing configuration or shutting down the API.
- The campaigns array contains named QA jobs: profile_integrity checks each assigned profile's actual Gecko configuration, privacy_regression checks its privacy protection settings, and local_endpoint tests an operator-owned loopback HTTP service once per machine/pass (provide url, expected_status and optional expected_text). Local endpoint checks never send API credentials or follow redirects. No public clip playback, engagement actions, browser identity rotation or third-party media campaigns are executed. Old campaign objects containing clips must be converted to explicit QA jobs.
- At most three QA requests run concurrently. Stop fleet prevents new checks; in-progress checks may finish. The local daily ledger records success/failure by machine, day, pass, profile and campaign definition to prevent duplicate execution after restart. Start does not auto-resume after app exit; the operator must start it explicitly.
- Fleet QA configuration, progress and result counts are local to each laptop. Fleet Schedule does not change the separate website scheduler or Android Emulator.

## Not yet implemented
- Authenticated cross-device pairing, heartbeat/online status, remote device commands and remote fleet job execution.
- Centralised remote QA orchestration, automatic cross-device profile-ID mapping, browser-rendering automation beyond local read-only configuration checks, and remote retry/cancellation. Each local controller currently operates independently.
- Browser-rendered scraping for JavaScript-heavy pages, custom CSS/XPath selectors, authenticated sessions or structured field mapping.
- Android-phone-side emulator hosting (Android devices are clients; Android SDK emulators are created on a desktop host).

A stage is complete only after its platform implementation, tests and build artefacts pass. A schema or specification alone is not a completed UI or remote-control feature.
