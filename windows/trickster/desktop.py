"""The Windows and macOS app: a small native window around the web-style screen in web/.

The screen calls Api.call(name, args). Everything that happens on its own (a profile closing, a
message) is collected here and picked up by the screen's regular "pulse".
"""
from __future__ import annotations

import os
import platform
import re
import subprocess
import sys
import threading
import json
import time
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path
from typing import Any, Callable

from . import android_emulator, appearance, guard, netfix, profiles as store, taskbar, fingerprints
from .api_server import start_api_server
from .backups import create_backup, restore_backup
from .cloud_sync import CloudSync
from .devices import Agent
from . import tasks as taskstore
from . import autosignin
from .credentials import delete_proxy_password, get_proxy_password, set_proxy_password
from .launcher import launch_firefox, open_firefox
from . import proxy_relay
from .fleet import create_emulator, delete_emulator, discover_emulators, list_devices, start_emulator, stop_emulator
from . import scraper_scheduler
from .fleet_scheduler import FleetController
from .scraper_scheduler import add_job, delete_job as delete_scrape_job, latest_result, list_jobs, run_job, start_scheduler, stop_scheduler, update_job
from .security import has_app_pin, remove_app_pin, set_app_pin, verify_app_pin
from .updater import UpdateError, available_update, download, open_installer
from .version import BUILD_NUMBER, VERSION

netfix.install()

WEB = Path(__file__).with_name("web")
QUIET_DAYS = 14
MAX_AT_ONCE = 10
_UNLOCKED_ONLY_EXCEPTIONS = {"boot", "unlock", "pulse", "quit", "stay"}


class Problem(Exception):
    """A message to show as it is."""


def numbered(items: list[dict[str, Any]]) -> list[tuple[int, dict[str, Any]]]:
    """NO. 1, 2, 3… Account profiles come first in Trickster 2's order, then the ones made on this computer."""
    account = sorted((p for p in items if p.get("cloud_id")), key=lambda p: p["cloud_id"])
    local = sorted((p for p in items if not p.get("cloud_id")), key=lambda p: (str(p.get("created_at", "")), p["id"]))
    return list(enumerate(account + local, start=1))


def check_proxy(proxy: dict[str, Any] | None, password: str | None) -> str:
    """Asks an outside service which address it sees."""
    handler: dict[str, str] = {}
    if proxy:
        if proxy.get("type") not in ("http", "https", "ssl"):
            raise Problem("SOCKS proxies can't be checked here. Open the profile to test it.")
        login = f"{urllib.parse.quote(proxy['username'], safe='')}:{urllib.parse.quote(password or '', safe='')}@" if proxy.get("username") else ""
        address = f"http://{login}{proxy['host']}:{proxy['port']}"
        handler = {"http": address, "https": address}
    began = time.monotonic()
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler(handler)).open("https://api.ipify.org", timeout=20) as response:
            seen = response.read(100).decode("ascii", "replace").strip()
    except OSError as exc:
        raise Problem(("The proxy didn't work, so websites won't load in this profile." if proxy else "No connection.") + f" ({exc})") from exc
    lead = "The proxy works." if proxy else "No proxy is set, so this is your own address."
    return f"{lead} Websites see {seen}. Took {int((time.monotonic() - began) * 1000)} ms."


