from __future__ import annotations

import argparse
import json
import sys

from .launcher import launch_firefox, open_firefox
from .guard import close_all
from .api_server import start_api_server
from .profiles import (
    create_profile, delete_profile, duplicate_profile, export_profile,
    import_profile, list_profiles, load_profile,
)


def main() -> int:
    parser = argparse.ArgumentParser(prog="trickster", description="Trickster 3 Gecko profile manager")
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create", help="Create an isolated Gecko profile")
    create.add_argument("name")
    create.add_argument("--id")

    commands.add_parser("list", help="List saved profiles")
    commands.add_parser("gui", help="Open the Trickster desktop interface")
    commands.add_parser("api", help="Start the token-protected local automation API")

    launch = commands.add_parser("launch", help="Launch Firefox using a saved profile")
    launch.add_argument("profile_id")
    launch.add_argument("--firefox")

    duplicate = commands.add_parser("duplicate", help="Duplicate a profile configuration")
    duplicate.add_argument("profile_id")
    duplicate.add_argument("--name")

    delete = commands.add_parser("delete", help="Delete a profile and its local browser data")
    delete.add_argument("profile_id")
    delete.add_argument("--keep-data", action="store_true")

    export = commands.add_parser("export", help="Export profile configuration (not cookies)")
    export.add_argument("profile_id")
    export.add_argument("destination")

    imp = commands.add_parser("import", help="Import a profile configuration as a new profile")
    imp.add_argument("source")
    imp.add_argument("--name")

    args = parser.parse_args()
    try:
        if args.command == "create":
            print(json.dumps(create_profile(args.name, args.id), indent=2))
        elif args.command == "list":
            print(json.dumps(list_profiles(), indent=2))
        elif args.command == "api":
            server, token = start_api_server()
            print("Trickster 3 local API listening at http://127.0.0.1:8765")
            print("Authorization: Bearer " + token)
            print("Keep this token private. Press Ctrl+C to stop the API.")
            try:
                input()
            finally:
                server.shutdown(); server.server_close(); close_all()
        elif args.command == "launch":
            profile = load_profile(args.profile_id)
            print(f"Launching Firefox profile: {profile['name']}")
            proxy = profile.get("platform_fingerprints", {}).get("windows", {}).get("settings", {}).get("proxy") or profile.get("settings", {}).get("proxy") or {}
            if proxy.get("password_ref"):
                driver = launch_firefox(profile, args.firefox)
                print("Firefox is running with authenticated proxy support. Press Enter to close this session.")
                try:
                    driver.get(profile.get("start_url") or "about:blank")
                    input()
                finally:
                    driver.quit()
            else:
                process = open_firefox(profile, args.firefox)
                print(f"Firefox is running as a normal desktop process (PID {process.pid}).")
                try:
                    process.wait()
                finally:
                    close_all()
        elif args.command == "duplicate":
            print(json.dumps(duplicate_profile(args.profile_id, args.name), indent=2))
        elif args.command == "delete":
            delete_profile(args.profile_id, delete_browser_data=not args.keep_data)
            print(f"Deleted profile {args.profile_id}.")
        elif args.command == "export":
            print(export_profile(args.profile_id, args.destination))
        elif args.command == "import":
            print(json.dumps(import_profile(args.source, args.name), indent=2))
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
