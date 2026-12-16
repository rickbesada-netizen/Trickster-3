from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from .launcher import launch_firefox
from .profiles import create_profile, delete_profile, duplicate_profile, list_profiles, load_profile, save_profile
from .fingerprints import apply_device_preset, available_locales, available_presets


class TricksterWindow:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Trickster 3")
        self.root.geometry("760x500")
        self.root.minsize(620, 400)
        self.selected_id: str | None = None

        header = ttk.Frame(root, padding=16)
        header.pack(fill="x")
        ttk.Label(header, text="TRICKSTER 3", font=("Segoe UI", 18, "bold")).pack(side="left")
        ttk.Label(header, text="Gecko profile manager", font=("Segoe UI", 10)).pack(side="left", padx=14)

        body = ttk.Frame(root, padding=(16, 0, 16, 16))
        body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(body, columns=("group", "engine", "proxy", "fingerprint"), show="tree headings", selectmode="browse")
        self.tree.heading("group", text="Group")
        self.tree.heading("engine", text="Engine")
        self.tree.heading("proxy", text="Proxy")
        self.tree.heading("fingerprint", text="Device fingerprint")
        self.tree.column("group", width=160)
        self.tree.column("engine", width=100)
        self.tree.column("proxy", width=180)
        self.tree.column("fingerprint", width=240)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._select)

        actions = ttk.Frame(root, padding=16)
        actions.pack(fill="x")
        for label, command in (
            ("Create", self.create),
            ("Duplicate", self.duplicate),
            ("Delete", self.delete),
            ("Fingerprint", self.fingerprint),
            ("Launch Firefox", self.launch),
            ("Refresh", self.refresh),
        ):
            ttk.Button(actions, text=label, command=command).pack(side="left", padx=(0, 8))

        self.status = tk.StringVar(value="Profiles are stored locally on this Windows device.")
        ttk.Label(root, textvariable=self.status, padding=(16, 0, 16, 12)).pack(anchor="w")
        self.refresh()

    def _select(self, _event=None) -> None:
        selected = self.tree.selection()
        self.selected_id = selected[0] if selected else None

    def refresh(self) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        for profile in list_profiles():
            proxy = profile.get("settings", {}).get("proxy") or {}
            proxy_text = f"{proxy.get('type', 'proxy')}://{proxy.get('host', '')}:{proxy.get('port', '')}" if proxy else "Direct"
            platform_config = profile.get("platform_fingerprints", {}).get("windows", {})
            fingerprint = platform_config.get("fingerprint") or profile.get("fingerprint", {})
            device = fingerprint.get("device_model") or "Default Gecko"
            self.tree.insert("", "end", iid=profile["id"], values=(
                profile.get("group", "General"), "Firefox / Gecko", proxy_text, device
            ), text=profile["name"])
        # Display profile names in the first visible column via the tree's row label.
        self.tree.heading("#0", text="Profile")
        self.tree.column("#0", width=220)
        self.status.set(f"{len(list_profiles())} saved profile(s)")

    def create(self) -> None:
        name = simpledialog.askstring("Create profile", "Profile name:", parent=self.root)
        if name is None:
            return
        try:
            profile = create_profile(name)
            self.refresh()
            self.tree.selection_set(profile["id"])
            self.status.set(f"Created {profile['name']}")
        except Exception as exc:
            messagebox.showerror("Trickster 3", str(exc))

    def duplicate(self) -> None:
        if not self.selected_id:
            messagebox.showinfo("Select a profile", "Choose a profile first.")
            return
        try:
            profile = duplicate_profile(self.selected_id)
            self.refresh()
            self.tree.selection_set(profile["id"])
        except Exception as exc:
            messagebox.showerror("Trickster 3", str(exc))

    def delete(self) -> None:
        if not self.selected_id:
            messagebox.showinfo("Select a profile", "Choose a profile first.")
            return
        if not messagebox.askyesno("Delete profile", "Delete this profile and its local Firefox data?"):
            return
        try:
            delete_profile(self.selected_id)
            self.selected_id = None
            self.refresh()
        except Exception as exc:
            messagebox.showerror("Trickster 3", str(exc))

    def launch(self) -> None:
        if not self.selected_id:
            messagebox.showinfo("Select a profile", "Choose a profile first.")
            return
        profile = load_profile(self.selected_id)
        self.status.set(f"Launching {profile['name']}…")

        def run() -> None:
            try:
                driver = launch_firefox(profile)
                driver.get("about:blank")
                self.root.after(0, lambda: self.status.set(f"{profile['name']} is running in Firefox."))
            except Exception as exc:
                self.root.after(0, lambda: messagebox.showerror("Firefox launch failed", str(exc)))

        threading.Thread(target=run, daemon=True).start()


def main() -> None:
    root = tk.Tk()
    TricksterWindow(root)
    root.mainloop()


if __name__ == "__main__":
    main()