class Api:
    """Only call() is visible to the screen; pywebview ignores names that start with an underscore."""

    def __init__(self) -> None:
        self._window: Any = None
        self._cloud = CloudSync()
        self._locked = has_app_pin()
        self._platform = "windows" if platform.system() == "Windows" else "macos"
        self._open: dict[str, tuple[Callable[[], bool], Callable[[], None]]] = {}
        self._opening: set[str] = set()
        self._events: list[dict[str, Any]] = []
        self._lock = threading.RLock()
        self._server: Any = None
        self._token = ""
        self._leaving = False
        self._update: dict[str, Any] | None = None
        self._used: set[str] = set()
        self._progress = ""
        self._pulling = threading.Lock()
        self._fleet_controller = FleetController(store.PROFILE_ROOT.parent / "fleet-config.json")
        autosignin.configure(store.PROFILE_ROOT.parent / "autosignin")
        start_scheduler()
        guard.on_closed = lambda name, reason: self._say(
            f"{name} was closed because {reason}. Open it again to carry on. The filter will be back on.", "filter")
        self._agent = Agent(self._cloud, _Host(self), VERSION, self._cloud_on)
        self._agent.start()

    def _cloud_on(self) -> bool:
        try:
            return self._cloud.signed_in()
        except Exception:
            return False

    def call(self, name: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
        self._used.add(str(name))
        action = getattr(self, "_do_" + str(name), None)
        if action is None:
            return {"error": f"Unknown action: {name}"}
        if self._locked and name not in _UNLOCKED_ONLY_EXCEPTIONS:
            return {"error": "Trickster is locked."}
        try:
            return {"ok": action(**(args or {}))}
        except (Problem, UpdateError) as exc:
            return {"error": str(exc)}
        except Exception as exc:  # the screen shows it instead of failing silently
            return {"error": str(exc) or type(exc).__name__}

    # ---- helpers ----
    def _say(self, text: str, kind: str = "info") -> None:
        with self._lock:
            self._events.append({"kind": kind, "text": text})

    def _proxy_of(self, profile: dict[str, Any], even_if_off: bool = False) -> dict[str, Any] | None:
        if not even_if_off and profile.get("settings", {}).get("proxy_off"):
            return None
        own = profile.get("platform_fingerprints", {}).get(self._platform, {}).get("settings", {}).get("proxy")
        return own or profile.get("settings", {}).get("proxy") or None

    def _running(self) -> list[str]:
        with self._lock:
            for key in [k for k, (alive, _close) in self._open.items() if not alive()]:
                self._open.pop(key)
            return sorted(set(self._open) | self._opening)

    def _edit(self, id: str, **changes: Any) -> None:
        profile = store.load_profile(id)
        profile.update(changes)
        store.save_profile(profile)

    def _row(self, number: int, p: dict[str, Any]) -> dict[str, Any]:
        own = p.get("platform_fingerprints", {}).get(self._platform, {})
        settings = {**p.get("settings", {}), **own.get("settings", {})}
        proxy = self._proxy_of(p, even_if_off=True)
        last = p.get("last_opened") or 0
        return {
            "id": p["id"], "number": number, "name": p["name"], "group": p.get("group") or "General", "client": p.get("client") or "",
            "start_url": p.get("start_url") or "", "notes": p.get("notes") or "", "pinned": bool(p.get("pinned")), "last": last,
            "attention": bool(last) and time.time() * 1000 - last > QUIET_DAYS * 86_400_000,
            "device": (own.get("fingerprint") or p.get("fingerprint") or {}).get("device_model") or "Native Firefox",
            "locale": " · ".join(str(x) for x in (settings.get("locale"), settings.get("timezone_id")) if x),
            "proxy": {k: proxy.get(k) or "" for k in ("type", "host", "port", "username")} if proxy else None,
            "proxy_off": bool(proxy) and bool(p.get("settings", {}).get("proxy_off")),
            "warning": p.get("proxy_auth_status") or "", "private": bool(settings.get("private_browsing")), "temporary": bool(settings.get("temporary")),
            "account": bool(p.get("cloud_id")),
        }

    # ---- start and state ----
    def _do_boot(self) -> dict[str, Any]:
        theme, layout = appearance.load()
        return {"locked": self._locked, "theme": theme, "layout": layout, "themes": appearance.THEMES, "layouts": appearance.LAYOUTS,
                "version": VERSION, "build": BUILD_NUMBER, "system": "Windows" if self._platform == "windows" else "macOS"}

    def _do_state(self) -> dict[str, Any]:
        try:
            email = self._cloud.email if self._cloud.signed_in() else ""
        except Exception:
            email = ""
        return {"profiles": [self._row(n, p) for n, p in numbered(store.list_profiles())], "open": self._running(), "email": email,
                "pin": has_app_pin(), "api": self._server is not None}

    def _do_pulse(self) -> dict[str, Any]:
        with self._lock:
            events, self._events = self._events, []
        return {"open": self._running(), "events": events, "progress": self._progress}

    # ---- profiles ----
    def _do_fingerprint_catalogue(self) -> dict[str, Any]:
        """Return only presets supported by this desktop Gecko build."""
        platform_name = self._platform
        catalogue = fingerprints.load_catalogue()
        classes = ("phone", "tablet") if platform_name == "android" else ("desktop", "laptop")
        return {
            "platform": platform_name,
            "classes": list(classes),
            "presets": {kind: fingerprints.available_presets(platform_name, kind) for kind in classes},
            "locales": catalogue.get("locales", []),
            "saved": fingerprints.load_saved_presets(),
            "platform_labels": {key: value.get("label", key) for key, value in catalogue.get("platforms", {}).items()},
            "platform_support": {"windows": "Windows desktop build", "macos": "macOS desktop build", "android": "Android app", "ios": "Reference only — iOS requires WebKit and is not a Gecko target"},
        }

    def _do_fingerprint_save(self, name: str, device_class: str, preset_label: str, locale_label: str) -> list[dict[str, str]]:
        return fingerprints.save_named_preset(name, self._platform, device_class, preset_label, locale_label)

    def _do_fingerprint_delete(self, name: str) -> list[dict[str, str]]:
        return fingerprints.delete_named_preset(name, self._platform)

    def _do_fingerprint_randomize(self, ids: list[str]) -> str:
        if not ids:
            raise Problem("Select at least one profile, or choose All profiles.")
        running = set(self._running())
        todo = [i for i in ids if i not in running]
        if not todo:
            raise Problem("Those profiles are open. Close them first, then change their fingerprint settings.")
        applied = []
        failed = 0
        total = len(todo)
        for i, profile_id in enumerate(todo, 1):
            try:
                profile = store.load_profile(profile_id)
                choice = fingerprints.apply_random_device_preset(profile, self._platform)
                store.save_profile(profile)
            except (OSError, ValueError):
                failed += 1
                continue
            applied.append(f"{profile.get('name', profile_id)}: {choice['preset_label']} / {choice['locale_label']}")
            if total > 50:
                self._progress = f"Randomising fingerprints: {i:,} of {total:,}"
        self._progress = ""
        done = len(applied)
        if not done:
            raise Problem("Couldn't change any profiles. They may be open, or their files are locked (close Trickster add-ons or antivirus and retry).")
        detail = "; ".join(applied) if done <= 20 else f"{applied[0]}; …"
        msg = f"Created independent random configurations for {done:,} profile(s). {detail}. Close and reopen profiles to use the new settings."
        extra = []
        if len(ids) > total:
            extra.append(f"{len(ids) - total} open")
        if failed:
            extra.append(f"{failed} locked")
        if extra:
            msg += f" (Skipped {', '.join(extra)}.)"
        return msg

    def _do_fingerprint_apply(self, ids: list[str], device_class: str, preset_label: str, locale_label: str) -> str:
        if not ids:
            raise Problem("Select at least one profile.")
        running = set(self._running())
        todo = [i for i in ids if i not in running]
        if not todo:
            raise Problem("Those profiles are open. Close them first, then change their fingerprint settings.")
        total = len(todo)
        done = failed = 0
        for i, profile_id in enumerate(todo, 1):
            try:
                profile = store.load_profile(profile_id)
                fingerprints.apply_device_preset(profile, self._platform, device_class, preset_label, locale_label)
                store.save_profile(profile)
            except (OSError, ValueError):
                failed += 1
                continue
            done += 1
            if total > 50:
                self._progress = f"Applying fingerprints: {i:,} of {total:,}"
        self._progress = ""
        if not done:
            raise Problem("Couldn't change any profiles. They may be open, or their files are locked (close Trickster add-ons or antivirus and retry).")
        msg = f"Applied {preset_label} and {locale_label} to {done:,} profile(s). Close and reopen profiles to use the new settings."
        extra = []
        if len(ids) > total:
            extra.append(f"{len(ids) - total} open")
        if failed:
            extra.append(f"{failed} locked")
        if extra:
            msg += f" (Skipped {', '.join(extra)}.)"
        return msg

    def _do_create(self, name: str, device_class: str = "", preset_label: str = "", locale_label: str = "Melbourne, AU") -> str:
        profile = store.create_profile(name)
        if device_class and preset_label:
            fingerprints.apply_device_preset(profile, self._platform, device_class, preset_label, locale_label)
            store.save_profile(profile)
        return profile["id"]

    def _do_create_many(self, name: str, count: int = 1, client: str = "", group: str = "", device_class: str = "", preset_label: str = "", locale_label: str = "Melbourne, AU") -> int:
        """Makes several profiles at once: "Client" with 5 gives Client 1 ... Client 5."""
        base = name.strip()
        if not base:
            raise Problem("Give the profiles a name.")
        try:
            count = int(count)
        except (TypeError, ValueError):
            raise Problem("How many profiles? Type a number from 1 to 1000.")
        if not 1 <= count <= 1000:
            raise Problem("Make between 1 and 1000 profiles at a time.")
        made = 0
        for n in range(1, count + 1):
            if self._leaving:
                break
            profile = store.create_profile(base if count == 1 else f"{base} {n}")
            if client.strip():
                profile["client"] = client.strip()[:80]
            if group.strip():
                profile["group"] = group.strip()[:80]
            if device_class and preset_label:
                fingerprints.apply_device_preset(profile, self._platform, device_class, preset_label, locale_label)
            store.save_profile(profile)
            made += 1
            self._progress = f"Making profiles: {made:,} of {count:,}"
        self._progress = ""
        return made

    def _do_temporary(self) -> None:
        profile = store.create_profile("Temporary private profile")
        profile["settings"].update(temporary=True, private_browsing=True)
        store.save_profile(profile)
        self._start(profile["id"])

    def _do_rename(self, id: str, name: str) -> None:
        if not name.strip():
            raise Problem("Give the profile a name.")
        self._edit(id, name=name.strip()[:120])

    def _do_client(self, id: str, client: str) -> None:
        self._edit(id, client=client.strip()[:80])

    def _do_notes(self, id: str, notes: str) -> None:
        self._edit(id, notes=notes.strip()[:5000])

    def _do_pin(self, id: str, on: bool) -> None:
        self._edit(id, pinned=bool(on))

    def _do_group(self, ids: list[str], group: str) -> None:
        for id in ids:
            self._edit(id, group=group.strip()[:80] or "General")

    def _do_private(self, id: str, on: bool) -> None:
        profile = store.load_profile(id)
        profile.setdefault("settings", {})["private_browsing"] = bool(on)
        store.save_profile(profile)

    def _do_duplicate(self, id: str) -> str:
        return store.duplicate_profile(id)["id"]

    def _do_delete(self, id: str) -> None:
        if id in self._running():
            raise Problem("Close this profile before deleting it.")
        if store.load_profile(id).get("cloud_id"):
            self._cloud.forget(id)
        store.delete_profile(id)

    # ---- proxy and start page ----
    def _do_connection(self, id: str) -> dict[str, Any]:
        profile = store.load_profile(id)
        proxy = self._proxy_of(profile, even_if_off=True) or {}
        return {"type": proxy.get("type") or "http", "host": proxy.get("host") or "", "port": proxy.get("port") or "", "username": proxy.get("username") or "",
                "password": get_proxy_password(id) or "", "start_url": profile.get("start_url") or ""}

    def _do_set_connection(self, id: str, type: str, host: str, port: str, username: str, password: str, start_url: str) -> None:
        profile = store.load_profile(id)
        start = start_url.strip()
        if start and not re.match(r"https?://", start, re.I):
            start = "https://" + start
        host, username, proxy = host.strip(), username.strip(), None
        if host:
            if not re.fullmatch(r"[A-Za-z0-9._:\[\]-]+", host):
                raise Problem("Enter only the proxy's host, such as proxy.example.com.")
            if not str(port).strip().isdigit() or not 1 <= int(port) <= 65535:
                raise Problem("The port must be a number between 1 and 65535.")
            if type not in ("http", "socks4", "socks5"):
                raise Problem("Choose HTTP, SOCKS4 or SOCKS5.")
            if type != "http" and (username or password):
                raise Problem("SOCKS proxies with a login don't work in Firefox. Use HTTP instead.")
            if password and not username:
                raise Problem("Enter the proxy username as well as its password.")
            proxy = {"type": type, "host": host, "port": int(port), "username": username or None, "password_ref": id if password else None}
        elif str(port).strip() or username or password:
            raise Problem("Enter the proxy's host, or clear the other proxy boxes for no proxy.")
        if proxy and password:
            set_proxy_password(id, password)
        else:
            delete_proxy_password(id)
        profile.setdefault("settings", {})["proxy"] = proxy
        own = profile.get("platform_fingerprints", {}).get(self._platform, {}).get("settings", {})
        if own.get("proxy"):
            own["proxy"] = proxy   # otherwise the older one kept for this system would still win
        profile["start_url"] = start
        profile.pop("proxy_auth_status", None)
        store.save_profile(profile)

    # ---- many proxies at once ----
    def _chosen(self, ids: list[str] | None, numbers: str | None) -> list[str]:
        """The profiles a bulk change applies to: the ticked ones, or NO.s like 1-500 or 3,7,20-25."""
        ordered = numbered(store.list_profiles())
        if numbers and numbers.strip().lower() in ("all", "*", "every", "everything"):
            return [p["id"] for _n, p in ordered]
        if numbers and numbers.strip():
            wanted: set[int] = set()
            for part in re.split(r"[,\s]+", numbers.strip()):
                if not part:
                    continue
                m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
                if not m:
                    raise Problem(f"“{part}” isn't a NO. or a range like 1-500.")
                a, b = int(m.group(1)), int(m.group(2) or m.group(1))
                wanted.update(range(min(a, b), max(a, b) + 1))
            chosen = [p["id"] for n, p in ordered if n in wanted]
        else:
            keep = set(ids or [])
            chosen = [p["id"] for _n, p in ordered if p["id"] in keep]
        if not chosen:
            raise Problem("No profiles chosen. Tick some, or type NO.s like 1-500, or all.")
        return chosen

    @staticmethod
    def _parse_proxy(line: str) -> dict[str, Any]:
        t, kind = line.strip(), "http"
        m = re.match(r"^(https?|socks5h?|socks4)://", t, re.I)
        if m:
            kind = m.group(1).lower().replace("https", "http").replace("socks5h", "socks5")
            t = t[m.end():]
        m = re.fullmatch(r"([^:@\s]+):([^@\s]*)@([^:\s]+):(\d+)/?", t)
        if m:
            user, pw, host, port = m.group(1), m.group(2), m.group(3), m.group(4)
        else:
            m = re.fullmatch(r"([^:,\s]+):(\d+)/?(?:[,:]([^,:]*)(?:[,:](.*))?)?", t)
            if not m:
                raise Problem(f"Couldn't read the proxy “{line.strip()[:60]}”. Use host:port:username:password.")
            host, port, user, pw = m.group(1), m.group(2), (m.group(3) or "").strip(), (m.group(4) or "").strip()
        if not 1 <= int(port) <= 65535:
            raise Problem(f"Bad port in “{line.strip()[:60]}”.")
        if kind != "http" and (user or pw):
            raise Problem("SOCKS proxies with a login don't work in Firefox. Use the provider's HTTP port.")
        return {"type": kind, "host": host, "port": int(port), "username": user, "password": pw}

    def _expand_ports(self, line: str) -> list[dict[str, Any]]:
        """A port range on one line - au.decodo.com:30001-30500:user:pass - becomes one
        proxy per port (how providers like Decodo give out many sticky IPs)."""
        m = re.search(r":(\d{2,5})-(\d{2,5})(?=[:,/]|$)", line.strip())
        if not m:
            return [self._parse_proxy(line)]
        a, b = int(m.group(1)), int(m.group(2))
        if not (1 <= a <= 65535 and 1 <= b <= 65535) or abs(b - a) > 20000:
            raise Problem(f"Port range {a}-{b} doesn't look right.")
        step = 1 if b >= a else -1
        text = line.strip()
        return [self._parse_proxy(text[:m.start()] + f":{port}" + text[m.end():]) for port in range(a, b + step, step)]

    def _put_proxy(self, id: str, proxy: dict[str, Any] | None) -> None:
        profile = store.load_profile(id)
        settings = profile.setdefault("settings", {})
        if proxy:
            settings["proxy"] = {"type": proxy["type"], "host": proxy["host"], "port": proxy["port"],
                                 "username": proxy["username"] or None, "password_ref": id if proxy["password"] else None}
            if proxy["password"]:
                set_proxy_password(id, proxy["password"])
            else:
                delete_proxy_password(id)
        else:
            settings["proxy"] = None
            delete_proxy_password(id)
        settings.pop("proxy_off", None)
        own = profile.get("platform_fingerprints", {}).get(self._platform, {}).get("settings", {})
        if own.get("proxy"):
            own["proxy"] = settings["proxy"]   # otherwise an older per-system copy would still win
        profile.pop("proxy_auth_status", None)
        store.save_profile(profile)

    def _do_proxies(self, action: str, ids: list[str] | None = None, numbers: str | None = None,
                    text: str = "", repeat: bool = False) -> str:
        """Bulk proxy changes for hundreds or thousands of profiles at once."""
        if action == "assign" and not (ids or (numbers or "").strip()):
            chosen = []   # fine: every line can name its own profile NO. instead
        else:
            chosen = self._chosen(ids, numbers)
        running = set(self._running())
        done = skipped = 0
        if action in ("off", "on"):
            for id in chosen:
                profile = store.load_profile(id)
                if not self._proxy_of(profile, even_if_off=True):
                    skipped += 1
                    continue
                settings = profile.setdefault("settings", {})
                if action == "off":
                    settings["proxy_off"] = True
                else:
                    settings.pop("proxy_off", None)
                store.save_profile(profile)
                done += 1
            verb = "Turned off" if action == "off" else "Turned on"
            msg = f"{verb} the proxy for {done} profile{'' if done == 1 else 's'}."
            if skipped:
                msg += f" {skipped} had no proxy."
        elif action == "clear":
            for id in chosen:
                self._put_proxy(id, None)
                done += 1
            msg = f"Removed the proxy from {done} profile{'' if done == 1 else 's'}."
        elif action == "assign":
            lines = [l for l in text.splitlines() if l.strip() and not l.strip().startswith("#")]
            if not lines:
                raise Problem("Paste at least one proxy, one per line.")
            plan, used, skipped = self._assign_plan(lines, chosen, repeat)
            for id, proxy in plan:
                self._put_proxy(id, proxy)
                done += 1
            msg = f"Gave {done} profile{'' if done == 1 else 's'} a proxy."
            if used:
                msg += f" ({used} line{'' if used == 1 else 's'} aimed at a profile NO.)"
            if skipped:
                shown = "; ".join(l[:50] for l in skipped[:3])
                more = f" +{len(skipped) - 3} more" if len(skipped) > 3 else ""
                msg += (f" Skipped {len(skipped)} line{'' if len(skipped) == 1 else 's'} that aren't proxies: {shown}{more}")
            chosen = [pid for pid, _ in plan]
        else:
            raise Problem(f"Unknown proxy action: {action}")
        if chosen and running & set(chosen):
            msg += " Profiles that are open now use the change next time they open."
        return msg

    def _assign_plan(self, lines: list[str], chosen: list[str], repeat: bool) -> tuple[list[tuple[str, dict[str, Any]]], int, list[str]]:
        """Works out which proxy each profile gets, the same way as Trickster 2's Bulk assign.

        A line can start with a profile NO. to aim at it: ``14,host:port:user:pass`` or
        ``14-16,host:port:user:pass`` (same proxy for each), or a profile name before the comma.
        A line with no NO. in front joins the pool that is spread round-robin across every
        chosen profile not already aimed at above. With no NO. prefixes anywhere, the whole
        list is spread over the chosen profiles in NO. order, exactly as before.
        """
        ordered = numbered(store.list_profiles())
        by_num = {n: p["id"] for n, p in ordered}
        by_name = {}
        for _n, p in ordered:
            by_name[str(p.get("name") or "").strip().lower()] = p["id"]
            by_name[(str(p.get("name") or "").strip().lower() + ".json")] = p["id"]
        plan: list[tuple[str, dict[str, Any]]] = []
        aimed: set[str] = set()
        pool_lines: list[str] = []
        targeted_lines = 0
        skipped: list[str] = []

        def targets_of(head: str) -> list[str] | None:
            head = head.strip()
            m = re.fullmatch(r"(\d+)(?:-(\d+))?", head)
            if m:
                a, b = int(m.group(1)), int(m.group(2) or m.group(1))
                return [by_num[n] for n in range(min(a, b), max(a, b) + 1) if n in by_num]
            key = head.lower()
            if key in by_name:
                return [by_name[key]]
            return None

        for line in lines:
            head, sep, rest = line.strip().partition(",")
            ids = targets_of(head) if sep else None
            if ids is None:
                pool_lines.append(line)
                continue
            try:
                proxies = self._expand_ports(rest.strip())
            except Problem:
                skipped.append(line.strip())      # a NO. in front but the proxy is unreadable
                continue
            targeted_lines += 1
            for i, pid in enumerate(ids):
                proxy = proxies[0] if len(proxies) == 1 else proxies[i % len(proxies)]
                plan.append((pid, proxy))
                aimed.add(pid)

        pool: list[dict[str, Any]] = []
        for l in pool_lines:
            try:
                pool.extend(self._expand_ports(l))
            except Problem:
                skipped.append(l.strip())         # not a proxy (e.g. a stray sentence in the paste)
        remaining = [pid for pid in chosen if pid not in aimed]
        if pool and remaining:
            if len(pool) == 1:
                plan += [(pid, pool[0]) for pid in remaining]
            elif len(pool) >= len(remaining) or repeat:
                plan += [(pid, pool[i % len(pool)]) for i, pid in enumerate(remaining)]
            else:
                raise Problem(f"{len(pool)} proxies for {len(remaining)} profiles. Paste more, or tick "
                              "“Reuse the list from the top” to go round again.")
        elif pool and not remaining and not aimed:
            raise Problem("No profiles chosen for these proxies.")
        if not plan:
            if skipped:
                raise Problem(f"None of the {len(skipped)} line(s) were readable proxies. "
                              f"First: \u201c{skipped[0][:70]}\u201d")
            raise Problem("Nothing to assign. Check the profile NO.s and proxies.")
        # Keep each profile's last line if it appears twice.
        final: dict[str, dict[str, Any]] = {}
        for pid, proxy in plan:
            final[pid] = proxy
        return list(final.items()), targeted_lines, skipped

    def _do_check(self, id: str) -> str:
        return check_proxy(self._proxy_of(store.load_profile(id)), get_proxy_password(id))

    # ---- opening and closing ----
    def _start(self, id: str) -> None:
        with self._lock:
            if id in self._running():
                raise Problem("This profile is already open.")
            self._opening.add(id)
        try:
            profile = store.load_profile(id)
            temporary = bool(profile.get("settings", {}).get("temporary"))
            proxy = self._proxy_of(profile) or {}
            if proxy.get("password_ref") and not proxy_relay.can_relay(proxy):
                # Only a SOCKS proxy with a login still needs WebDriver; HTTP ones go
                # through the local relay and open as normal Firefox below.
                if temporary:
                    raise Problem("Temporary profiles can't use a SOCKS proxy with a login.")
                driver = launch_firefox(profile)
                process = driver.service.process
                data_dir = store.profile_path(id) / "firefox-data"
                entry = (lambda: process.poll() is None and guard.in_use(data_dir), driver.quit)
                with self._lock:
                    self._open[id] = entry
                try:
                    driver.get(profile.get("start_url") or "about:blank")
                except Exception as exc:
                    self._say(f"{profile['name']} is open, but its start page didn't load: {str(exc).splitlines()[0]}", "bad")
            else:
                process = open_firefox(profile)
                with self._lock:
                    self._open[id] = (lambda: process.poll() is None, lambda: guard.stop_process(process))
                if temporary:
                    threading.Thread(target=self._erase_after, args=(process, id), daemon=True).start()
            # Its own taskbar button with its NO. on it, like Trickster 2.
            try:
                number = next((n for n, p in numbered(store.list_profiles()) if p["id"] == id), 0)
                taskbar.follow(process, id, number)
            except Exception:
                pass
            if not temporary:
                self._edit(id, last_opened=int(time.time() * 1000))
        finally:
            with self._lock:
                self._opening.discard(id)

    def _erase_after(self, process: subprocess.Popen, id: str) -> None:
        process.wait()
        time.sleep(1)
        try:
            store.delete_profile(id)
        except Exception:
            store.cleanup_temporary_profiles()
        self._say("The temporary private profile was erased.", "refresh")

    def _do_open(self, ids: list[str]) -> str:
        running = set(self._running())
        waiting = [id for id in dict.fromkeys(ids) if id not in running]
        if not waiting:
            raise Problem("Already open." if len(ids) == 1 else "Those profiles are already open.")
        if len(waiting) > MAX_AT_ONCE:
            raise Problem(f"That's {len(waiting)} profiles. Open up to {MAX_AT_ONCE} at a time.")
        if len(waiting) == 1:
            self._start(waiting[0])
            return "Opened."
        failed = []
        for id in waiting:
            try:
                self._start(id)
            except Exception as exc:
                failed.append(f"{store.load_profile(id)['name']}: {exc}")
        if failed:
            raise Problem(f"Opened {len(waiting) - len(failed)} of {len(waiting)}. " + " ".join(failed)[:500])
        return f"Opened {len(waiting)} profiles."

    def _do_close(self, ids: list[str] | None = None) -> int:
        with self._lock:
            closing = [close for id, (_alive, close) in self._open.items() if ids is None or id in ids]
        threads = [threading.Thread(target=close, daemon=True) for close in closing]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(15)
        return len(threads)

    # ---- account ----
    def _do_sign_in(self, email: str, password: str) -> None:
        self._cloud.sign_in(email.strip(), password)   # the screen asks for the profiles next, so this returns at once

    def _do_pull(self) -> dict[str, int]:
        if not self._pulling.acquire(blocking=False):
            raise Problem("Your profiles are already being copied.")
        seen = [""]

        def progress(stage: str, done: int, total: int) -> None:
            if self._leaving:
                raise Problem("Stopped. The rest is copied next time.")
            if stage == "passwords" and seen[0] != stage:
                self._say("Your profiles are here.", "refresh")
            seen[0] = stage
            self._progress = f"Copying {'your profiles' if stage == 'profiles' else 'proxy passwords'}: {done:,} of {total:,}"
        try:
            return self._cloud.sync_profiles(progress)
        finally:
            self._progress = ""
            self._pulling.release()

    def _do_sign_out(self) -> None:
        self._cloud.sign_out()

    # ---- files ----
    def _pick(self, save: bool, kind: str, name: str = "") -> str | None:
        import webview
        types = {"json": ("Trickster profile (*.json)",), "t3backup": ("Encrypted Trickster backup (*.t3backup)",)}[kind]
        chosen = self._window.create_file_dialog(webview.SAVE_DIALOG if save else webview.OPEN_DIALOG, save_filename=name, file_types=types)
        if not chosen:
            return None
        path = chosen if isinstance(chosen, str) else chosen[0]
        return path if path.lower().endswith("." + kind) or not save else f"{path}.{kind}"

    @staticmethod
    def _file_name(profile: dict[str, Any], kind: str) -> str:
        return (re.sub(r"[^\w .-]", "_", profile["name"]).strip(" .")[:80] or "profile") + "." + kind

    def _do_export(self, id: str) -> str | None:
        path = self._pick(True, "json", self._file_name(store.load_profile(id), "json"))
        return path and str(store.export_profile(id, path))

    def _do_import(self) -> str | None:
        path = self._pick(False, "json")
        return path and store.import_profile(path)["id"]

    def _do_backup(self, id: str, password: str) -> str | None:
        if len(password) < 10:
            raise Problem("Use at least 10 characters for the backup password.")
        if id in self._running():
            raise Problem("Close this profile before backing it up.")
        path = self._pick(True, "t3backup", self._file_name(store.load_profile(id), "t3backup"))
        return path and str(create_backup(id, path, password))

    def _do_restore(self, password: str) -> str | None:
        path = self._pick(False, "t3backup")
        return path and restore_backup(path, password)["name"]

    def _do_folder(self) -> None:
        store.PROFILE_ROOT.mkdir(parents=True, exist_ok=True)
        if self._platform == "windows":
            os.startfile(str(store.PROFILE_ROOT))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["open", str(store.PROFILE_ROOT)])

    # ---- system ----
    def _do_look(self, theme: str, layout: str) -> None:
        if theme not in appearance.THEMES or layout not in appearance.LAYOUTS:
            raise Problem("Unknown look.")
        appearance.save(theme, layout)

    def _do_unlock(self, pin: str) -> None:
        if not verify_app_pin(pin):
            time.sleep(1)
            raise Problem("That PIN isn't right.")
        self._locked = False

    def _do_lock(self) -> None:
        if not has_app_pin():
            raise Problem("Set an app PIN first.")
        self._locked = True

    def _do_set_pin(self, pin: str, again: str) -> None:
        if has_app_pin():
            raise Problem("A PIN is already set.")
        if pin != again:
            raise Problem("The two PINs don't match.")
        set_app_pin(pin)

    def _do_remove_pin(self, pin: str) -> None:
        if not verify_app_pin(pin):
            time.sleep(1)
            raise Problem("That PIN isn't right.")
        remove_app_pin()

    def _do_api(self, on: bool) -> dict[str, Any]:
        if on and self._server is None:
            self._server, self._token = start_api_server()
        elif not on and self._server is not None:
            if self._fleet_controller.status()["active"]:
                raise Problem("Stop Fleet Schedule before turning off its local API.")
            self._server.shutdown(); self._server.server_close(); self._server = None
        port = self._server.server_address[1] if self._server else 8765
        return {"on": self._server is not None, "address": f"http://127.0.0.1:{port}", "token": self._token if self._server else ""}

    # ---- device fleet, Android emulators and website research scheduler ----
    # ---- Android Emulator (Google's official emulator; same as Trickster 2) ----
    @staticmethod
    def _android(result: dict[str, Any]) -> str:
        if not result.get("ok"):
            raise Problem(result.get("message") or "That didn't work.")
        return result.get("message") or "Done."

    def _do_android_status(self) -> dict[str, Any]:
        state = android_emulator.status()
        state["job"] = android_emulator.job_status()
        return state

    def _do_android_create(self, name: str = "") -> str:
        return self._android(android_emulator.create_phone(name or None))

    def _do_android_start(self, name: str) -> str:
        return self._android(android_emulator.start(name))

    def _do_android_stop(self, name: str) -> str:
        return self._android(android_emulator.stop(name))

    def _do_android_copy(self, name: str) -> str:
        return self._android(android_emulator.copy_phone(name))

    def _do_android_delete(self, name: str) -> str:
        return self._android(android_emulator.delete_phone(name))

    def _do_android_template(self, name: str = "") -> str:
        return self._android(android_emulator.set_template(name or ""))

    def _do_android_studio(self) -> None:
        import webbrowser
        webbrowser.open(android_emulator.ANDROID_STUDIO_URL)

    def _ensure_fleet_api(self, api_url: str) -> str:
        port = urllib.parse.urlsplit(api_url).port
        if self._server is None:
            self._server, self._token = start_api_server(port)
        elif self._server.server_address[1] != port:
            raise Problem(f"The local API is already on port {self._server.server_address[1]}. Update api_url or stop and restart the API.")
        return self._token

    def _do_fleet_config_read(self) -> dict[str, Any]:
        return self._fleet_controller.read()

    def _do_fleet_config_save(self, text: str, expected_text: str) -> dict[str, Any]:
        return self._fleet_controller.save(text, expected_text)

    def _do_fleet_status(self) -> dict[str, Any]:
        return self._fleet_controller.status()

    def _do_fleet_start(self, text: str, expected_text: str) -> dict[str, Any]:
        return self._fleet_controller.start(text, expected_text, self._ensure_fleet_api)

    def _do_fleet_stop(self) -> dict[str, Any]:
        return self._fleet_controller.stop()

    def _do_website_scheduler_status(self) -> dict[str, Any]:
        return scraper_scheduler.scheduler_status()

    def _do_website_scheduler_active(self, active: bool) -> dict[str, Any]:
        return scraper_scheduler.set_fleet_active(bool(active))

    def _do_fleet_schedule_state(self) -> dict[str, Any]:
        """Read schedules without scanning the Android SDK or starting emulator work."""
        return {"devices": list_devices(), "scrape_jobs": list_jobs()}

    def _do_fleet_state(self) -> dict[str, Any]:
        emulators, error = discover_emulators()
        return {"devices": list_devices(), "emulators": emulators, "emulator_error": error, "scrape_jobs": list_jobs()}

    def _do_emulator_create(self, name: str, system_image: str, device: str = "pixel_8") -> str:
        create_emulator(name, system_image, device)
        return f"Created Android emulator {name}."

    def _do_emulator_start(self, name: str) -> str:
        process = start_emulator(name)
        return f"Started Android emulator {name} (launcher PID {process.pid})."

    def _do_emulator_stop(self, name: str) -> str:
        rows, error = discover_emulators()
        item = next((row for row in rows if row["name"] == name), None)
        if error or not item or item.get("status") != "running" or not item.get("serial"):
            raise Problem("That Android emulator is not currently running.")
        stop_emulator(item["serial"])
        return f"Stopped Android emulator {name}."

    def _do_emulator_delete(self, name: str) -> str:
        delete_emulator(name)
        return f"Deleted Android emulator {name}."

    def _do_scrape_add(self, name: str, url: str, interval_minutes: int = 60, keywords: str = "") -> dict[str, Any]:
        terms = [part.strip() for part in keywords.split(",") if part.strip()]
        return add_job(name, url, int(interval_minutes), terms)

    def _do_scrape_run(self, id: str) -> dict[str, Any]:
        return run_job(id)

    def _do_scrape_toggle(self, id: str, enabled: bool) -> dict[str, Any]:
        return update_job(id, enabled=bool(enabled))

    def _do_scrape_delete(self, id: str) -> None:
        delete_scrape_job(id)

    def _do_scrape_result(self, id: str) -> dict[str, Any]:
        return latest_result(id) or {}

    def _do_classic(self) -> None:
        """The older window, which still has the fingerprint and diagnostics screens."""
        if guard.open_count():
            raise Problem("Close your open profiles first.")
        command = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, str(Path(__file__).parents[1] / "run_gui.py")]
        subprocess.Popen([*command, "--classic"], env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})

    # ---- Profile Task Manager ----
    def _task_profile_names(self) -> dict:
        return {p["id"]: str(p.get("name") or p["id"]) for p in store.list_profiles()}

    def _heal_profiles(self, entries: list, by_number: dict, by_name: dict, ids: set) -> list:
        """Resolve a profiles list (profile IDs, numbers '5', ranges '1-10' or
        names) into real profile IDs using prebuilt maps. Lets older tasks that
        stored bare numbers find their profiles again."""
        out: list[str] = []
        for raw in (entries or []):
            tok = str(raw).strip()
            if not tok:
                continue
            m = re.match(r"^(\d+)\s*-\s*(\d+)$", tok)
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                out += [by_number[str(n)] for n in range(min(a, b), max(a, b) + 1) if str(n) in by_number]
            elif tok in ids:
                out.append(tok)
            elif tok.isdigit():
                if tok in by_number:
                    out.append(by_number[tok])
                # a number with no matching profile is dropped
            elif tok.lower() in by_name:
                out.append(by_name[tok.lower()])
            else:
                out.append(tok)  # keep unknown ID so a deleted profile still shows as missing
        seen, deduped = set(), []
        for pid in out:
            if pid not in seen:
                seen.add(pid); deduped.append(pid)
        return deduped

    def _profile_maps(self):
        ordered = numbered(store.list_profiles())
        by_number = {str(n): p["id"] for n, p in ordered}
        by_name = {str(p.get("name") or "").lower(): p["id"] for n, p in ordered if p.get("name")}
        ids = {p["id"] for n, p in ordered}
        return by_number, by_name, ids

    def _resolve_task_profiles(self, entries: list) -> list:
        by_number, by_name, ids = self._profile_maps()
        return self._heal_profiles(entries, by_number, by_name, ids)

    def _task_view(self, t: dict, names: dict) -> dict:
        nd = taskstore.next_due(t)
        profs = t.get("profiles", [])
        done = set(t.get("done", []))
        assignments = [{"id": pid, "label": names.get(pid, pid),
                        "done": pid in done, "missing": pid not in names} for pid in profs]
        done_n = sum(1 for pid in profs if pid in done)
        return {**t,
                "profile_names": [names.get(pid, pid) for pid in profs],
                "missing": [pid for pid in profs if pid not in names],
                "assignments": assignments,
                "progress": {"done": done_n, "total": len(profs)},
                "next_due": nd.strftime("%Y-%m-%d %H:%M") if nd else "",
                "due_now": taskstore.is_due(t)}

    def _profiles_need_heal(self, entries: list, by_number: dict) -> bool:
        """True only when the list has number/range tokens AND they all resolve
        on this computer — guards against wiping a task on a machine missing
        those profiles."""
        has_num = False
        for raw in (entries or []):
            tok = str(raw).strip()
            if not tok:
                continue
            m = re.match(r"^(\d+)\s*-\s*(\d+)$", tok)
            if m:
                has_num = True
                a, b = int(m.group(1)), int(m.group(2))
                if any(str(n) not in by_number for n in range(min(a, b), max(a, b) + 1)):
                    return False
            elif tok.isdigit():
                has_num = True
                if tok not in by_number:
                    return False
        return has_num

    def _do_tasks(self) -> dict:
        names = self._task_profile_names()
        by_number, by_name, ids = self._profile_maps()
        tasks = taskstore.load_tasks()
        changed = False
        for t in tasks:
            if not self._profiles_need_heal(t.get("profiles", []), by_number):
                continue
            healed = self._heal_profiles(t.get("profiles", []), by_number, by_name, ids)
            if healed != t.get("profiles", []):
                t["profiles"] = healed
                t["done"] = [d for d in t.get("done", []) if d in healed]
                changed = True
        if changed:
            taskstore.save_tasks(tasks)
        rows = [self._task_view(t, names) for t in tasks]
        rows.sort(key=lambda t: (0 if t["due_now"] else 1, {"high": 0, "normal": 1, "low": 2}.get(t["priority"], 1), -t["created_at"]))
        return {"tasks": rows, "groups": sorted({t["group"] for t in rows if t.get("group")})}

    def _task_by_id(self, tasks: list, task_id: str) -> dict:
        for t in tasks:
            if t["id"] == task_id:
                return t
        raise Problem("That task no longer exists.")

    def _log(self, task: dict, what: str) -> None:
        task["last_activity"] = int(time.time() * 1000)
        task.setdefault("history", []).append({"at": task["last_activity"], "what": what[:200]})
        task["history"] = task["history"][-50:]

    def _do_task_save(self, fields: dict) -> dict:
        fields = dict(fields or {})
        if not str(fields.get("name") or "").strip():
            raise Problem("Give the task a name.")
        tasks = taskstore.load_tasks()
        task_id = str(fields.get("id") or "").strip()
        clean = taskstore.validate_task(fields)
        if clean is None:
            raise Problem("Couldn't read that task. Check the fields and try again.")
        if task_id:
            existing = self._task_by_id(tasks, task_id)
            clean["id"] = task_id
            clean["created_at"] = existing.get("created_at", clean["created_at"])
            clean["history"] = existing.get("history", [])
            clean["done"] = existing.get("done", clean.get("done", []))
            self._log(clean, "edited")
            tasks = [clean if t["id"] == task_id else t for t in tasks]
        else:
            self._log(clean, "created")
            tasks.append(clean)
        taskstore.save_tasks(tasks)
        return {"ok": True, "id": clean["id"]}

    def _do_task_duplicate(self, id: str) -> None:
        tasks = taskstore.load_tasks()
        orig = self._task_by_id(tasks, id)
        copy = taskstore.validate_task({**orig, "id": "", "name": (orig["name"] + " (copy)"),
                                        "status": "pending", "history": [], "last_activity": 0,
                                        "last_result": "", "done": []})
        self._log(copy, "duplicated")
        tasks.append(copy)
        taskstore.save_tasks(tasks)

    def _do_task_status(self, id: str, status: str) -> None:
        if status not in taskstore.STATUSES:
            raise Problem("Unknown status.")
        tasks = taskstore.load_tasks()
        t = self._task_by_id(tasks, id)
        t["status"] = status
        self._log(t, f"marked {status}")
        taskstore.save_tasks(tasks)

    def _do_task_start(self, id: str) -> dict:
        """Pending/ready/paused → running. Re-starting a completed or
        cancelled task clears its per-profile progress."""
        tasks = taskstore.load_tasks()
        t = self._task_by_id(tasks, id)
        taskstore.start(t)
        self._log(t, "started")
        taskstore.save_tasks(tasks)
        return {"ok": True}

    def _do_task_pause(self, id: str) -> dict:
        self._do_task_status(id, "paused")
        return {"ok": True}

    def _do_task_resume(self, id: str) -> dict:
        self._do_task_status(id, "running")
        return {"ok": True}

    def _do_task_assignment(self, id: str, profile_id: str, done: bool) -> dict:
        """Tick/untick one assigned profile (the per-assignment checklist).
        Progress is derived from this list and persists."""
        tasks = taskstore.load_tasks()
        t = self._task_by_id(tasks, id)
        taskstore.set_assignment(t, profile_id, done)
        d, total = taskstore.progress(t)
        self._log(t, f"progress {d}/{total}")
        taskstore.save_tasks(tasks)
        return {"ok": True, "done": d, "total": total}

    def _do_task_delete(self, id: str) -> None:
        tasks = [t for t in taskstore.load_tasks() if t["id"] != id]
        taskstore.save_tasks(tasks)

    def _do_task_check(self, id: str) -> dict:
        """Website availability check: does the task's URL respond? Read-only, no sign-in."""
        tasks = taskstore.load_tasks()
        t = self._task_by_id(tasks, id)
        url = (t.get("url") or "").strip()
        if not url:
            raise Problem("This task has no website to check.")
        if not url.lower().startswith(("http://", "https://")):
            url = "https://" + url
        result = ""
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "Trickster-TaskManager"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                result = f"up ({resp.status})"
        except urllib.error.HTTPError as exc:
            result = f"responded ({exc.code})"
        except Exception as exc:
            result = f"no response ({str(getattr(exc, 'reason', '') or exc) or type(exc).__name__})"
        t["last_result"] = result
        self._log(t, "availability check: " + result)
        taskstore.save_tasks(tasks)
        return {"result": result}

    def _do_task_open(self, id: str) -> str:
        """Manual, confirmed: open the task's assigned profiles at its URL. User-triggered only."""
        tasks = taskstore.load_tasks()
        t = self._task_by_id(tasks, id)
        url = (t.get("url") or "").strip()
        names = self._task_profile_names()
        targets = [pid for pid in t.get("profiles", []) if pid in names]
        if not targets:
            raise Problem("No profiles from this task are on this computer.")
        running = set(self._running())
        opened = 0
        failed = []
        for pid in targets:
            if pid in running:
                continue
            try:
                if url:
                    prof = store.load_profile(pid)
                    before = prof.get("start_url") or ""
                    prof["start_url"] = url
                    store.save_profile(prof)
                    try:
                        self._start(pid)
                    finally:
                        restore = store.load_profile(pid)
                        restore["start_url"] = before
                        store.save_profile(restore)
                else:
                    self._start(pid)
                opened += 1
            except Exception as exc:
                failed.append(f"{names.get(pid, pid)}: {exc}")
            # Stagger launches so each window appears and gets its own numbered
            # taskbar icon before the next opens (simultaneous windows can be
            # mis-labelled, leaving one with the plain Chromium icon).
            if pid != targets[-1]:
                time.sleep(1.2)
        t["status"] = "running" if opened else t["status"]
        self._log(t, f"opened {opened} profile(s)" + (f"; {len(failed)} failed" if failed else ""))
        taskstore.save_tasks(tasks)
        msg = f"Opened {opened} profile(s) at the task's page." if opened else "Nothing opened."
        if failed:
            msg += " Couldn't open: " + "; ".join(failed[:3])
        return msg

    def _do_task_export(self) -> dict:
        return {"json": json.dumps({"tasks": taskstore.load_tasks()}, indent=2)}

    def _do_task_import(self, text: str, replace: bool = False) -> dict:
        try:
            data = json.loads(text)
        except (ValueError, TypeError) as exc:
            raise Problem("That isn't valid JSON: " + str(exc).splitlines()[0])
        incoming = data.get("tasks", data) if isinstance(data, dict) else data
        if not isinstance(incoming, list):
            raise Problem("The file doesn't contain a list of tasks.")
        cleaned = [c for c in (taskstore.validate_task(x) for x in incoming) if c]
        if not cleaned:
            raise Problem("No readable tasks found in that file.")
        for c in cleaned:
            c["profiles"] = self._resolve_task_profiles(c.get("profiles"))
        existing = [] if replace else taskstore.load_tasks()
        existing_ids = {t["id"] for t in existing}
        added = 0
        for c in cleaned:
            if c["id"] in existing_ids:
                c["id"] = "task_" + __import__("uuid").uuid4().hex[:12]
            existing.append(c)
            existing_ids.add(c["id"])
            added += 1
        taskstore.save_tasks(existing)
        return {"added": added}

    # ---- Auto Sign-In (first-party session keeper) ----
    # Keeps you signed in to YOUR OWN sites after one real login. Never logs
    # in to third-party sites (Google/Instagram/etc.); stores no passwords.
    def _do_autosignin_sites(self) -> dict:
        return autosignin.api.sites()

    def _do_autosignin_save_site(self, fields: dict) -> dict:
        return autosignin.api.save_site(fields)

    def _do_autosignin_delete_site(self, site_id: str) -> dict:
        return autosignin.api.delete_site(site_id)

    def _do_autosignin_export(self) -> dict:
        return autosignin.api.export_config()

    def _do_autosignin_import(self, text: str) -> dict:
        return autosignin.api.import_config(text)

    def _do_autosignin_sessions(self, site_id: str | None = None) -> dict:
        return autosignin.api.session_list(site_id)

    def _do_autosignin_renew(self, session_id: str, site_id: str | None = None) -> dict:
        return autosignin.api.renew(session_id, site_id)

    def _do_autosignin_revoke(self, session_id: str, site_id: str | None = None) -> dict:
        return autosignin.api.revoke(session_id, site_id)

    def _do_autosignin_login(self, site_id: str) -> dict:
        return autosignin.api.login(site_id)

    # ---- Managed accounts ----
    def _do_managed(self) -> dict:
        if not self._cloud_on():
            raise Problem("Sign in to your Trickster account (Cloud sync, bottom left) to track managed accounts.")
        return {"accounts": self._cloud.managed_accounts()}

    def _do_managed_add(self, fields: dict) -> dict:
        if not str((fields or {}).get("client") or "").strip():
            raise Problem("Enter the client's name.")
        return self._cloud.add_managed_account(fields or {})

    def _do_managed_update(self, id: str, fields: dict) -> None:
        self._cloud.update_managed_account(id, fields or {})

    def _do_managed_delete(self, id: str) -> None:
        self._cloud.delete_managed_account(id)

    # ---- My Computers ----
    def _do_computers(self) -> dict[str, Any]:
        if not self._cloud_on():
            raise Problem("Sign in to your Trickster account (Cloud sync, bottom left) to see your computers.")
        return {"devices": self._agent.devices(), "activity": self._agent.activity(), "this": self._agent.device_id,
                "name": self._agent.name, "error": self._agent.last_error}

    def _do_computer_send(self, devices: list[str], command: str, profile: str = "") -> dict[str, Any]:
        try:
            return self._agent.send(list(devices or []), command, profile)
        except ValueError as exc:
            raise Problem(str(exc)) from exc

    def _do_computer_rename(self, name: str) -> str:
        try:
            return self._agent.rename(name)
        except ValueError as exc:
            raise Problem(str(exc)) from exc

    def _do_computer_remove(self, device: str) -> None:
        if device == self._agent.device_id:
            raise Problem("That's this computer.")
        self._cloud.remove_device(device)

    # ---- Team ----
    def _do_team(self) -> dict[str, Any]:
        if not self._cloud_on():
            raise Problem("Sign in to your Trickster account (Cloud sync, bottom left) to manage your team.")
        role = self._cloud.my_role()
        return {"role": role, "members": self._cloud.members(),
                "invites": self._cloud.invites() if role in ("owner", "admin") else []}

    def _do_team_invite(self, role: str) -> str:
        return self._cloud.create_invite(role)

    def _do_team_invite_delete(self, id: str) -> None:
        self._cloud.delete_invite(id)

    def _do_team_role(self, user: str, role: str) -> None:
        self._cloud.set_role(user, role)

    def _do_team_remove(self, user: str) -> None:
        self._cloud.remove_member(user)

    def _do_team_join(self, code: str) -> str:
        if not code.strip():
            raise Problem("Type the invite code.")
        return self._cloud.join_team(code)

    def _do_update_check(self) -> dict[str, Any]:
        self._update = available_update()
        return {"build": BUILD_NUMBER, "newest": self._update["build"] if self._update else BUILD_NUMBER}

    def _do_update_install(self) -> str:
        if not self._update:
            raise Problem("Check for updates first.")
        path = download(self._update)
        try:
            open_installer(path)
        except OSError as exc:
            raise Problem(f"The installer didn't start ({exc}). You can open it yourself: {path}") from exc
        if self._platform == "windows":   # it can't replace Trickster while it is running
            threading.Timer(1.0, self._do_quit).start()
            return "Trickster is closing so the installer can finish."
        return "Quit Trickster, then drag the new version into Applications."

    def _do_quit(self) -> None:
        self._leaving = True
        self._agent.stop()
        self._fleet_controller.stop(wait=True)
        stop_scheduler()
        guard.close_all()
        if self._window is not None:
            self._window.destroy()

    def _closing(self) -> bool:
        """Profiles can't stay open without the filter watcher, so ask before closing them too."""
        if self._leaving or not guard.open_count():
            self._leaving = True
            return True
        self._say(str(guard.open_count()), "confirm_close")
        return False


