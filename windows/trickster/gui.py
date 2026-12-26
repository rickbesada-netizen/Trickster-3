from __future__ import annotations

import getpass
import platform
import shutil
import threading
import urllib.parse
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import appearance, guard, trickline_ui
from .trickline_link import pretty_number
from .backups import create_backup, restore_backup
from .api_server import start_api_server
from .cloud_sync import CloudSync
from .security import has_app_pin, remove_app_pin, set_app_pin, verify_app_pin
from .credentials import delete_proxy_password, get_proxy_password, set_proxy_password
from .fingerprints import apply_device_preset, apply_random_device_preset, available_locales, available_presets
from .fleet import create_emulator, delete_emulator, discover_emulators, list_devices, remove_device, save_device, start_emulator, stop_emulator
from . import scraper_scheduler
from .fleet_scheduler import FleetController
from .scraper_scheduler import add_job, delete_job as delete_scrape_job, latest_result, list_jobs, run_job, start_scheduler, stop_scheduler, update_job
from .diagnostics import collect_diagnostics
from .launcher import launch_firefox, open_firefox
from .updater import UpdateError, available_update, download as download_update, open_installer
from .version import BUILD_NUMBER, VERSION
from .profiles import (
    PROFILE_ROOT, create_profile, delete_profile, duplicate_profile, export_profile,
    import_profile, list_profiles, load_profile, save_profile, cleanup_temporary_profiles, profile_path,
)
from .session_migration import migrate_chromium_cookies


