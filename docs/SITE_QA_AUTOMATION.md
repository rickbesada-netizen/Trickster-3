# Site QA Automation

Trickster 3 includes a first-stage, generic website QA plan manager. It is designed for smoke checks against sites the operator owns or is authorised to test.

## Current capabilities

- Save, edit, list and delete named QA plans.
- Define a start URL and up to 20 exact allowed origins.
- Define up to 100 ordered QA steps:
  - `navigate`: navigate to a URL on an allowed origin.
  - `wait`: wait for 0–60 seconds.
  - `wait_for_selector`: wait for a CSS selector, with a 1–120 second timeout.
  - `assert_text`: require visible page text to contain the supplied text.
  - `assert_url`: require the current URL to match a regular expression.
- Plans are stored locally in the user's Trickster 3 configuration directory, in `site-qa-plans.json`.

## Example plan

```json
{
  "name": "Storefront smoke test",
  "start_url": "https://shop.example.com/",
  "allowed_origins": ["https://shop.example.com"],
  "steps": [
    { "kind": "wait_for_selector", "selector": "main h1", "timeout_seconds": 15 },
    { "kind": "assert_text", "text": "Shop" },
    { "kind": "navigate", "url": "https://shop.example.com/contact" },
    { "kind": "assert_url", "pattern": "/contact(?:\\?.*)?$" }
  ]
}
```

## Local API

The token-protected loopback API exposes:

- `GET /site-qa/plans`
- `POST /site-qa/plans` — create a plan using the plan object as the request body.
- `POST /site-qa/plans/{id}/save` — update an existing plan using the plan object as the request body.
- `DELETE /site-qa/plans/{id}`

The local API remains bound to `127.0.0.1` and requires its bearer token.

## Validation and safety

URLs must use HTTP or HTTPS and cannot contain embedded credentials. The start URL and every navigation step must match one of the explicitly allowed origins. The manager only stores test definitions at this stage; it does not yet execute browser steps, schedule runs, autoplay media, generate views, or modify engagement analytics.

## Not yet implemented

- Running plans through a selected Trickster browser profile.
- Bounded parallel execution, cancellation and per-step results.
- Device targeting and Android execution.
- Scheduled recurring QA runs.
- Player-specific test adapters for verifying play/pause controls and playlist navigation.
