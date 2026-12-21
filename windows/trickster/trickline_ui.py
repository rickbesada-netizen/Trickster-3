"""TrickLine screens for Trickster 3: link a phone number to a profile and see the codes it gets."""
from __future__ import annotations

import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable

from .profiles import PROFILE_ROOT, load_profile, save_profile
from .trickline_link import (TrickLineClient, TrickLineError, TrickLineSettings, clean_url, message_view,
                             pretty_number, valid_number)

SETTINGS = TrickLineSettings(PROFILE_ROOT.parent / "trickline.json")
REFRESH_MS = 5000


def _in_background(root: tk.Misc, work: Callable[[], Any], done: Callable[[Any], None], failed: Callable[[str], None]) -> None:
    """Runs work() off the screen's thread, then hands the result back to it."""
    def run():
        try:
            result = work()
        except TrickLineError as exc:
            msg = str(exc)
            root.after(0, lambda: failed(msg) if root.winfo_exists() else None)
        except Exception as exc:   # never leave the screen stuck on "Loading…"
            msg = f"Something went wrong: {exc}"
            root.after(0, lambda: failed(msg) if root.winfo_exists() else None)
        else:
            root.after(0, lambda: done(result) if root.winfo_exists() else None)
    threading.Thread(target=run, daemon=True).start()


def _dialog(parent: tk.Misc, title: str) -> tuple[tk.Toplevel, ttk.Frame]:
    dialog = tk.Toplevel(parent); dialog.title(title); dialog.transient(parent)
    frame = ttk.Frame(dialog, padding=18); frame.pack(fill="both", expand=True)
    return dialog, frame


def _copy(widget: tk.Misc, text: str) -> None:
    widget.clipboard_clear(); widget.clipboard_append(text); widget.update()


def _client_or_ask(window) -> TrickLineClient | None:
    client = SETTINGS.client()
    if client is None:
        if messagebox.askyesno("TrickLine", "Connect Trickster to your TrickLine site first. Do it now?", parent=window.root):
            open_settings(window)
    return client


def _texts_table(frame: ttk.Frame, columns: tuple[tuple[str, str, int], ...]) -> ttk.Treeview:
    box = ttk.Frame(frame); box.pack(fill="both", expand=True, pady=(8, 8))
    tree = ttk.Treeview(box, columns=[c[0] for c in columns], show="headings", height=9, selectmode="browse")
    for key, title, width in columns:
        tree.heading(key, text=title, anchor="w"); tree.column(key, width=width, minwidth=60, anchor="w", stretch=key == "body")
    scroll = ttk.Scrollbar(box, orient="vertical", command=tree.yview); tree.configure(yscrollcommand=scroll.set)
    tree.pack(side="left", fill="both", expand=True); scroll.pack(side="right", fill="y")
    return tree


# ---------------------------------------------------------------- settings
def open_settings(window) -> None:
    dialog, frame = _dialog(window.root, "TrickLine")
    ttk.Label(frame, text="Connect TrickLine", style="Title.TLabel").pack(anchor="w")
    ttk.Label(frame, style="Muted.TLabel", wraplength=440, justify="left", text=(
        "TrickLine keeps your phone numbers and the texts they receive. Make a key in TrickLine: "
        "Settings, Trickster link. Then paste the site address and the key here.")).pack(anchor="w", pady=(4, 12))
    saved = SETTINGS.load()
    url, key = tk.StringVar(value=saved["url"] or "https://trickline-tricks.netlify.app"), tk.StringVar(value=saved["key"])
    ttk.Label(frame, text="TrickLine address").pack(anchor="w")
    ttk.Entry(frame, textvariable=url, width=52).pack(fill="x", pady=(2, 10))
    ttk.Label(frame, text="Key (starts with tlk_)").pack(anchor="w")
    ttk.Entry(frame, textvariable=key, width=52, show="•").pack(fill="x", pady=(2, 10))
    result = ttk.Label(frame, style="Muted.TLabel", wraplength=440, justify="left"); result.pack(anchor="w")
    buttons = ttk.Frame(frame); buttons.pack(fill="x", pady=(12, 0))

    def connect():
        try:
            client = TrickLineClient(url.get(), key.get())
        except TrickLineError as exc:
            result.configure(text=str(exc)); return
        if not key.get().strip().startswith("tlk_"):
            result.configure(text="That doesn't look like a TrickLine key. It starts with tlk_."); return
        result.configure(text="Checking…"); save_button.state(["disabled"])
        def ok(info):
            SETTINGS.save(client.url, client.key)
            save_button.state(["!disabled"])
            mode = ", in test mode (pretend numbers)" if info.get("provider") == "mock" else ""
            result.configure(text=f"Connected to {info.get('business', 'TrickLine')}{mode}.")
            window.status.set("TrickLine connected.")
        def bad(msg):
            save_button.state(["!disabled"]); result.configure(text=msg)
        _in_background(dialog, client.ping, ok, bad)

    def disconnect():
        SETTINGS.clear(); key.set(""); result.configure(text="Disconnected. Your profiles keep their numbers.")

    save_button = ttk.Button(buttons, text="Connect", style="Primary.TButton", command=connect); save_button.pack(side="left")
    ttk.Button(buttons, text="Disconnect", command=disconnect).pack(side="left", padx=(8, 0))
    ttk.Button(buttons, text="Close", command=dialog.destroy).pack(side="right")