class TricksterWindow:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        if has_app_pin() and not self._unlock_prompt():
            raise SystemExit("App lock cancelled.")
        cleanup_temporary_profiles()
        self.root.title("Trickster 3 — Gecko Profile Manager")
        self.root.geometry("1120x700")
        self.root.minsize(960, 620)
        self.selected_id: str | None = None
        self.platform = "windows" if platform.system() == "Windows" else "macos"
        self.cloud = CloudSync()
        self.api_server = None
        self.api_token = ""
        self._fleet_controller = FleetController(PROFILE_ROOT.parent / "fleet-config.json")
        self.drivers = []

        self.theme, self.layout = appearance.load()
        self.group_filter: str | None = None
        self.profiles: list[dict] = []
        self.status = tk.StringVar(value="Ready · profile data is stored locally.")
        self.query = tk.StringVar()
        self.query.trace_add("write", lambda *_: self._draw())
        self._build()
        start_scheduler()
        guard.on_closed = lambda name, reason: self.root.after(0, lambda: self._filter_closed(name, reason))
        self.root.after(800, self._api_autostart)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        threading.Thread(target=self._check_updates_quietly, daemon=True).start()

    # ---- screen ----
    def _build(self) -> None:
        for child in self.root.winfo_children():
            child.destroy()
        c = self.colours = appearance.apply(self.root, self.theme, self.layout)
        self.root.columnconfigure(2, weight=1); self.root.rowconfigure(0, weight=1)
        self.side = ttk.Frame(self.root, style="Side.TFrame", padding=(10, 14), width=214)
        self.side.grid(row=0, column=0, sticky="ns"); self.side.pack_propagate(False)
        ttk.Frame(self.root, style="Line.TFrame", width=1).grid(row=0, column=1, sticky="ns")
        main = ttk.Frame(self.root, padding=(18, 14, 18, 10)); main.grid(row=0, column=2, sticky="nsew")
        main.columnconfigure(0, weight=1); main.rowconfigure(2, weight=1)

        top = ttk.Frame(main); top.grid(row=0, column=0, sticky="ew")
        self.heading = ttk.Label(top, style="Title.TLabel"); self.heading.pack(side="left")
        ttk.Button(top, text="+ New profile", style="Primary.TButton", command=self.create).pack(side="right")
        ttk.Button(top, text="Temporary private", command=self.create_temporary).pack(side="right", padx=8)
        find = ttk.Frame(main); find.grid(row=1, column=0, sticky="ew", pady=(12, 12)); find.columnconfigure(1, weight=1)
        ttk.Label(find, text="Search", style="Muted.TLabel").grid(row=0, column=0, padx=(0, 8))
        ttk.Entry(find, textvariable=self.query).grid(row=0, column=1, sticky="ew")

        self.body = ttk.Frame(main); self.body.grid(row=2, column=0, sticky="nsew")
        self.body.columnconfigure(0, weight=1); self.body.rowconfigure(0, weight=1)
        self.tree = self.canvas = None
        if self.layout == "cards":
            self.canvas = tk.Canvas(self.body, bg=c["bg"], highlightthickness=0)
            self.inner = ttk.Frame(self.canvas)
            self._inner_id = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
            self.inner.bind("<Configure>", lambda _e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
            self.canvas.bind("<Configure>", self._resized)
            self._columns = 0
            view = self.canvas
        else:
            columns = ("group", "phone") if self.layout == "compact" else ("group", "phone", "proxy", "fingerprint", "updated")
            self.tree = ttk.Treeview(self.body, columns=columns, show="tree headings", selectmode="browse")
            for key, title, width in (("#0", "Profile", 190), ("group", "Group", 90), ("phone", "Phone", 120), ("proxy", "Proxy", 200), ("fingerprint", "Device", 170), ("updated", "Last updated", 140)):
                if key == "#0" or key in columns:
                    self.tree.heading(key, text=title, anchor="w"); self.tree.column(key, width=width, minwidth=80, anchor="w")
            self.tree.tag_configure("odd", background=c["panel"])
            self.tree.bind("<<TreeviewSelect>>", self._select)
            self.tree.bind("<Double-1>", lambda e: self.launch() if self.tree.identify_row(e.y) else None)
            self.tree.bind("<Return>", lambda _e: self.launch())
            view = self.tree
        view.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(self.body, orient="vertical", command=view.yview); scroll.grid(row=0, column=1, sticky="ns")
        view.configure(yscrollcommand=scroll.set)

        actions = ttk.Frame(main); actions.grid(row=3, column=0, sticky="ew", pady=(12, 6))
        ttk.Button(actions, text="Open in Firefox", style="Primary.TButton", command=self.launch).pack(side="left")
        for label, command in (("Proxy", self.proxy), ("Phone", self.phone), ("Fingerprint", self.fingerprint), ("Rename", self.rename), ("Group", self.group), ("Duplicate", self.duplicate)):
            ttk.Button(actions, text=label, command=command).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Randomise all profiles", command=self.randomise_all_fingerprints).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="More", command=self._more).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Delete", style="Danger.TButton", command=self.delete).pack(side="right")
        ttk.Label(main, textvariable=self.status, style="Muted.TLabel").grid(row=4, column=0, sticky="w")

    def _filter_closed(self, name: str, reason: str) -> None:
        text = f"{name} was closed because {reason}."
        self.status.set(text)
        messagebox.showwarning("StrictBlocker", text + " Open it again to carry on. The filter will be back on.", parent=self.root)

    def close(self) -> None:
        count = guard.open_count()
        if count and not messagebox.askokcancel("Close Trickster",
            f"{count} open profile(s) will close too, because StrictBlocker only protects them while Trickster is running.", parent=self.root):
            return
        self._leave()

    def _leave(self) -> None:
        self.root.withdraw(); self.root.update_idletasks()
        self._fleet_controller.stop(wait=True)
        stop_scheduler()
        guard.close_all()
        self.root.destroy()

    def _more(self) -> None:
        menu = tk.Menu(self.root, tearoff=False)
        for label, command in (("Private mode on/off", self.private_mode), ("Diagnostics", self.diagnostics), ("Export config", self.export), ("Encrypted backup", self.backup)):
            menu.add_command(label=label, command=command)
        menu.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())

    def _draw_side(self) -> None:
        for child in self.side.winfo_children():
            child.destroy()
        def section(text): ttk.Label(self.side, text=text.upper(), style="Section.TLabel").pack(anchor="w", padx=10, pady=(14, 3))
        def item(text, command, on=False): ttk.Button(self.side, text=text, style="SideOn.TButton" if on else "Side.TButton", command=command).pack(fill="x")
        ttk.Label(self.side, text="Trickster 3", style="Brand.TLabel").pack(anchor="w", padx=10)
        section("Groups")
        item(f"All profiles  {len(self.profiles)}", lambda: self._choose(None), self.group_filter is None)
        counts: dict[str, int] = {}
        for profile in self.profiles:
            name = profile.get("group") or "General"; counts[name] = counts.get(name, 0) + 1
        names = sorted(counts, key=str.casefold)
        short = names if len(names) <= 6 else names[:5]
        if self.group_filter and self.group_filter not in short: short = short[:4] + [self.group_filter]
        for name in short:
            item(f"{name[:20]}  {counts.get(name, 0)}", lambda n=name: self._choose(n), self.group_filter == name)
        if len(names) > 6:
            def pick():
                menu = tk.Menu(self.root, tearoff=False)
                for name in names: menu.add_command(label=f"{name}  ({counts[name]})", command=lambda n=name: self._choose(n))
                menu.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())
            item(f"All {len(names)} groups…", pick)
        section("Cloud sync")
        item("Sync profiles", self.cloud_sync); item("Sign in", self.cloud_sign_in); item("Sign out", self.cloud_sign_out)
        section("TrickLine")
        item("Texts and codes", lambda: trickline_ui.open_inbox(self)); item("Connect TrickLine", lambda: trickline_ui.open_settings(self))
        section("Fleet")
        item("Device inventory", self.fleet_manager)
        item("Fleet Schedule", self.fleet_schedule)
        item("Website Scheduler", self.scraper_scheduler)
        item("Android Emulator", self.android_emulator_manager)
        section("System")
        item("Appearance", self.choose_appearance)
        def tools():
            menu = tk.Menu(self.root, tearoff=False)
            for label, command in (("Import config", self.import_config), ("Restore backup", self.restore), ("App PIN", self.app_pin), ("Lock now", self.lock_now), ("Automation API", self.automation_api)):
                menu.add_command(label=label, command=command)
            menu.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())
        ttk.Label(self.side, text="StrictBlocker filter: always on", style="SideNote.TLabel").pack(side="bottom", anchor="w", padx=10)
        item("Tools…", tools); item("Check for updates", self.check_updates)

    def _choose(self, group: str | None) -> None:
        self.group_filter = group; self._draw_side(); self._draw()

    def choose_appearance(self) -> None:
        dialog = tk.Toplevel(self.root); dialog.title("Appearance"); dialog.transient(self.root); dialog.resizable(False, False)
        frame = ttk.Frame(dialog, padding=20); frame.pack()
        ttk.Label(frame, text="Colours", style="Title.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
        theme, layout = tk.StringVar(value=self.theme), tk.StringVar(value=self.layout)
        def change():
            self.theme, self.layout = theme.get(), layout.get()
            try: appearance.save(self.theme, self.layout)
            except OSError as exc: messagebox.showerror("Appearance", f"Couldn't save your choice: {exc}", parent=dialog)
            dialog.destroy(); self._build(); self.refresh()
        for i, (key, t) in enumerate(appearance.THEMES.items()):
            cell = ttk.Frame(frame); cell.grid(row=1 + i // 3, column=i % 3, sticky="w", padx=(0, 18), pady=6)
            swatch = tk.Frame(cell, bg=t["border"], padx=1, pady=1); swatch.pack(anchor="w")
            for tone in ("bg", "raised", "accent", "text"): tk.Frame(swatch, bg=t[tone], width=32, height=26).pack(side="left")
            ttk.Radiobutton(cell, text=t["name"], value=key, variable=theme, command=change).pack(anchor="w")
        ttk.Label(frame, text="Layout", style="Title.TLabel").grid(row=4, column=0, columnspan=3, sticky="w", pady=(16, 8))
        for i, (key, name) in enumerate(appearance.LAYOUTS.items()):
            ttk.Radiobutton(frame, text=name, value=key, variable=layout, command=change).grid(row=5, column=i, sticky="w")

    def _select(self, _event=None) -> None:
        selected = self.tree.selection()
        self.selected_id = selected[0] if selected else None

    @staticmethod
    def _proxy_text(profile: dict) -> str:
        proxy = profile.get("settings", {}).get("proxy") or {}
        text = f"{proxy.get('type', 'proxy')}://{proxy.get('host', '')}:{proxy.get('port', '')}" if proxy else "No proxy"
        return text + (" · authentication unavailable" if profile.get("proxy_auth_status") else "")

    def _draw(self) -> None:
        words = self.query.get().strip().casefold()
        shown = [p for p in self.profiles if (self.group_filter is None or (p.get("group") or "General") == self.group_filter)
                 and (not words or words in f"{p['name']} {p.get('group', '')} {p.get('client', '')} {p.get('phone_number', '')} {pretty_number(p.get('phone_number', '')).replace(' ', '')}".casefold())]
        self.heading.configure(text=self.group_filter or "All profiles")
        # A profile you can't see must never be the one a button acts on.
        if self.selected_id not in {p["id"] for p in shown}: self.selected_id = None
        if self.canvas is not None:
            self._draw_cards(shown); return
        self.tree.delete(*self.tree.get_children())
        for i, profile in enumerate(shown):
            fp = profile.get("platform_fingerprints", {}).get(self.platform, {}).get("fingerprint") or profile.get("fingerprint", {})
            phone = pretty_number(profile["phone_number"]) if profile.get("phone_number") else "—"
            values = (profile.get("group", "General"), phone) if self.layout == "compact" else (profile.get("group", "General"), phone, self._proxy_text(profile),
                fp.get("device_model") or "Native Firefox identity", str(profile.get("updated_at", "")).replace("T", " ")[:16])
            self.tree.insert("", "end", iid=profile["id"], text="  " + profile["name"], values=values, tags=("odd",) if i % 2 else ())
        if self.selected_id: self.tree.selection_set(self.selected_id); self.tree.see(self.selected_id)

    def _resized(self, event) -> None:
        self.canvas.itemconfigure(self._inner_id, width=event.width)
        if max(1, event.width // 250) != self._columns: self._draw()

    def _draw_cards(self, shown: list[dict]) -> None:
        c = self.colours
        for child in self.inner.winfo_children(): child.destroy()
        for old in range(12): self.inner.columnconfigure(old, weight=0, uniform="")
        self._columns = max(1, self.canvas.winfo_width() // 250)
        for i in range(self._columns): self.inner.columnconfigure(i, weight=1, uniform="card")
        self.cards: dict[str, tk.Frame] = {}
        for i, profile in enumerate(shown[:300]):
            pid = profile["id"]
            card = tk.Frame(self.inner, bg=c["panel"], highlightthickness=2, highlightbackground=c["border"], highlightcolor=c["accent"], padx=14, pady=12, takefocus=True)
            card.grid(row=i // self._columns, column=i % self._columns, sticky="nsew", padx=(0, 12), pady=(0, 12)); self.cards[pid] = card
            def label(text, colour, font): return tk.Label(card, text=text, bg=c["panel"], fg=colour, font=font, anchor="w", justify="left", wraplength=200)
            label(profile["name"], c["text"], (appearance.FONT, 11, "bold")).pack(fill="x")
            label(profile.get("group") or "General", c["accent"], (appearance.FONT, 9)).pack(fill="x", pady=(2, 8))
            label(self._proxy_text(profile), c["muted"], (appearance.FONT, 9)).pack(fill="x")
            if profile.get("phone_number"):
                label("📱 " + pretty_number(profile["phone_number"]), c["text"], (appearance.FONT, 9)).pack(fill="x")
            label("Updated " + str(profile.get("updated_at", ""))[:10], c["muted"], (appearance.FONT, 9)).pack(fill="x")
            for widget in (card, *card.winfo_children()):
                widget.bind("<Button-1>", lambda _e, x=pid: self._pick_card(x)); widget.bind("<Double-1>", lambda _e, x=pid: (self._pick_card(x), self.launch()))
            card.bind("<FocusIn>", lambda _e, x=pid: self._pick_card(x)); card.bind("<Return>", lambda _e: self.launch())
        if len(shown) > 300:
            ttk.Label(self.inner, text=f"Showing 300 of {len(shown)}. Search or choose a group to narrow it down.", style="Muted.TLabel").grid(row=1000, column=0, columnspan=self._columns, sticky="w")
        if self.selected_id in self.cards: self._pick_card(self.selected_id)
        for widget in (self.canvas, self.inner, *(w for card in self.cards.values() for w in (card, *card.winfo_children()))):
            widget.bind("<MouseWheel>", self._wheel); widget.bind("<Button-4>", self._wheel); widget.bind("<Button-5>", self._wheel)

    def _wheel(self, event) -> None:
        if self.inner.winfo_height() <= self.canvas.winfo_height(): return
        up = event.num == 4 or event.delta > 0
        self.canvas.yview_scroll(-2 if up else 2, "units")

    def _pick_card(self, profile_id: str) -> None:
        for pid, card in self.cards.items():
            card.configure(highlightbackground=self.colours["accent" if pid == profile_id else "border"])
        self.selected_id = profile_id

    def _profile(self):
        if not self.selected_id:
            messagebox.showinfo("Select a profile", "Choose a profile first.", parent=self.root)
            return None
        try:
            return load_profile(self.selected_id)
        except Exception as exc:
            messagebox.showerror("Trickster 3", str(exc), parent=self.root)
            return None

    def refresh(self) -> None:
        self.profiles = list_profiles()
        if self.group_filter and all((p.get("group") or "General") != self.group_filter for p in self.profiles): self.group_filter = None
        self._draw_side(); self._draw()
        self.status.set(f"Trickster {VERSION} · build {BUILD_NUMBER} · {len(self.profiles)} profile(s) · {self.platform.title()}")

    def create(self) -> None:
        name = simpledialog.askstring("New profile", "Profile name:", parent=self.root)
        if name is None:
            return
        try:
            profile = create_profile(name)
            self.selected_id = profile["id"]
            self.refresh()
            # Do not leave a newly-created profile with an unconfigured identity:
            # immediately open the same editor used by the Fingerprint action.
            self.fingerprint()
        except Exception as exc:
            messagebox.showerror("Create profile", str(exc), parent=self.root)

    def create_temporary(self) -> None:
        try:
            profile = create_profile("Temporary private profile")
            profile.setdefault("settings", {})["temporary"] = True
            profile["settings"]["private_browsing"] = True
            save_profile(profile)
            self.refresh()
            self.selected_id = profile["id"]
            self.launch()
        except Exception as exc:
            messagebox.showerror("Temporary profile", str(exc), parent=self.root)

    def rename(self) -> None:
        profile = self._profile()
        if not profile: return
        name = simpledialog.askstring("Rename profile", "Profile name:", initialvalue=profile["name"], parent=self.root)
        if name is None: return
        profile["name"] = name.strip()
        try: save_profile(profile); self.refresh()
        except Exception as exc: messagebox.showerror("Rename profile", str(exc), parent=self.root)

    def group(self) -> None:
        profile = self._profile()
        if not profile: return
        group = simpledialog.askstring("Profile group", "Group name:", initialvalue=profile.get("group", "General"), parent=self.root)
        if group is None: return
        profile["group"] = group.strip() or "General"
        try: save_profile(profile); self.refresh()
        except Exception as exc: messagebox.showerror("Profile group", str(exc), parent=self.root)

    def duplicate(self) -> None:
        profile = self._profile()
        if not profile: return
        try:
            duplicate = duplicate_profile(profile["id"])
            self.selected_id = duplicate["id"]
            self.refresh()
        except Exception as exc: messagebox.showerror("Duplicate profile", str(exc), parent=self.root)

    def delete(self) -> None:
        profile = self._profile()
        if not profile: return
        if not messagebox.askyesno("Delete profile", f"Delete {profile['name']} and its Firefox data?", parent=self.root): return
        try:
            if profile.get("cloud_id"):
                self.cloud.forget(profile["id"])
            delete_profile(profile["id"])
            self.selected_id = None
            self.refresh()
        except Exception as exc: messagebox.showerror("Delete profile", str(exc), parent=self.root)

    def private_mode(self) -> None:
        profile = self._profile()
        if not profile: return
        settings = profile.setdefault("settings", {})
        enabled = not bool(settings.get("private_browsing", False))
        settings["private_browsing"] = enabled
        try:
            save_profile(profile)
            self.refresh()
            self.status.set("Private browsing enabled for this profile. Reopen Firefox to apply it." if enabled else "Private browsing disabled for this profile. Reopen Firefox to apply it.")
        except Exception as exc:
            messagebox.showerror("Private browsing", str(exc), parent=self.root)

    def randomise_all_fingerprints(self) -> None:
        target = simpledialog.askstring(
            "Randomise all profiles",
            "Enter target platform: android or " + self.platform + ". Each profile gets an independent random device and locale.",
            initialvalue="android",
            parent=self.root,
        )
        if target is None:
            return
        target = target.strip().lower()
        if target not in (self.platform, "android"):
            messagebox.showerror("Randomise all profiles", "Choose the native desktop platform or Android.", parent=self.root)
            return
        profiles = list_profiles()
        if not profiles:
            messagebox.showinfo("Randomise all profiles", "There are no profiles to update.", parent=self.root)
            return
        if not messagebox.askyesno("Confirm", "Randomise " + str(len(profiles)) + " profiles independently for " + target.title() + "? Other platform fingerprints will be preserved.", parent=self.root):
            return
        succeeded = 0
        failures = []
        for item in profiles:
            try:
                profile = load_profile(item["id"])
                apply_random_device_preset(profile, target)
                save_profile(profile)
                succeeded += 1
            except Exception as exc:
                failures.append(str(item.get("name", item["id"])) + ": " + str(exc))
        self.refresh()
        summary = "Randomised " + str(succeeded) + " of " + str(len(profiles)) + " profiles for " + target.title() + "."
        self.status.set(summary)
        if failures:
            messagebox.showwarning("Randomise all profiles", summary + "\n\n" + "\n".join(failures[:8]), parent=self.root)
        else:
            messagebox.showinfo("Randomise all profiles", summary, parent=self.root)

    def fingerprint(self) -> None:
        profile = self._profile()
        if not profile: return
        target_platform = tk.StringVar(value=self.platform)
        device_class = tk.StringVar(value="desktop")
        preset = tk.StringVar()
        locale = tk.StringVar(value="Melbourne, AU")
        current_fp = profile.get("platform_fingerprints", {}).get(self.platform, {}).get("fingerprint") or profile.get("fingerprint", {})
        webrtc = tk.StringVar(value=current_fp.get("webrtc_policy", "default"))
        resist = tk.BooleanVar(value=bool(current_fp.get("resist_fingerprinting", False)))
        dialog = tk.Toplevel(self.root)
        dialog.title("Fingerprint · " + profile["name"])
        dialog.transient(self.root); dialog.grab_set()
        frame = ttk.Frame(dialog, padding=18); frame.pack(fill="both", expand=True)

        ttk.Label(frame, text="Target platform").grid(row=0, column=0, sticky="w", pady=5)
        platform_box = ttk.Combobox(frame, textvariable=target_platform, values=(self.platform, "android", "ios"), state="readonly", width=28)
        platform_box.grid(row=0, column=1, sticky="ew", pady=5)
        ttk.Label(frame, text="Device category").grid(row=1, column=0, sticky="w", pady=5)
        classes = ttk.Combobox(frame, textvariable=device_class, state="readonly", width=28)
        classes.grid(row=1, column=1, sticky="ew", pady=5)
        ttk.Label(frame, text="GPU / device preset").grid(row=2, column=0, sticky="w", pady=5)
        presets = ttk.Combobox(frame, textvariable=preset, state="readonly", width=48)
        presets.grid(row=2, column=1, sticky="ew", pady=5)
        ttk.Label(frame, text="Locale / timezone / location").grid(row=3, column=0, sticky="w", pady=5)
        locales = [x["label"] for x in available_locales()]
        locale_box = ttk.Combobox(frame, textvariable=locale, values=locales, state="readonly", width=48)
        locale_box.grid(row=3, column=1, sticky="ew", pady=5)
        note = tk.StringVar()
        ttk.Label(frame, textvariable=note, style="Muted.TLabel", wraplength=500).grid(row=4, column=0, columnspan=2, sticky="w", pady=8)

        def load_presets(*_):
            target = target_platform.get()
            if target == "ios":
                classes.configure(values=("phone", "tablet"))
                device_class.set("phone")
                presets.configure(values=())
                preset.set("")
                note.set("iPhone/iPad entries are reference-only. Genuine iOS fingerprints require Apple's WebKit engine; this Gecko build cannot apply them.")
                return
            choices = ("phone", "tablet") if target == "android" else ("desktop", "laptop")
            classes.configure(values=choices)
            if device_class.get() not in choices:
                device_class.set(choices[0])
            options = available_presets(target, device_class.get())
            labels = [x["label"] for x in options]
            presets.configure(values=labels)
            if preset.get() not in labels:
                preset.set(labels[0] if labels else "")
            note.set("Android model, viewport, touch and hardware metadata are saved as an Android profile. The desktop Firefox runtime is not a native Android browser." if target == "android" else "Desktop presets are limited to the native platform running this Gecko build.")

        def randomise():
            target = target_platform.get()
            if target == "ios":
                messagebox.showinfo("iOS reference catalogue", "iOS presets are reference-only in this Gecko build.", parent=dialog)
                return
            try:
                choice = apply_random_device_preset(profile, target)
                device_class.set(choice["device_class"])
                load_presets()
                preset.set(choice["preset_label"])
                locale.set(choice["locale_label"])
                save_profile(profile)
                self.refresh()
                self.status.set("Randomised " + target.title() + " fingerprint saved for " + profile["name"] + ".")
            except Exception as exc:
                messagebox.showerror("Randomise fingerprint", str(exc), parent=dialog)

        platform_box.bind("<<ComboboxSelected>>", load_presets)
        classes.bind("<<ComboboxSelected>>", load_presets)
        load_presets()
        ttk.Label(frame, text="WebRTC privacy policy").grid(row=5, column=0, sticky="w", pady=5)
        ttk.Combobox(frame, textvariable=webrtc, values=("default", "disable_non_proxied_udp", "disable"), state="readonly", width=48).grid(row=5, column=1, sticky="ew", pady=5)
        ttk.Checkbutton(frame, text="Enable Gecko built-in fingerprint resistance (standardizes some values)", variable=resist).grid(row=6, column=0, columnspan=2, sticky="w", pady=6)
        ttk.Label(frame, text="Canvas/audio seeds and fonts remain native unless the capability report confirms an engine-level override.", wraplength=500).grid(row=7, column=0, columnspan=2, sticky="w", pady=8)

        def apply():
            try:
                target = target_platform.get()
                if target == "ios":
                    raise ValueError("iOS is reference-only. A genuine iPhone/iPad fingerprint requires an iOS/WebKit build.")
                apply_device_preset(profile, target, device_class.get(), preset.get(), locale.get())
                platform_fp = profile.setdefault("platform_fingerprints", {}).setdefault(target, {}).setdefault("fingerprint", {})
                platform_fp["webrtc_policy"] = webrtc.get()
                platform_fp["resist_fingerprinting"] = bool(resist.get())
                save_profile(profile)
                dialog.destroy(); self.refresh()
                self.status.set(target.title() + " fingerprint saved. Check the capability report for unsupported overrides.")
            except Exception as exc:
                messagebox.showerror("Fingerprint", str(exc), parent=dialog)

        buttons = ttk.Frame(frame)
        buttons.grid(row=8, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Button(buttons, text="Randomise this profile", command=randomise).pack(side="left")
        ttk.Button(buttons, text="Apply to this profile", style="Primary.TButton", command=apply).pack(side="right")
        frame.columnconfigure(1, weight=1)

    def proxy(self) -> None:
        profile = self._profile()
        if not profile: return
        current = profile.get("settings", {}).get("proxy") or {}
        dialog = tk.Toplevel(self.root); dialog.title(f"Proxy · {profile['name']}"); dialog.transient(self.root); dialog.grab_set()
        frame = ttk.Frame(dialog, padding=18); frame.pack(fill="both", expand=True)
        fields = {}
        current_password = get_proxy_password(profile["id"]) or ""
        for row, (key, label) in enumerate((("type", "Type (http / socks4 / socks5)"), ("host", "Host"), ("port", "Port"), ("username", "Username"), ("password", "Password (stored in OS credential vault)"))):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=4)
            entry = ttk.Entry(frame, width=42, show="*" if key == "password" else "")
            entry.insert(0, current_password if key == "password" else str(current.get(key, "")))
            entry.grid(row=row, column=1, sticky="ew", pady=4); fields[key] = entry
        ttk.Label(frame, text="Proxy passwords are stored in Windows Credential Manager or macOS Keychain. Authenticated HTTP proxies are supported; SOCKS5 credentials are not.", wraplength=430).grid(row=6, column=0, columnspan=2, sticky="w", pady=8)
        def apply():
            try:
                kind = fields["type"].get().strip().lower()
                host = fields["host"].get().strip()
                port = int(fields["port"].get())
                if kind not in ("http", "socks4", "socks5") or not host or not 1 <= port <= 65535: raise ValueError("Enter a valid HTTP/SOCKS5 proxy host and port.")
                username = fields["username"].get().strip()
                password = fields["password"].get()
                if kind in ("socks4", "socks5") and password:
                    raise ValueError("Authenticated SOCKS proxies are not supported by the desktop Firefox adapter. Use HTTP authentication.")
                if password:
                    if not username: raise ValueError("Enter the proxy username as well as its password.")
                    set_proxy_password(profile["id"], password)
                else:
                    delete_proxy_password(profile["id"])
                password_ref = profile["id"] if password else None
                settings = profile.setdefault("settings", {})
                settings["proxy"] = {"type": kind, "host": host, "port": port, "username": username or None, "password_ref": password_ref}
                save_profile(profile); dialog.destroy(); self.refresh()
            except Exception as exc: messagebox.showerror("Proxy", str(exc), parent=dialog)
        ttk.Button(frame, text="Save proxy", command=apply).grid(row=7, column=1, sticky="e")
        def remove_proxy():
            delete_proxy_password(profile["id"])
            profile.setdefault("settings", {})["proxy"] = None
            save_profile(profile)
            dialog.destroy(); self.refresh()
        ttk.Button(frame, text="Remove proxy", command=remove_proxy).grid(row=7, column=0, sticky="w")
        frame.columnconfigure(1, weight=1)

    def phone(self) -> None:
        profile = self._profile()
        if profile: trickline_ui.open_phone(self, profile)

    def export(self) -> None:
        profile = self._profile()
        if not profile: return
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".json", filetypes=[("Trickster profile", "*.json")])
        if path:
            try: export_profile(profile["id"], path); self.status.set(f"Exported configuration to {path} (browser data excluded).")
            except Exception as exc: messagebox.showerror("Export", str(exc), parent=self.root)

    def import_config(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("Trickster profile", "*.json")])
        if path:
            preserve = messagebox.askyesno(
                "Preserve profile identity?",
                "Keep the exported profile ID if it is not already used on this device? This lets the same profile configuration be recognised across platforms.",
                parent=self.root,
            )
            try:
                profile = import_profile(path, preserve_id=preserve)
                self.selected_id = profile["id"]; self.refresh()
                # T2's browser data is separate from its JSON profile. Import it
                # immediately when the user selects the old user-data directory.
                if messagebox.askyesno(
                    "Import Trickster 2 browser sessions?",
                    "Do you also want to migrate cookies and existing website logins from the matching Trickster 2 browser-data folder?\n\n"
                    "Close Trickster 2 first. The migration runs locally on this computer; cookies are not uploaded.",
                    parent=self.root,
                ):
                    source = filedialog.askdirectory(
                        parent=self.root,
                        title="Select Trickster 2 profiles/user_data/<profile_id> folder",
                    )
                    if source:
                        source_path = __import__("pathlib").Path(source)
                        candidates = list(source_path.rglob("chrome.exe")) + list(source_path.rglob("chromium.exe"))
                        executable = str(candidates[0]) if candidates else filedialog.askopenfilename(
                            parent=self.root, title="Select the Trickster 2 Chromium executable",
                            filetypes=[("Chromium executable", "chrome.exe"), ("Executable", "*.exe"), ("All files", "*.*")],
                        )
                        if executable:
                            try:
                                result = migrate_chromium_cookies(
                                    source_path, profile_path(profile["id"]) / "firefox-data", executable
                                )
                                self.status.set(
                                    f"Imported {result['cookies_imported']} of {result['cookies_read']} browser cookies. "
                                    "Some sites may still request sign-in if they bind sessions to the original browser/device."
                                )
                                messagebox.showinfo("Session migration", self.status.get(), parent=self.root)
                            except Exception as exc:
                                messagebox.showerror(
                                    "Session migration",
                                    f"The profile settings were imported, but browser sessions could not be migrated:\\n{exc}",
                                    parent=self.root,
                                )
            except Exception as exc:
                messagebox.showerror("Import", str(exc), parent=self.root)

    def backup(self) -> None:
        profile = self._profile()
        if not profile: return
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".t3backup", filetypes=[("Encrypted Trickster backup", "*.t3backup")])
        if not path: return
        password = simpledialog.askstring("Encrypt backup", "Create a backup password (10+ characters):", show="*", parent=self.root)
        if not password: return
        try:
            create_backup(profile["id"], path, password)
            self.status.set("Encrypted full-profile backup created.")
        except Exception as exc: messagebox.showerror("Backup", str(exc), parent=self.root)

    def restore(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("Encrypted Trickster backup", "*.t3backup")])
        if not path: return
        password = simpledialog.askstring("Restore backup", "Backup password:", show="*", parent=self.root)
        if not password: return
        try:
            profile = restore_backup(path, password)
            self.selected_id = profile["id"]; self.refresh()
            self.status.set(f"Restored {profile['name']} as a separate profile.")
        except Exception as exc: messagebox.showerror("Restore backup", str(exc), parent=self.root)

    def _unlock_prompt(self) -> bool:
        for attempt in range(3):
            pin = simpledialog.askstring("Trickster 3 locked", "Enter your app PIN:", show="*", parent=self.root)
            if pin is None:
                return False
            if verify_app_pin(pin):
                return True
            messagebox.showerror("Incorrect PIN", f"That PIN is incorrect. {2 - attempt} attempt(s) remaining.", parent=self.root)
        return False

    def app_pin(self) -> None:
        if has_app_pin():
            current = simpledialog.askstring("Disable app PIN", "Enter your current PIN:", show="*", parent=self.root)
            if current is None: return
            if not verify_app_pin(current):
                messagebox.showerror("App PIN", "Incorrect current PIN.", parent=self.root); return
            if messagebox.askyesno("Disable app PIN", "Remove the desktop app lock?", parent=self.root):
                remove_app_pin()
                self.status.set("Desktop app PIN disabled.")
            return
        first = simpledialog.askstring("Set app PIN", "Choose a PIN (at least 6 characters):", show="*", parent=self.root)
        if first is None: return
        second = simpledialog.askstring("Confirm app PIN", "Enter the PIN again:", show="*", parent=self.root)
        if second != first:
            messagebox.showerror("App PIN", "The PINs did not match.", parent=self.root); return
        try:
            set_app_pin(first)
            self.status.set("Desktop app PIN enabled. It will be required next time you open Trickster 3.")
        except Exception as exc:
            messagebox.showerror("App PIN", str(exc), parent=self.root)

    def lock_now(self) -> None:
        if not has_app_pin():
            messagebox.showinfo("App PIN", "Set an app PIN first.", parent=self.root); return
        self.root.withdraw()
        if self._unlock_prompt():
            self.root.deiconify()
        else:
            self._leave()

    def fleet_manager(self) -> None:
        """Manage local inventory records independently of Android emulators."""
        window = tk.Toplevel(self.root)
        window.title("Trickster 3 · Device inventory")
        window.geometry("800x400")
        window.transient(self.root)
        frame = ttk.Frame(window, padding=16); frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Device inventory", style="Title.TLabel").pack(anchor="w")
        ttk.Label(frame, text="This computer is detected automatically. You can also keep inventory records for your other devices. Registration here is an inventory record, not a live remote connection.",
                  style="Muted.TLabel", wraplength=740).pack(anchor="w", pady=(3, 10))
        devices = ttk.Treeview(frame, columns=("platform", "class", "status"), show="tree headings", height=7)
        devices.heading("#0", text="Device")
        devices.heading("platform", text="Platform")
        devices.heading("class", text="Class")
        devices.heading("status", text="Connection")
        devices.column("#0", width=300, anchor="w")
        for key in ("platform", "class", "status"):
            devices.column(key, width=120, anchor="w")
        devices.pack(fill="x", pady=(0, 6))

        def refresh_devices():
            devices.delete(*devices.get_children())
            for row in list_devices():
                devices.insert("", "end", iid=row["device_id"], text=row.get("display_name", "Unnamed"),
                               values=(row.get("platform"), row.get("device_class"), row.get("status")))

        def add_device():
            dialog = tk.Toplevel(window)
            dialog.title("Register device")
            dialog.transient(window)
            dialog.grab_set()
            form = ttk.Frame(dialog, padding=16); form.pack(fill="both", expand=True)
            name = tk.StringVar()
            platform_var = tk.StringVar(value="windows")
            class_var = tk.StringVar(value="laptop")
            ttk.Label(form, text="Device name").grid(row=0, column=0, sticky="w", pady=5)
            ttk.Entry(form, textvariable=name, width=32).grid(row=0, column=1, sticky="ew", pady=5)
            ttk.Label(form, text="Platform").grid(row=1, column=0, sticky="w", pady=5)
            ttk.Combobox(form, textvariable=platform_var, values=("windows", "macos", "android"), state="readonly").grid(row=1, column=1, sticky="ew", pady=5)
            ttk.Label(form, text="Device class").grid(row=2, column=0, sticky="w", pady=5)
            ttk.Combobox(form, textvariable=class_var, values=("desktop", "laptop", "phone", "tablet", "emulator"), state="readonly").grid(row=2, column=1, sticky="ew", pady=5)
            ttk.Label(form, text="This adds an inventory record only. Pairing and live status require the device agent.",
                      style="Muted.TLabel", wraplength=360).grid(row=3, column=0, columnspan=2, sticky="w", pady=10)

            def save():
                label = name.get().strip()
                if not label:
                    messagebox.showerror("Register device", "Enter a device name.", parent=dialog)
                    return
                import uuid
                try:
                    save_device({"device_id": "record-" + uuid.uuid4().hex,
                                 "display_name": label, "platform": platform_var.get(),
                                 "device_class": class_var.get()})
                    dialog.destroy()
                    refresh_devices()
                except Exception as exc:
                    messagebox.showerror("Register device", str(exc), parent=dialog)

            actions = ttk.Frame(form); actions.grid(row=4, column=0, columnspan=2, sticky="e", pady=(8, 0))
            ttk.Button(actions, text="Cancel", command=dialog.destroy).pack(side="right")
            ttk.Button(actions, text="Add device", style="Primary.TButton", command=save).pack(side="right", padx=8)

        def delete_device_record():
            selected = devices.selection()
            if not selected:
                messagebox.showinfo("Remove device", "Select an inventory record first.", parent=window)
                return
            device_id = selected[0]
            if device_id.startswith("local-"):
                messagebox.showinfo("Remove device", "The current computer is detected automatically.", parent=window)
                return
            if not messagebox.askyesno("Remove device", "Remove this inventory record?", parent=window):
                return
            try:
                remove_device(device_id)
                refresh_devices()
            except Exception as exc:
                messagebox.showerror("Remove device", str(exc), parent=window)

        inventory_actions = ttk.Frame(frame); inventory_actions.pack(fill="x", pady=(0, 14))
        ttk.Button(inventory_actions, text="Add device", command=add_device).pack(side="left")
        ttk.Button(inventory_actions, text="Remove record", command=delete_device_record).pack(side="left", padx=8)
        refresh_devices()
        ttk.Button(frame, text="Close", command=window.destroy).pack(anchor="e", pady=(8, 0))

    def android_emulator_manager(self) -> None:
        """Manage Android SDK emulators without opening the device inventory."""
        window = tk.Toplevel(self.root)
        window.title("Trickster 3 · Android Emulator")
        window.geometry("800x460")
        window.transient(self.root)
        frame = ttk.Frame(window, padding=16); frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Android virtual devices", style="Title.TLabel").pack(anchor="w")
        ttk.Label(frame, text="Discover Android SDK emulators installed on this computer. Starting one opens the official Android Emulator.",
                  style="Muted.TLabel", wraplength=740).pack(anchor="w", pady=(3, 8))
        avd = ttk.Treeview(frame, columns=("status",), show="tree headings", height=7)
        avd.heading("#0", text="Virtual device"); avd.heading("status", text="Availability")
        avd.column("#0", width=450, anchor="w"); avd.column("status", width=150, anchor="w")
        avd.pack(fill="both", expand=True)
        status = tk.StringVar(value="Checking Android SDK…")
        ttk.Label(frame, textvariable=status, style="Muted.TLabel").pack(anchor="w", pady=(8, 4))

        def refresh_avds():
            avd.delete(*avd.get_children())
            rows, error = discover_emulators()
            for row in rows:
                avd.insert("", "end", iid=row["name"], text=row["name"], values=(row["status"],))
            status.set(error or f"{len(rows)} Android virtual device(s) found.")

        def launch_selected():
            selected = avd.selection()
            if not selected:
                messagebox.showinfo("Android emulator", "Select a virtual device first.", parent=window)
                return
            try:
                start_emulator(selected[0])
                status.set(f"Started Android emulator: {selected[0]}")
                window.after(1200, refresh_avds)
            except Exception as exc:
                messagebox.showerror("Android emulator", str(exc), parent=window)

        def stop_selected():
            selected = avd.selection()
            if not selected:
                messagebox.showinfo("Android emulator", "Select a running virtual device first.", parent=window)
                return
            rows, error = discover_emulators()
            item = next((row for row in rows if row["name"] == selected[0]), None)
            if error or not item or item["status"] != "running" or not item.get("serial"):
                messagebox.showinfo("Android emulator", "That virtual device is not currently running.", parent=window)
                refresh_avds()
                return
            try:
                stop_emulator(item["serial"])
                status.set(f"Stopped Android emulator: {selected[0]}")
                window.after(800, refresh_avds)
            except Exception as exc:
                messagebox.showerror("Android emulator", str(exc), parent=window)

        def delete_selected():
            selected = avd.selection()
            if not selected:
                messagebox.showinfo("Android emulator", "Select an available virtual device first.", parent=window)
                return
            name = selected[0]
            rows, error = discover_emulators()
            item = next((row for row in rows if row["name"] == name), None)
            if error or not item or item["status"] == "running":
                messagebox.showinfo("Android emulator", "Stop the virtual device before deleting it.", parent=window)
                refresh_avds()
                return
            if not messagebox.askyesno("Delete Android emulator", f"Delete virtual device '{name}' and its emulator configuration?", parent=window):
                return
            try:
                delete_emulator(name)
                status.set(f"Deleted Android emulator: {name}")
                refresh_avds()
            except Exception as exc:
                messagebox.showerror("Android emulator", str(exc), parent=window)

        def create_avd():
            dialog = tk.Toplevel(window); dialog.title("Create Android virtual device")
            dialog.transient(window); dialog.grab_set()
            form = ttk.Frame(dialog, padding=16); form.pack(fill="both", expand=True)
            name, image, device = tk.StringVar(value="Trickster_Pixel_API_35"), tk.StringVar(value="system-images;android-35;google_apis;x86_64"), tk.StringVar(value="pixel_8")
            for row, label, var, width in (
                (0, "Emulator name", name, 36),
                (1, "Installed system image package", image, 56),
                (2, "Android Studio device ID", device, 24),
            ):
                ttk.Label(form, text=label).grid(row=row, column=0, sticky="w", pady=5)
                ttk.Entry(form, textvariable=var, width=width).grid(row=row, column=1, sticky="ew", pady=5)
            ttk.Label(form, text="The system image must already be installed in Android Studio > SDK Manager > SDK Platforms. Default is Android 15 Google APIs x86_64.",
                      style="Muted.TLabel", wraplength=520).grid(row=3, column=0, columnspan=2, sticky="w", pady=8)
            def create():
                status.set("Creating Android virtual device…")
                def work():
                    try:
                        create_emulator(name.get().strip(), image.get().strip(), device.get().strip())
                        self.root.after(0, lambda: (dialog.destroy(), refresh_avds(), status.set("Android virtual device created.")))
                    except Exception as exc:
                        self.root.after(0, lambda: messagebox.showerror("Create Android emulator", str(exc), parent=dialog))
                threading.Thread(target=work, daemon=True).start()
            actions = ttk.Frame(form); actions.grid(row=4, column=0, columnspan=2, sticky="e", pady=(8, 0))
            ttk.Button(actions, text="Cancel", command=dialog.destroy).pack(side="right")
            ttk.Button(actions, text="Create emulator", style="Primary.TButton", command=create).pack(side="right", padx=8)

        buttons = ttk.Frame(frame); buttons.pack(fill="x", pady=(8, 0))
        ttk.Button(buttons, text="Create emulator", command=create_avd).pack(side="left")
        ttk.Button(buttons, text="Refresh emulators", command=refresh_avds).pack(side="left", padx=6)
        ttk.Button(buttons, text="Start selected emulator", style="Primary.TButton", command=launch_selected).pack(side="left", padx=8)
        ttk.Button(buttons, text="Stop selected emulator", command=stop_selected).pack(side="left", padx=8)
        ttk.Button(buttons, text="Delete selected emulator", command=delete_selected).pack(side="left")
        ttk.Button(buttons, text="Close", command=window.destroy).pack(side="right")
        refresh_avds()

    def _ensure_fleet_api(self, api_url: str) -> str:
        port = urllib.parse.urlsplit(api_url).port
        if self.api_server is None:
            self.api_server, self.api_token = start_api_server(port)
        elif self.api_server.server_address[1] != port:
            raise ValueError(f"The API is running on port {self.api_server.server_address[1]}; update api_url.")
        return self.api_token

    def fleet_schedule(self) -> None:
        """Edit the local fleet configuration, using the selected colour theme."""
        window = tk.Toplevel(self.root)
        window.title("Trickster 3 · Fleet Schedule")
        window.geometry("760x550")
        window.transient(self.root)
        frame = ttk.Frame(window, padding=16); frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Fleet Schedule", style="Title.TLabel").pack(anchor="w")
        ttk.Label(frame, text="Configure this laptop’s portion of the QA fleet (machine_index 0–12). Eight hours active, sixteen hours idle, four QA passes each day.",
                  style="Muted.TLabel", wraplength=700).pack(anchor="w", pady=(4, 14))
        ttk.Label(frame, text="Fleet configuration JSON").pack(anchor="w", pady=(0, 6))
        colours = self.colours
        editor = tk.Text(frame, height=13, wrap="none", font="TkFixedFont", undo=True,
                         bg=colours["raised"], fg=colours["text"], insertbackground=colours["text"],
                         highlightbackground=colours["border"], highlightcolor=colours["accent"], highlightthickness=1)
        editor.pack(fill="both", expand=True)
        message, summary = tk.StringVar(), tk.StringVar()
        ttk.Label(frame, text="Blank api_token uses the local API vault; blank profile_ids uses local inventory. Campaign kinds: profile_integrity, privacy_regression, local_endpoint. Stop before editing.",
                  style="Muted.TLabel", wraplength=700).pack(anchor="w", pady=(7, 4))
        ttk.Label(frame, textvariable=message, style="Muted.TLabel", wraplength=700).pack(anchor="w")
        ttk.Label(frame, textvariable=summary, style="Muted.TLabel", wraplength=700).pack(anchor="w", pady=(8, 4))
        expected = None

        def show_status(s):
            summary.set(" | ".join(f"{label}: {s[key]}" for label, key in (
                ("Active", "active"), ("Machine", "machine"), ("Pass", "pass_number"),
                ("Assigned", "assigned"), ("Running", "running"), ("Completed", "completed"), ("Failed", "failed"),
                ("Phase", "phase"))) + (f"\nNext transition: {s['next_start']}" if s["next_start"] else "") +
                (f"\nLast error: {s['last_error']}" if s["last_error"] else ""))
            active = s["active"]
            editor.configure(state="disabled" if active or expected is None else "normal")
            save_btn.configure(state="disabled" if active or expected is None else "normal")
            start_btn.configure(state="disabled" if active or expected is None else "normal")
            stop_btn.configure(state="normal" if active else "disabled")

        def apply_config(r):
            nonlocal expected
            expected = r["text"]
            editor.configure(state="normal")
            editor.delete("1.0", "end"); editor.insert("1.0", expected)
            show_status(r["status"])

        def save(start=False):
            if expected is None:
                return
            try:
                raw = editor.get("1.0", "end-1c")
                result = self._fleet_controller.start(raw, expected, self._ensure_fleet_api) if start else self._fleet_controller.save(raw, expected)
                apply_config(result)
                message.set("Fleet started." if start else "Configuration saved.")
            except Exception as exc:
                messagebox.showerror("Fleet Schedule", str(exc), parent=window)

        def stop():
            try:
                show_status(self._fleet_controller.stop())
                message.set("Stop requested. No new QA checks will start.")
            except Exception as exc:
                messagebox.showerror("Fleet Schedule", str(exc), parent=window)

        def poll():
            if not window.winfo_exists():
                return
            try:
                show_status(self._fleet_controller.status())
            except Exception as exc:
                summary.set(f"Status unavailable: {exc}")
            window.after(1500, poll)

        actions = ttk.Frame(frame); actions.pack(fill="x", pady=(10, 0))
        start_btn = ttk.Button(actions, text="Start fleet", style="Primary.TButton", command=lambda: save(True))
        start_btn.pack(side="right")
        stop_btn = ttk.Button(actions, text="Stop fleet", command=stop)
        stop_btn.pack(side="right", padx=8)
        save_btn = ttk.Button(actions, text="Save configuration", command=save)
        save_btn.pack(side="right")
        ttk.Button(actions, text="Close", command=window.destroy).pack(side="right", padx=8)
        try:
            apply_config(self._fleet_controller.read())
        except Exception as exc:
            editor.configure(state="disabled")
            message.set(str(exc))
        poll()

    def scraper_scheduler(self) -> None:
        """Configure user-requested, robots.txt-compliant scheduled website research."""
        window = tk.Toplevel(self.root)
        window.title("Trickster 3 · Website Scheduler")
        window.geometry("980x620")
        window.transient(self.root)
        frame = ttk.Frame(window, padding=16); frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Scheduled website research", style="Title.TLabel").pack(anchor="w")
        ttk.Label(frame, text="Add public website URLs you are authorised to access. Trickster checks robots.txt, uses a descriptive user agent, limits each page to 2 MB and schedules at 15-minute minimum intervals. It does not sign in, bypass CAPTCHAs or evade site restrictions.",
                  style="Muted.TLabel", wraplength=920).pack(anchor="w", pady=(4, 12))
        columns = ("url", "interval", "status", "next")
        table = ttk.Treeview(frame, columns=columns, show="tree headings", height=14)
        table.heading("#0", text="Scrape job")
        for key, title in (("url", "Website"), ("interval", "Every"), ("status", "Last result"), ("next", "Next run")):
            table.heading(key, text=title)
        table.column("#0", width=180, anchor="w")
        table.column("url", width=350, anchor="w")
        table.column("interval", width=80, anchor="center")
        table.column("status", width=110, anchor="center")
        table.column("next", width=170, anchor="w")
        table.pack(fill="both", expand=True, pady=(0, 8))
        status = tk.StringVar(value="Scheduler runs in the background while Trickster is open.")
        ttk.Label(frame, textvariable=status, style="Muted.TLabel").pack(anchor="w", pady=(0, 8))

        def refresh():
            table.delete(*table.get_children())
            for job in list_jobs():
                next_run = str(job.get("next_run_at") or "—").replace("T", " ")[:16]
                state = job.get("last_status", "queued") + ("" if job.get("enabled", True) else " · paused")
                table.insert("", "end", iid=job["id"], text=job["name"],
                             values=(job["url"], f'{job["interval_minutes"]} min', state, next_run))

        def selected():
            rows = table.selection()
            if not rows:
                messagebox.showinfo("Scraper scheduler", "Select a scheduled website first.", parent=window)
                return None
            return rows[0]

        def add():
            dialog = tk.Toplevel(window); dialog.title("Add scheduled website scrape")
            dialog.transient(window); dialog.grab_set()
            form = ttk.Frame(dialog, padding=16); form.pack(fill="both", expand=True)
            name, url = tk.StringVar(), tk.StringVar()
            interval, keywords = tk.StringVar(value="60"), tk.StringVar()
            for row, label, var, width in (
                (0, "Job name", name, 48), (1, "Website URL", url, 64),
                (2, "Interval (minutes; 15–10080)", interval, 12),
                (3, "Optional keywords (comma-separated)", keywords, 64),
            ):
                ttk.Label(form, text=label).grid(row=row, column=0, sticky="w", pady=5)
                ttk.Entry(form, textvariable=var, width=width).grid(row=row, column=1, sticky="ew", pady=5)
            ttk.Label(form, text="Results include page title, readable text, links and keyword matches.",
                      style="Muted.TLabel", wraplength=480).grid(row=4, column=0, columnspan=2, sticky="w", pady=8)
            def save():
                try:
                    add_job(name.get(), url.get(), int(interval.get()), [x.strip() for x in keywords.get().split(",") if x.strip()])
                    dialog.destroy(); refresh()
                    status.set("Scheduled website scrape added.")
                except Exception as exc:
                    messagebox.showerror("Add scrape job", str(exc), parent=dialog)
            buttons = ttk.Frame(form); buttons.grid(row=5, column=0, columnspan=2, sticky="e", pady=(10, 0))
            ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right")
            ttk.Button(buttons, text="Add schedule", style="Primary.TButton", command=save).pack(side="right", padx=8)

        def run_now():
            job_id = selected()
            if not job_id: return
            status.set("Scraping website…")
            def work():
                try:
                    result = run_job(job_id)
                    message = f'Completed: {result["title"] or result["url"]} · {len(result["links"])} links extracted.'
                    self.root.after(0, lambda: (status.set(message), refresh()))
                except Exception as exc:
                    self.root.after(0, lambda: (status.set(f"Scrape failed: {exc}"), refresh()))
            threading.Thread(target=work, daemon=True).start()

        def toggle():
            job_id = selected()
            if not job_id: return
            job = next((x for x in list_jobs() if x["id"] == job_id), None)
            if not job: return
            try:
                update_job(job_id, enabled=not job.get("enabled", True))
                refresh(); status.set("Schedule " + ("resumed." if not job.get("enabled", True) else "paused."))
            except Exception as exc:
                messagebox.showerror("Scraper scheduler", str(exc), parent=window)

        def remove():
            job_id = selected()
            if not job_id: return
            if not messagebox.askyesno("Delete schedule", "Delete this scheduled scrape and keep its existing result files?", parent=window): return
            try:
                delete_scrape_job(job_id); refresh(); status.set("Schedule deleted.")
            except Exception as exc:
                messagebox.showerror("Scraper scheduler", str(exc), parent=window)

        def results():
            job_id = selected()
            if not job_id: return
            result = latest_result(job_id)
            if not result:
                messagebox.showinfo("Scrape results", "No successful scrape result is available yet.", parent=window); return
            report = tk.Toplevel(window); report.title("Scrape result"); report.geometry("820x600")
            view = tk.Text(report, wrap="word"); view.pack(fill="both", expand=True, padx=10, pady=10)
            view.insert("1.0", f'Title: {result.get("title")}\nURL: {result.get("url")}\nFetched: {result.get("fetched_at")}\nKeyword matches: {", ".join(result.get("keyword_matches", []))}\n\nTEXT\n{result.get("text", "")}\n\nLINKS\n' + "\n".join(result.get("links", [])))
            view.configure(state="disabled")

        actions = ttk.Frame(frame); actions.pack(fill="x", pady=(4, 0))
        ttk.Button(actions, text="Add website", style="Primary.TButton", command=add).pack(side="left")
        ttk.Button(actions, text="Run now", command=run_now).pack(side="left", padx=6)
        ttk.Button(actions, text="Pause / resume", command=toggle).pack(side="left")
        ttk.Button(actions, text="View latest results", command=results).pack(side="left", padx=6)
        ttk.Button(actions, text="Delete schedule", command=remove).pack(side="left")
        def set_website_active(active):
            try:
                scraper_scheduler.set_fleet_active(active)
                status.set("Automatic website scheduling " + ("resumed." if active else "paused."))
            except Exception as exc:
                messagebox.showerror("Website Scheduler", str(exc), parent=window)
        ttk.Button(actions, text="Pause all", command=lambda: set_website_active(False)).pack(side="left", padx=6)
        ttk.Button(actions, text="Resume all", command=lambda: set_website_active(True)).pack(side="left")
        ttk.Button(actions, text="Close", command=window.destroy).pack(side="right")
        refresh()

    @staticmethod
    def _api_flag():
        from .profiles import PROFILE_ROOT
        return PROFILE_ROOT.parent / "automation_api_on"

    def _api_autostart(self) -> None:
        """Turns the API back on at start-up if it was on last time (Clip Engine relies on it)."""
        if self.api_server is not None or not self._api_flag().exists():
            return
        try:
            self.api_server, self.api_token = start_api_server()
            self.status.set("Local automation API running on 127.0.0.1:8765")
        except Exception as exc:  # noqa: BLE001
            self.status.set(f"Automation API couldn't start: {exc}")

    def automation_api(self) -> None:
        if self.api_server is not None:
            if self._fleet_controller.status()["active"]:
                messagebox.showinfo("Automation API", "Stop Fleet Schedule before turning off its local API.", parent=self.root)
                return
            self.api_server.shutdown()
            self.api_server.server_close()
            self.api_server = None
            try: self._api_flag().unlink()
            except OSError: pass
            self.status.set("Local automation API stopped.")
            return
        try:
            self.api_server, token = start_api_server()
            self.api_token = token
            try:
                self._api_flag().parent.mkdir(parents=True, exist_ok=True); self._api_flag().write_text("1", encoding="utf-8")
            except OSError: pass
            try:
                self.root.clipboard_clear(); self.root.clipboard_append(token)
            except Exception: pass  # noqa: BLE001
            messagebox.showinfo(
                "Trickster 3 local automation API",
                "API started on http://127.0.0.1:8765 and it will start by itself next time.\n\n"
                "The token is copied: paste it into Clip Engine (Settings > Trickster 3).\n\n"
                "Authorization: Bearer " + token + "\n\n"
                "This API accepts connections only from this computer. Keep the token private. "
                "Press Automation API again to stop it.",
                parent=self.root,
            )
            self.status.set("Local automation API running on 127.0.0.1:8765")
        except Exception as exc:
            messagebox.showerror("Automation API", str(exc), parent=self.root)

    def cloud_sign_in(self) -> None:
        email = simpledialog.askstring("Trickster account", "Email address:", parent=self.root)
        if not email: return
        password = simpledialog.askstring("Trickster account", "Password:", show="*", parent=self.root)
        if not password: return
        self.status.set("Signing in securely…")
        def run():
            try:
                self.cloud.sign_in(email.strip(), password)
                self.root.after(0, lambda: self.status.set(f"Signed in as {email.strip()}."))
                self.root.after(0, self.cloud_sync)
            except Exception as exc:
                self.root.after(0, lambda: messagebox.showerror("Cloud sign in", str(exc), parent=self.root))
        threading.Thread(target=run, daemon=True).start()

    def cloud_sync(self) -> None:
        self.status.set("Reading profiles from your Trickster account…")
        def run():
            try:
                result = self.cloud.sync_profiles()
                self.root.after(0, self.refresh)
                self.root.after(0, lambda: self.status.set(
                    f"Cloud import complete · {result['added']} added · {result['updated']} updated · {result['total']} in account."
                ))
            except Exception as exc:
                self.root.after(0, lambda: messagebox.showerror("Cloud sync", str(exc), parent=self.root))
        threading.Thread(target=run, daemon=True).start()

    def cloud_sign_out(self) -> None:
        try:
            self.cloud.sign_out()
            self.status.set("Signed out. Profiles already copied to this device remain available.")
        except Exception as exc:
            messagebox.showerror("Cloud sign out", str(exc), parent=self.root)

    def _check_updates_quietly(self) -> None:
        try:
            update = available_update()
        except UpdateError:
            return
        if update:
            self.root.after(0, lambda: self._offer_update(update))

    def check_updates(self) -> None:
        self.status.set("Checking for updates…")
        def run():
            try:
                update = available_update()
            except UpdateError as exc:
                text = str(exc)
                self.root.after(0, lambda: self.status.set(text))
                return
            if update:
                self.root.after(0, lambda: self._offer_update(update))
            else:
                self.root.after(0, lambda: self.status.set(f"You're using the latest version (build {BUILD_NUMBER})."))
        threading.Thread(target=run, daemon=True).start()

    def _offer_update(self, update: dict) -> None:
        if not messagebox.askyesno("Trickster 3 update available",
            f"You have build {BUILD_NUMBER}. Build {update['build']} is available.\n\nDownload it now?", parent=self.root):
            self.status.set("Update skipped.")
            return
        self.status.set("Downloading the Trickster 3 update…")
        def run():
            try:
                path = download_update(update)
                self.root.after(0, lambda: self._install_update(path))
            except UpdateError as exc:
                text = str(exc)
                self.root.after(0, lambda: (self.status.set(text), messagebox.showerror("Update failed", text, parent=self.root)))
        threading.Thread(target=run, daemon=True).start()

    def _install_update(self, path) -> None:
        """The installer can't replace Trickster while it is running, so close it, but only after asking."""
        windows = platform.system() == "Windows"
        what = ("Trickster and its open profiles will close so the installer can replace it."
            if windows else "The update will open. Quit Trickster, then drag the new version into Applications.")
        if not messagebox.askokcancel("Update ready", what, parent=self.root):
            self.status.set(f"The update is saved here for later: {path}")
            return
        try:
            open_installer(path)
        except OSError as exc:
            # Also happens if you press No on the Windows permission prompt.
            self.status.set(f"The installer didn't start ({exc}). You can open it yourself: {path}")
            return
        if windows:
            self._leave()

    def diagnostics(self) -> None:
        profile = self._profile()
        if not profile: return
        self.status.set("Opening Firefox and checking its actual fingerprint…")
        def run():
            try:
                report = collect_diagnostics(profile)
                lines = [f"Profile: {report['profile']}", report.get("probe_note", ""), "", "ACTUAL FIREFOX VALUES"]
                for key, value in report["actual"].items():
                    lines.append(f"{key}: {value}")
                lines.extend(["", "CONFIGURATION CHECKS"])
                for check in report["checks"]:
                    lines.append(f"{check['property']}: {check['status']} | expected={check['expected']} | actual={check['actual']}")
                output = "\\n".join(lines)
                self.root.after(0, lambda: self._show_report(output))
            except Exception as exc:
                self.root.after(0, lambda: messagebox.showerror("Fingerprint diagnostics", str(exc), parent=self.root))
            finally:
                self.root.after(0, lambda: self.status.set("Diagnostics finished."))

        threading.Thread(target=run, daemon=True).start()

    def _show_report(self, report: str) -> None:
        window = tk.Toplevel(self.root)
        window.title("Trickster 3 · Live fingerprint diagnostics")
        window.geometry("820x620")
        text = tk.Text(window, wrap="word", font=("Consolas", 10))
        text.pack(fill="both", expand=True, padx=10, pady=10)
        text.insert("1.0", report)
        text.configure(state="disabled")

    def launch(self) -> None:
        profile = self._profile()
        if not profile: return
        self.status.set(f"Launching {profile['name']}…")
        def run():
            try:
                platform_settings = profile.get("platform_fingerprints", {}).get(self.platform, {}).get("settings", {})
                proxy = platform_settings.get("proxy") or profile.get("settings", {}).get("proxy") or {}
                if proxy.get("password_ref") and str(proxy.get("type", "http")).lower() not in ("http", "https", "ssl"):
                    if profile.get("settings", {}).get("temporary"):
                        raise RuntimeError("Temporary profiles use native Firefox only; remove proxy authentication first.")
                    driver = launch_firefox(profile)
                    driver.get(profile.get("start_url") or "about:blank")
                    self.drivers.append(driver)
                    message = f"{profile['name']} is running with authenticated proxy support. This launch uses WebDriver."
                else:
                    process = open_firefox(profile)
                    message = f"{profile['name']} is running in native Firefox (PID {process.pid}); websites do not see WebDriver automation."
                    if profile.get("settings", {}).get("temporary"):
                        def cleanup_temp():
                            process.wait()
                            try:
                                delete_profile(profile["id"])
                                self.root.after(0, lambda: (self.refresh(), self.status.set("Temporary private profile erased.")))
                            except Exception:
                                cleanup_temporary_profiles()
                        threading.Thread(target=cleanup_temp, daemon=True).start()
                self.root.after(0, lambda: self.status.set(message))
            except Exception as exc:
                self.root.after(0, lambda: messagebox.showerror("Firefox launch failed", str(exc), parent=self.root))
        threading.Thread(target=run, daemon=True).start()


def main() -> None:
    root = tk.Tk()
    root.withdraw()
    try:
        TricksterWindow(root)
    except SystemExit:
        root.destroy()
        return
    root.deiconify()
    root.mainloop()


if __name__ == "__main__":
    main()
