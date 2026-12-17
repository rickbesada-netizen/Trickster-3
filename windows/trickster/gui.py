from __future__ import annotations

import getpass
import platform
import shutil
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from .backups import create_backup, restore_backup
from .api_server import start_api_server
from .cloud_sync import CloudSync
from .security import has_app_pin, remove_app_pin, set_app_pin, verify_app_pin
from .credentials import delete_proxy_password, get_proxy_password, set_proxy_password
from .fingerprints import apply_device_preset, available_locales, available_presets
from .diagnostics import collect_diagnostics
from .launcher import launch_firefox, open_firefox
from .updater import UpdateError, available_update, download as download_update, open_installer
from .version import BUILD_NUMBER, VERSION
from .profiles import (
    create_profile, delete_profile, duplicate_profile, export_profile,
    import_profile, list_profiles, load_profile, save_profile, cleanup_temporary_profiles,
)


class TricksterWindow:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        if has_app_pin() and not self._unlock_prompt():
            raise SystemExit("App lock cancelled.")
        cleanup_temporary_profiles()
        self.root.title("Trickster 3 — Gecko Profile Manager")
        self.root.geometry("1040x650")
        self.root.minsize(820, 520)
        self.selected_id: str | None = None
        self.platform = "windows" if platform.system() == "Windows" else "macos"
        self.cloud = CloudSync()
        self.api_server = None
        self.drivers = []

        header = ttk.Frame(root, padding=14)
        header.pack(fill="x")
        ttk.Label(header, text="TRICKSTER 3", font=("Segoe UI", 19, "bold")).pack(side="left")
        ttk.Label(header, text="Firefox profile manager · isolated browser identities", font=("Segoe UI", 10)).pack(side="left", padx=16)

        body = ttk.Frame(root, padding=(14, 0, 14, 8))
        body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(body, columns=("group", "proxy", "fingerprint", "updated"), show="tree headings", selectmode="browse")
        for key, title, width in (
            ("#0", "Profile", 230), ("group", "Group", 130),
            ("proxy", "Proxy", 190), ("fingerprint", "Device identity", 250),
            ("updated", "Last updated", 160),
        ):
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="w")
        self.tree.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        scroll.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind("<<TreeviewSelect>>", self._select)
        self.tree.bind("<Double-1>", lambda _e: self.launch())

        actions = ttk.Frame(root, padding=(14, 6))
        actions.pack(fill="x")
        buttons = (
            ("New profile", self.create), ("Temporary private", self.create_temporary), ("Rename", self.rename),
            ("Group", self.group), ("Duplicate", self.duplicate),
            ("Delete", self.delete), ("Private mode", self.private_mode), ("Fingerprint", self.fingerprint),
            ("Proxy", self.proxy), ("Export config", self.export),
            ("Import config", self.import_config), ("Encrypted backup", self.backup),
            ("Restore backup", self.restore), ("App PIN", self.app_pin), ("Lock now", self.lock_now), ("Automation API", self.automation_api), ("Cloud sign in", self.cloud_sign_in), ("Sync profiles", self.cloud_sync), ("Sign out", self.cloud_sign_out), ("Diagnostics", self.diagnostics), ("Check updates", self.check_updates), ("Launch Firefox", self.launch),
        )
        for label, command in buttons:
            ttk.Button(actions, text=label, command=command).pack(side="left", padx=(0, 5), pady=3)

        self.status = tk.StringVar(value="Ready · profile data is stored locally.")
        ttk.Label(root, textvariable=self.status, padding=(14, 0, 14, 10)).pack(anchor="w")
        self.refresh()
        threading.Thread(target=self._check_updates_quietly, daemon=True).start()

    def _select(self, _event=None) -> None:
        selected = self.tree.selection()
        self.selected_id = selected[0] if selected else None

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
        selected = self.selected_id
        self.tree.delete(*self.tree.get_children())
        profiles = list_profiles()
        for profile in profiles:
            settings = profile.get("settings", {})
            proxy = settings.get("proxy") or {}
            proxy_text = f"{proxy.get('type', 'proxy')}://{proxy.get('host', '')}:{proxy.get('port', '')}" if proxy else "Direct"
            if profile.get("proxy_auth_status"):
                proxy_text += " · authentication unavailable"
            platform_config = profile.get("platform_fingerprints", {}).get(self.platform, {})
            fp = platform_config.get("fingerprint") or profile.get("fingerprint", {})
            device = fp.get("device_model") or "Native Firefox identity"
            updated = str(profile.get("updated_at", "")).replace("T", " ")[:16]
            self.tree.insert("", "end", iid=profile["id"], values=(profile.get("group", "General"), proxy_text, device, updated), text=profile["name"])
        if selected and self.tree.exists(selected):
            self.tree.selection_set(selected)
        self.status.set(f"Trickster {VERSION} · build {BUILD_NUMBER} · {len(profiles)} profile(s) · {self.platform.title()}")

    def create(self) -> None:
        name = simpledialog.askstring("New profile", "Profile name:", parent=self.root)
        if name is None:
            return
        try:
            profile = create_profile(name)
            self.selected_id = profile["id"]
            self.refresh()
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

    def fingerprint(self) -> None:
        profile = self._profile()
        if not profile: return
        device_class = tk.StringVar(value="desktop")
        preset = tk.StringVar()
        locale = tk.StringVar(value="Melbourne, AU")
        current_fp = profile.get("platform_fingerprints", {}).get(self.platform, {}).get("fingerprint") or profile.get("fingerprint", {})
        webrtc = tk.StringVar(value=current_fp.get("webrtc_policy", "default"))
        resist = tk.BooleanVar(value=bool(current_fp.get("resist_fingerprinting", False)))
        dialog = tk.Toplevel(self.root)
        dialog.title(f"Fingerprint · {profile['name']}")
        dialog.transient(self.root); dialog.grab_set()
        frame = ttk.Frame(dialog, padding=18); frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Device category").grid(row=0, column=0, sticky="w", pady=5)
        classes = ttk.Combobox(frame, textvariable=device_class, values=("desktop", "laptop"), state="readonly", width=28)
        classes.grid(row=0, column=1, sticky="ew", pady=5)
        ttk.Label(frame, text="GPU / device preset").grid(row=1, column=0, sticky="w", pady=5)
        presets = ttk.Combobox(frame, textvariable=preset, state="readonly", width=48)
        presets.grid(row=1, column=1, sticky="ew", pady=5)
        ttk.Label(frame, text="Locale / timezone / location").grid(row=2, column=0, sticky="w", pady=5)
        locales = [x["label"] for x in available_locales()]
        locale_box = ttk.Combobox(frame, textvariable=locale, values=locales, state="readonly", width=48)
        locale_box.grid(row=2, column=1, sticky="ew", pady=5)

        def load_presets(*_):
            options = available_presets(self.platform, device_class.get())
            labels = [x["label"] for x in options]
            presets.configure(values=labels)
            if labels: preset.set(labels[0])
        classes.bind("<<ComboboxSelected>>", load_presets)
        load_presets()
        ttk.Label(frame, text="WebRTC privacy policy").grid(row=3, column=0, sticky="w", pady=5)
        ttk.Combobox(frame, textvariable=webrtc, values=("default", "disable_non_proxied_udp", "disable"), state="readonly", width=48).grid(row=3, column=1, sticky="ew", pady=5)
        ttk.Checkbutton(frame, text="Enable Gecko built-in fingerprint resistance (standardizes some values)", variable=resist).grid(row=4, column=0, columnspan=2, sticky="w", pady=6)
        ttk.Label(frame, text="This reduces fingerprinting entropy; it does not imitate the selected device. Canvas/audio seeds and fonts are not custom-overridden.", wraplength=430).grid(row=5, column=0, columnspan=2, sticky="w", pady=10)

        def apply():
            try:
                apply_device_preset(profile, self.platform, device_class.get(), preset.get(), locale.get())
                platform_fp = profile.setdefault("platform_fingerprints", {}).setdefault(self.platform, {}).setdefault("fingerprint", {})
                platform_fp["webrtc_policy"] = webrtc.get()
                platform_fp["resist_fingerprinting"] = bool(resist.get())
                save_profile(profile)
                dialog.destroy(); self.refresh()
                self.status.set("Fingerprint saved. Check the capability report for properties Gecko cannot override.")
            except Exception as exc:
                messagebox.showerror("Fingerprint", str(exc), parent=dialog)
        ttk.Button(frame, text="Apply to this profile", command=apply).grid(row=6, column=1, sticky="e", pady=(8, 0))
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
            self.root.destroy()

    def automation_api(self) -> None:
        if self.api_server is not None:
            self.api_server.shutdown()
            self.api_server.server_close()
            self.api_server = None
            self.status.set("Local automation API stopped.")
            return
        try:
            self.api_server, token = start_api_server()
            messagebox.showinfo(
                "Trickster 3 local automation API",
                "API started on http://127.0.0.1:8765\\n\\n"
                "Authorization: Bearer " + token + "\\n\\n"
                "This API accepts connections only from this computer. Keep the token private.",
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
        what = ("Trickster will close so the installer can replace it."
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
            self.root.destroy()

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
                if proxy.get("password_ref"):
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