# ---------------------------------------------------------------- one profile's number and codes
def open_phone(window, profile: dict) -> None:
    client = _client_or_ask(window)
    if client is None:
        return
    pid = profile["id"]
    dialog, frame = _dialog(window.root, f"Phone · {profile['name']}")
    dialog.geometry("720x520"); dialog.minsize(600, 440)
    ttk.Label(frame, text=profile["name"], style="Title.TLabel").pack(anchor="w")
    current = ttk.Label(frame, font=("", 13, "bold")); current.pack(anchor="w", pady=(4, 2))
    note = ttk.Label(frame, style="Muted.TLabel", wraplength=660, justify="left"); note.pack(anchor="w")

    pick_row = ttk.Frame(frame); pick_row.pack(fill="x", pady=(12, 0))
    ttk.Label(pick_row, text="Number").pack(side="left")
    choice = tk.StringVar()
    picker = ttk.Combobox(pick_row, textvariable=choice, state="readonly", width=48); picker.pack(side="left", padx=8)
    link_button = ttk.Button(pick_row, text="Link", style="Primary.TButton"); link_button.pack(side="left")
    unlink_button = ttk.Button(pick_row, text="Unlink"); unlink_button.pack(side="left", padx=(8, 0))

    ttk.Label(frame, text="TEXTS RECEIVED", style="Muted.TLabel").pack(anchor="w", pady=(16, 0))
    tree = _texts_table(frame, (("when", "When", 120), ("sender", "From", 120), ("code", "Code", 100), ("body", "Text", 340)))
    actions = ttk.Frame(frame); actions.pack(fill="x")
    copy_code = ttk.Button(actions, text="Copy code", style="Primary.TButton"); copy_code.pack(side="left")
    copy_number = ttk.Button(actions, text="Copy number"); copy_number.pack(side="left", padx=(8, 0))
    ttk.Button(actions, text="Close", command=dialog.destroy).pack(side="right")
    state: dict[str, Any] = {"numbers": [], "views": {}, "number": str(profile.get("phone_number") or ""), "busy": False}

    def owners() -> dict[str, str]:
        return {str(p.get("phone_number")): p["name"] for p in window.profiles if p.get("phone_number") and p["id"] != pid}

    def show_current():
        n = state["number"]
        current.configure(text=pretty_number(n) if n else "No number linked yet")
        unlink_button.state(["!disabled"] if n else ["disabled"]); copy_number.state(["!disabled"] if n else ["disabled"])
        if not n:
            note.configure(text="Pick one of your TrickLine numbers and click Link. Use it when a site asks for a phone number, and its codes show up here.")

    def fill_picker():
        used = owners()
        labels = []
        for item in state["numbers"]:
            e = item["e164"]; extra = f"used by {used[e]}" if e in used else (item.get("label") or "free")
            labels.append(f"{pretty_number(e)}   ·   {extra}")
        picker["values"] = labels
        if state["number"] in [x["e164"] for x in state["numbers"]]:
            picker.current([x["e164"] for x in state["numbers"]].index(state["number"]))
        elif labels:
            free = [i for i, x in enumerate(state["numbers"]) if x["e164"] not in used]
            picker.current(free[0] if free else 0)
        if not state["numbers"]:
            note.configure(text="Your TrickLine has no numbers yet. Buy one in TrickLine: Numbers, then come back.")

    def load_numbers():
        _in_background(dialog, client.numbers, lambda nums: (state.update(numbers=nums), fill_picker()), lambda m: note.configure(text=m))

    def save_number(number: str):
        try:
            fresh = load_profile(pid)
            fresh["phone_number"] = number
            save_profile(fresh)
        except Exception as exc:
            messagebox.showerror("Phone", f"Couldn't save the profile: {exc}", parent=dialog); return False
        state["number"] = number
        window.refresh(); show_current(); fill_picker(); refresh_texts()
        return True

    def link():
        idx = picker.current()
        if idx < 0:
            return
        number = state["numbers"][idx]["e164"]
        used = owners()
        if number in used and not messagebox.askyesno("Phone", f"{pretty_number(number)} is already linked to {used[number]}. "
                                                       "Link it to this profile too? Both will see the same texts.", parent=dialog):
            return
        if save_number(number):
            window.status.set(f"{profile['name']} now uses {pretty_number(number)}.")
            # Name it after the profile in TrickLine too (not needed for anything to work).
            threading.Thread(target=lambda: _quietly(lambda: client.set_label(number, profile["name"][:80])), daemon=True).start()

    def unlink():
        number = state["number"]
        if number and messagebox.askyesno("Phone", f"Unlink {pretty_number(number)} from this profile? The number stays in TrickLine.", parent=dialog):
            save_number("")
            threading.Thread(target=lambda: _quietly(lambda: client.set_label(number, "")), daemon=True).start()

    def refresh_texts():
        if not dialog.winfo_exists():
            return
        number = state["number"]
        if not number or state["busy"]:
            if not number:
                tree.delete(*tree.get_children())
            return
        state["busy"] = True
        def shown(rows):
            state["busy"] = False
            if number != state["number"]:
                return
            views = [message_view(m) for m in rows]
            picked = tree.selection()
            tree.delete(*tree.get_children()); state["views"] = {}
            for v in views:
                iid = str(v["id"]); state["views"][iid] = v
                tree.insert("", "end", iid=iid, values=(v["when"], pretty_number(v["sender"]) if valid_number(v["sender"]) else v["sender"], v["code"] or "—", v["body"].replace("\n", " ")))
            if picked and picked[0] in state["views"]:
                tree.selection_set(picked[0])
            newest = next((v for v in views if v["code"]), None)
            note.configure(text=f"Newest code: {newest['code']} ({newest['when']}). Updates every few seconds." if newest
                           else "No codes yet. Ask the site to send one; it shows up here within a few seconds.")
        def failed(msg):
            state["busy"] = False; note.configure(text=msg)
        _in_background(dialog, lambda: client.messages(number, limit=30), shown, failed)

    def tick():
        if dialog.winfo_exists():
            refresh_texts(); dialog.after(REFRESH_MS, tick)

    def do_copy_code():
        picked = tree.selection()
        views = [state["views"][picked[0]]] if picked else [v for v in state["views"].values() if v["code"]][:1]
        code = views[0]["code"] if views else ""
        if not code:
            note.configure(text="There's no code to copy yet."); return
        _copy(dialog, code); window.status.set(f"Copied code {code}."); note.configure(text=f"Copied {code}. Paste it into the site.")

    def do_copy_number():
        if state["number"]:
            local = pretty_number(state["number"]).replace(" ", "")
            _copy(dialog, local if local.startswith("0") else state["number"])
            note.configure(text=f"Copied {pretty_number(state['number'])}.")

    link_button.configure(command=link); unlink_button.configure(command=unlink)
    copy_code.configure(command=do_copy_code); copy_number.configure(command=do_copy_number)
    tree.bind("<Double-1>", lambda _e: do_copy_code())
    show_current(); load_numbers(); tick()