def page() -> str:
    """The whole screen as one page. Given to the window directly, so no local web server is needed (it never answered on some Macs)."""
    html = (WEB / "index.html").read_text(encoding="utf-8")
    for tag, kind, name in (('<link rel="stylesheet" href="style.css">', "style", "style.css"), ('<script src="app.js"></script>', "script", "app.js")):
        if html.count(tag) != 1:
            raise RuntimeError(f"The screen is missing {name}")
        html = html.replace(tag, f"<{kind}>\n" + (WEB / name).read_text(encoding="utf-8") + f"\n</{kind}>")
    return html


def _taskbar_icon(window: Any) -> None:
    """Windows: without its own name and icon, the taskbar can keep showing the picture it remembers from an older version."""
    try:
        from System import Action
        from System.Drawing import Icon
        form = window.native
        here = Path(__file__).resolve()
        icon = Icon(str(next(p for p in (here.with_name("app.ico"), here.parents[1] / "app.ico") if p.is_file())))
        form.Invoke(Action(lambda: setattr(form, "Icon", icon)))
        window.icon_set = True
    except Exception as exc:   # only cosmetic
        print(f"Couldn't set the taskbar icon: {exc}", file=sys.stderr)


def _smoke(api: Api, window: Any, result: Path) -> None:
    """Used by the build: proves that the packaged app really shows its screen, then closes it."""
    end, text = time.time() + 75, ""
    while time.time() < end:
        time.sleep(1)
        if {"boot", "state", "pulse"} <= api._used:
            # The native webview can deadlock if evaluate_js is called from this
            # watchdog thread on some Windows runners. API activity proves the
            # packaged screen loaded and is talking to its Python backend.
            text = "Profile List | API boot/state/pulse connected"
            break
    if platform.system() == "Windows" and not getattr(window, "icon_set", False):
        text = "no taskbar icon"
    # The packaged app must contain what opens proxy-with-login profiles: Selenium's
    # Firefox driver (loaded lazily, so packaging can miss it) and the bundled geckodriver.
    try:
        import importlib
        importlib.import_module("selenium.webdriver.firefox.webdriver")
        from .launcher import _geckodriver
        if not _geckodriver().path or "geckodriver" not in str(_geckodriver().path):
            text = "no bundled geckodriver"
    except Exception as exc:
        text = f"proxy launcher missing: {exc}"
    result.write_text(("ok " + text) if "Profile List" in text else f"failed: {sorted(api._used)} {text}", encoding="utf-8")
    api._do_quit()


