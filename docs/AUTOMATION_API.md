# Trickster 3 local automation API

The desktop app exposes a loopback-only JSON API for local automation tools. It binds to `127.0.0.1` only and requires a bearer token stored in the operating-system credential vault.

## Start

- In the desktop manager, choose **Automation API**.
- Or run `python -m trickster api` from the `windows/` directory.

The desktop UI displays the token once when the server starts. Keep it private. The API stops when the desktop app or CLI process exits.

## Routes

| Method | Route | Purpose |
|---|---|---|
| GET | `/health` | Health check |
| GET | `/profiles` | List profile IDs, names, groups and proxy status |
| GET | `/profiles/{id}` | Read a profile configuration; credential references are omitted |
| GET | `/tasks` | List in-memory automation tasks |
| GET | `/tasks/{task_id}` | Read task status and result |
| POST | `/tasks` | Queue `create_profile`, `duplicate_profile`, `delete_profile` or `launch_profile` actions |
| POST | `/profiles` | Create a profile from `{"name":"..." }` |
| POST | `/profiles/{id}/duplicate` | Duplicate a profile; optional JSON `name` |
| POST | `/profiles/{id}/launch` | Launch normal Firefox and return its process ID |
| DELETE | `/profiles/{id}` | Delete a profile and its stored proxy credential |

Every request requires:

```http
Authorization: Bearer YOUR_LOCAL_TOKEN
```

Example:

```bash
curl http://127.0.0.1:8765/profiles \
  -H "Authorization: Bearer YOUR_LOCAL_TOKEN"
```

Tasks run asynchronously and their status is retained in memory until the app exits. The API does not bind to a LAN address, has no CORS access, and never returns proxy passwords. Profile launches that require authenticated proxy WebDriver handling are not currently supported by the API route.
