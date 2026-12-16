from __future__ import annotations

import argparse
import json
import sys

from .launcher import launch_firefox
from .profiles import create_profile, list_profiles, load_profile


def main() -> int:
    parser = argparse.ArgumentParser(prog="trickster", description="Trickster 3 Firefox profile manager")
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create", help="Create an isolated Gecko profile")
    create.add_argument("name")
    create.add_argument("--id")

    commands.add_parser("list", help="List saved profiles")

    launch = commands.add_parser("launch", help="Launch Firefox using a saved profile")
    launch.add_argument("profile_id")
    launch.add_argument("--firefox")

    args = parser.parse_args()
    try:
        if args.command == "create":
            print(json.dumps(create_profile(args.name, args.id), indent=2))
        elif args.command == "list":
            print(json.dumps(list_profiles(), indent=2))
        elif args.command == "launch":
            profile = load_profile(args.profile_id)
            print(f"Launching Firefox profile: {profile['name']}")
            driver = launch_firefox(profile, args.firefox)
            print("Firefox is running. Press Ctrl+C here to close this session.")
            try:
                driver.get("about:blank")
                while True:
                    input("Press Enter to close Firefox...")
                    break
            finally:
                driver.quit()
        return 0
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