def _quietly(fn: Callable[[], Any]) -> None:
    try:
        fn()
    except Exception:
        pass


# ---------------------------------------------------------------- every number's texts
def open_inbox(window) -> None:
    client = _client_or_ask(window)
    if client is None:
        return
    dialog, frame = _dialog(window.root, "Texts and codes")
    dialog.geometry("900x520"); dialog.minsize(640, 400)
    ttk.Label(frame, text="Texts and codes", style="Title.TLabel").pack(anchor="w")
    note = ttk.Label(frame, style="Muted.TLabel", text="Every text your TrickLine numbers received, newest first. Updates every few seconds.")
    note.pack(anchor="w", pady=(4, 0))
    tree = _texts_table(frame, (("when", "When", 100), ("profile", "Profile", 190), ("number", "Number", 115), ("code", "Code", 90), ("body", "Text", 300)))
    actions = ttk.Frame(frame); actions.pack(fill="x")
    views: dict[str, dict] = {}
    busy = {"on": False}

    def refresh():
        if not dialog.winfo_exists() or busy["on"]:
            return
        busy["on"] = True
        def shown(rows):
            busy["on"] = False
            owners: dict[str, list[str]] = {}
            for p in window.profiles:
                if p.get("phone_number"):
                    owners.setdefault(str(p["phone_number"]), []).append(p["name"])
            picked = tree.selection()
            tree.delete(*tree.get_children()); views.clear()
            for m in rows:
                v = message_view(m); iid = str(v["id"]); views[iid] = v
                tree.insert("", "end", iid=iid, values=(v["when"], ", ".join(owners.get(v["number"], [])) or "Not linked",
                                                        pretty_number(v["number"]), v["code"] or "—", v["body"].replace("\n", " ")))
            if picked and picked[0] in views:
                tree.selection_set(picked[0])
            if not rows:
                note.configure(text="No texts yet. They show up here a few seconds after they arrive.")
        def failed(msg):
            busy["on"] = False; note.configure(text=msg)
        _in_background(dialog, lambda: client.messages(limit=60), shown, failed)

    def tick():
        if dialog.winfo_exists():
            refresh(); dialog.after(REFRESH_MS, tick)

    def copy_code():
        picked = tree.selection()
        v = views.get(picked[0]) if picked else None
        if not v or not v["code"]:
            note.configure(text="Pick a text with a code first."); return
        _copy(dialog, v["code"]); note.configure(text=f"Copied {v['code']}."); window.status.set(f"Copied code {v['code']}.")

    ttk.Button(actions, text="Copy code", style="Primary.TButton", command=copy_code).pack(side="left")
    ttk.Button(actions, text="Close", command=dialog.destroy).pack(side="right")
    tree.bind("<Double-1>", lambda _e: copy_code())
    tick()