def main() -> None:
    import webview
    store.cleanup_temporary_profiles()
    if platform.system() == "Windows":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Trickster.Trickster3")   # the same name as in the installer
    api = Api()
    look = appearance.THEMES[appearance.load()[0]]
    window = webview.create_window("Trickster 3", html=page(), js_api=api, width=1280, height=820, min_size=(940, 600),
                                   background_color=look["bg"], text_select=True)
    api._window = window
    window.events.closing += api._closing
    if platform.system() == "Windows":
        window.events.shown += lambda: _taskbar_icon(window)
    smoke = os.environ.get("TRICKSTER_SMOKE_FILE")
    if smoke:
        threading.Thread(target=_smoke, args=(api, window, Path(smoke)), daemon=True).start()
    webview.start(gui="edgechromium" if platform.system() == "Windows" else None)
    api._fleet_controller.stop(wait=True)
    stop_scheduler()
    guard.close_all()


class _Host:
    """What My Computers needs from the app, so commands from another computer or the phone
    use the same code as the buttons here."""

    def __init__(self, app: "Api") -> None:
        self.app = app

    def opened(self) -> list[str]:
        return self.app._running()

    def label(self, id: str) -> str:
        try:
            p = store.load_profile(id)
        except Exception:
            return id
        return str(p.get("cloud_id") or p.get("name") or id)

    def find(self, ref: Any) -> str | None:
        ref = str(ref or "").strip()
        if not ref:
            return None
        ordered = numbered(store.list_profiles())
        for key in ("id", "cloud_id"):
            for _n, p in ordered:
                if str(p.get(key) or "") == ref:
                    return p["id"]
        if ref.isdigit():
            for n, p in ordered:
                if n == int(ref):
                    return p["id"]
        exact = [p["id"] for _n, p in ordered if str(p.get("name") or "").lower() == ref.lower()]
        return exact[0] if len(exact) == 1 else None

    def open(self, id: str) -> None:
        if id not in self.app._running():
            self.app._start(id)

    def close(self, id: str) -> None:
        self.app._do_close([id])

    def close_all(self) -> int:
        return self.app._do_close()

    def manage(self, args: dict[str, Any]) -> tuple[bool, str]:
        action = args.get("action")
        if action == "open_many":
            ids = self.app._chosen(None, str(args.get("numbers") or ""))
            return True, str(self.app._do_open(ids) or f"opening {len(ids)} profile(s)")
        if action in ("rename", "group"):
            id = self.find(args.get("profile_id"))
            if id is None:
                return False, "that profile isn't on this computer"
            if action == "rename":
                self.app._do_rename(id, str(args.get("new_name") or ""))
                return True, "renamed"
            self.app._do_group([id], str(args.get("group") or ""))
            return True, "group changed"
        if action == "generate":
            made = self.app._do_create_many("Profile", int(args.get("count") or 1))
            return True, f"made {made} profile(s)"
        return False, f"Trickster 3 can't do '{action}' from another device yet"
