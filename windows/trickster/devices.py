"""My Computers: this computer reports in to your Trickster account and runs what you
send it from another computer or the phone app (open, close, close all, and a few
changes). Uses the same cloud tables as Trickster 2, so both apps and the phone see
each other's computers.
"""
from __future__ import annotations

import hashlib
import json
import platform
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from .profiles import PROFILE_ROOT

ONLINE_SECONDS = 45     # no report for this long = offline (same as Trickster 2)
HEARTBEAT_SECONDS = 15
POLL_SECONDS = 3
COMMANDS = ("open", "close", "close_all")
IDENTITY = PROFILE_ROOT.parent / "this-computer.json"


def _make_id() -> str:
    # "t3" keeps it apart from Trickster 2 on the same PC, so each app only picks up its own commands.
    try:
        user = Path.home().name
    except Exception:
        user = ""
    raw = f"t3|{platform.system()}|{platform.node()}|{uuid.getnode()}|{user}"
    return "t3-" + hashlib.sha1(raw.encode()).hexdigest()[:12]


def load_identity() -> dict[str, str]:
    try:
        data = json.loads(IDENTITY.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    changed = False
    if not data.get("device_id"):
        data["device_id"], changed = _make_id(), True
    if not data.get("name"):
        data["name"], changed = (platform.node() or "This computer") + " (Trickster 3)", True
    if changed:
        try:
            IDENTITY.parent.mkdir(parents=True, exist_ok=True)
            IDENTITY.write_text(json.dumps(data), encoding="utf-8")
        except OSError:
            pass
    return data


class Agent:
    """Background loop. `host` gives it: opened() -> list of ids, open(id), close(id),
    close_all() -> int, find(ref) -> id or None, label(id) -> str, manage(args) -> (ok, msg)."""

    def __init__(self, cloud: Any, host: Any, version: str, signed_in: Callable[[], bool]) -> None:
        self.cloud, self.host, self.version, self.signed_in = cloud, host, version, signed_in
        self.ident = load_identity()
        self.last_error = ""
        self._last_beat = 0.0
        self._first = True
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def device_id(self) -> str:
        return self.ident["device_id"]

    @property
    def name(self) -> str:
        return self.ident["name"]

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="my-computers", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            if self.signed_in():
                self.tick()
            self._stop.wait(POLL_SECONDS)

    def tick(self) -> None:
        if time.monotonic() - self._last_beat >= HEARTBEAT_SECONDS:
            self.report()
        try:
            for command in self.cloud.claim_commands(self.device_id):
                self.run(command)
        except Exception as exc:
            self.last_error = f"Couldn't check for commands: {exc}"

    def report(self) -> None:
        try:
            opened = [self.host.label(i) for i in self.host.opened()]
            self.cloud.report_device(self.device_id, self.name, opened, self.version)
            self._last_beat = time.monotonic()
            self.last_error = ""
            if self._first:
                self._first = False
                self._drop_old_copies()
        except Exception as exc:
            self.last_error = f"Couldn't report in: {exc}"
            self._last_beat = time.monotonic()   # don't hammer the account while it's failing

    def _drop_old_copies(self) -> None:
        """A reinstall can leave an offline entry with this computer's name: take it off the list."""
        for d in self.devices():
            if d["name"] == self.name and not d["this"] and not d["online"]:
                try:
                    self.cloud.remove_device(d["device_id"])
                except Exception:
                    pass

    def run(self, command: dict[str, Any]) -> tuple[bool, str]:
        ok, message = False, ""
        try:
            kind, ref = command.get("command"), command.get("profile_id")
            if kind == "close_all":
                ok, message = True, f"closed {self.host.close_all()} profile(s)"
            elif kind in ("open", "close"):
                found = self.host.find(ref)
                if found is None:
                    message = f"profile '{ref}' isn't on this computer (pull your profiles first)"
                elif kind == "open":
                    self.host.open(found)
                    ok, message = True, f"opened {self.host.label(found)}"
                elif found in self.host.opened():
                    self.host.close(found)
                    ok, message = True, f"closed {self.host.label(found)}"
                else:
                    message = f"{self.host.label(found)} wasn't open"
            elif kind == "manage":
                ok, message = self.host.manage(command.get("args") or {})
            else:
                message = f"unknown command '{kind}'"
        except Exception as exc:
            message = str(exc) or type(exc).__name__
        try:
            self.cloud.finish_command(str(command["id"]), ok, message)
        except Exception as exc:
            self.last_error = f"Couldn't report a command: {exc}"
        self.report()
        return ok, message

    # ---- controller side ----
    def devices(self) -> list[dict[str, Any]]:
        out = []
        for d in self.cloud.list_devices():
            ago = d.get("seconds_ago")
            if ago is None:
                ago = 10 ** 9
            out.append({"device_id": d["device_id"], "name": d.get("name") or d["device_id"],
                        "online": int(ago) <= ONLINE_SECONDS, "seconds_ago": int(ago),
                        "open_profiles": d.get("open_profiles") or [], "app_version": d.get("app_version") or "",
                        "this": d["device_id"] == self.device_id})
        return out

    def send(self, device_ids: list[str], command: str, profile: str = "") -> dict[str, Any]:
        if command not in COMMANDS:
            raise ValueError("Unknown command.")
        if command != "close_all" and not profile.strip():
            raise ValueError("Type the profile's name or NO. first.")
        devices = {d["device_id"]: d for d in self.devices()}
        sent, skipped = [], []
        for device in device_ids:
            d = devices.get(device)
            if d is None:
                skipped.append(device)
            elif not d["online"]:
                skipped.append(d["name"] + " (offline)")
            else:
                self.cloud.add_command(device, command, profile.strip() or None)
                sent.append(d["name"])
        return {"sent": sent, "skipped": skipped}

    def activity(self) -> list[dict[str, Any]]:
        names = {d["device_id"]: d["name"] for d in self.devices()}
        label = {"open": "Open", "close": "Close", "close_all": "Close all", "manage": "Change"}
        rows = []
        for c in self.cloud.recent_commands():
            what = label.get(c.get("command"), c.get("command"))
            if c.get("profile_id"):
                what += " " + str(c["profile_id"])
            if c.get("command") == "manage":
                what += " (" + str((c.get("args") or {}).get("action") or "") + ")"
            rows.append({"when": c.get("created_at"), "device": names.get(c.get("device_id"), c.get("device_id")),
                         "what": what, "status": c.get("status"), "note": (c.get("result") or {}).get("message", "")})
        return rows

    def rename(self, name: str) -> str:
        name = name.strip()[:60]
        if not name:
            raise ValueError("Give this computer a name.")
        self.ident["name"] = name
        IDENTITY.parent.mkdir(parents=True, exist_ok=True)
        IDENTITY.write_text(json.dumps(self.ident), encoding="utf-8")
        self._last_beat = 0.0
        return name
