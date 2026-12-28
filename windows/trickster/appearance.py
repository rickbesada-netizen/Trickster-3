"""Colour themes and layouts. Any theme works with any layout."""
from __future__ import annotations

import json
import os
import platform
import tempfile
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from .profiles import PROFILE_ROOT

THEMES: dict[str, dict] = {
    "trickster": dict(name="Trickster", light=False, bg="#0E1316", panel="#161D21", raised="#1C252A", sidebar="#12181B", border="#2B383E", text="#E4ECEE", muted="#93A3A9", accent="#57E0C4", on_accent="#06201C", chosen="#2F544C", warn="#F2B84B", bad="#F58482"),
    "midnight": dict(name="Midnight", light=False, bg="#0B1020", panel="#131A30", raised="#1B2442", sidebar="#0F1528", border="#2A3558", text="#E8ECFA", muted="#9AA6CC", accent="#7AA2FF", on_accent="#071230", chosen="#29407E", warn="#F5C26B", bad="#FF8A94"),
    "plum": dict(name="Plum", light=False, bg="#17101D", panel="#21182A", raised="#2C2138", sidebar="#1B1322", border="#41314F", text="#F3EAF7", muted="#B5A1C2", accent="#E79BE8", on_accent="#2A0A2E", chosen="#5A3363", warn="#F4C06A", bad="#FF8D9B"),
    "ember": dict(name="Ember", light=False, bg="#17120E", panel="#211A14", raised="#2C231B", sidebar="#1B1510", border="#44372A", text="#F6EDE3", muted="#B9A78F", accent="#FFB057", on_accent="#2B1600", chosen="#63431C", warn="#FFD36B", bad="#FF8F7E"),
    "daylight": dict(name="Daylight", light=True, bg="#F5F7F8", panel="#FFFFFF", raised="#EAF0F1", sidebar="#ECF1F2", border="#C9D4D7", text="#142024", muted="#50626A", accent="#00695C", on_accent="#FFFFFF", chosen="#C6E6E0", warn="#7A4E00", bad="#B3261E"),
    "contrast": dict(name="High contrast", light=False, bg="#000000", panel="#0A0A0A", raised="#1A1A1A", sidebar="#000000", border="#8C8C8C", text="#FFFFFF", muted="#D6D6D6", accent="#FFE600", on_accent="#000000", chosen="#4D4500", warn="#FFB84D", bad="#FF9C9C"),
}

LAYOUTS = {"table": "Table", "cards": "Cards", "compact": "Compact list"}
_FILE = PROFILE_ROOT.parent / "appearance.json"
FONT = "Segoe UI" if platform.system() == "Windows" else "Helvetica Neue" if platform.system() == "Darwin" else "DejaVu Sans"


def load() -> tuple[str, str]:
    try:
        data = json.loads(_FILE.read_text(encoding="utf-8"))
        theme, layout = data.get("theme"), data.get("layout")
    except (OSError, ValueError, AttributeError):
        theme = layout = None
    return (
        theme if isinstance(theme, str) and theme in THEMES else "trickster",
        layout if isinstance(layout, str) and layout in LAYOUTS else "table",
    )


def save(theme: str, layout: str) -> None:
    _FILE.parent.mkdir(parents=True, exist_ok=True)
    # Write beside the destination so a failed or interrupted write does not
    # truncate the existing appearance settings.
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=_FILE.parent,
            prefix=f".{_FILE.name}.", suffix=".tmp", delete=False,
        ) as temp:
            temp_path = Path(temp.name)
            json.dump({"theme": theme, "layout": layout}, temp)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp_path, _FILE)
    finally:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass


def apply(root: tk.Tk, theme: str, layout: str) -> dict:
    """Styles every standard control, including the ones in pop-up windows."""
    c = THEMES[theme]
    style = ttk.Style(root)
    style.theme_use("clam")   # the built-in Windows and Mac styles ignore custom colours
    root.configure(bg=c["bg"])
    for key, value in (("*Toplevel.background", c["bg"]), ("*Dialog.background", c["bg"]), ("*Text.background", c["panel"]), ("*Text.foreground", c["text"]),
                       ("*Text.insertBackground", c["text"]), ("*TCombobox*Listbox.background", c["panel"]), ("*TCombobox*Listbox.foreground", c["text"]),
                       ("*TCombobox*Listbox.selectBackground", c["chosen"]), ("*TCombobox*Listbox.selectForeground", c["text"]),
                       ("*Menu.background", c["panel"]), ("*Menu.foreground", c["text"]), ("*Menu.activeBackground", c["chosen"]), ("*Menu.activeForeground", c["text"])):
        root.option_add(key, value, "interactive")
    style.configure(".", background=c["bg"], foreground=c["text"], fieldbackground=c["panel"], bordercolor=c["border"], lightcolor=c["border"],
                    darkcolor=c["border"], troughcolor=c["bg"], selectbackground=c["chosen"], selectforeground=c["text"], insertcolor=c["text"],
                    focuscolor=c["accent"], font=(FONT, 10))
    style.configure("Side.TFrame", background=c["sidebar"])
    style.configure("Line.TFrame", background=c["border"])
    style.configure("Brand.TLabel", background=c["sidebar"], font=(FONT, 16, "bold"))
    style.configure("Section.TLabel", background=c["sidebar"], foreground=c["muted"], font=(FONT, 8, "bold"))
    style.configure("SideNote.TLabel", background=c["sidebar"], foreground=c["muted"], font=(FONT, 9))
    style.configure("Title.TLabel", font=(FONT, 15, "bold"))
    style.configure("Muted.TLabel", foreground=c["muted"])
    style.configure("TButton", background=c["raised"], foreground=c["text"], padding=(12, 7), relief="flat", borderwidth=1, width=-1)
    style.map("TButton", background=[("active", c["chosen"]), ("disabled", c["bg"])], foreground=[("disabled", c["muted"])])
    style.configure("Primary.TButton", background=c["accent"], foreground=c["on_accent"], bordercolor=c["accent"], lightcolor=c["accent"], darkcolor=c["accent"], font=(FONT, 10, "bold"))
    style.map("Primary.TButton", background=[("active", c["text"])], foreground=[("active", c["bg"])])
    style.configure("Danger.TButton", foreground=c["bad"])
    style.configure("Side.TButton", background=c["sidebar"], bordercolor=c["sidebar"], lightcolor=c["sidebar"], darkcolor=c["sidebar"], anchor="w", padding=(10, 6))
    style.map("Side.TButton", background=[("active", c["raised"])])
    style.configure("SideOn.TButton", background=c["chosen"], bordercolor=c["chosen"], lightcolor=c["chosen"], darkcolor=c["chosen"], anchor="w", padding=(10, 6), font=(FONT, 10, "bold"))
    style.map("SideOn.TButton", background=[("active", c["chosen"])])
    style.configure("TEntry", padding=7)
    style.configure("TCombobox", padding=6, arrowcolor=c["text"], background=c["raised"])
    style.map("TCombobox", fieldbackground=[("readonly", c["panel"])], foreground=[("readonly", c["text"])])
    for kind in ("TCheckbutton", "TRadiobutton"):
        style.configure(kind, indicatorbackground=c["bg"], indicatorforeground=c["accent"], upperbordercolor=c["muted"], lowerbordercolor=c["muted"], indicatormargin=(0, 0, 8, 0), padding=3)
    style.map("TCheckbutton", background=[("active", c["bg"])])
    style.map("TRadiobutton", background=[("active", c["bg"])])
    style.configure("Treeview", background=c["bg"], fieldbackground=c["bg"], foreground=c["text"], borderwidth=0, rowheight=28 if layout == "compact" else 42)
    style.map("Treeview", background=[("selected", c["chosen"])], foreground=[("selected", c["text"])])
    style.configure("Treeview.Heading", background=c["sidebar"], foreground=c["muted"], relief="flat", padding=(8, 8), font=(FONT, 9, "bold"))
    style.map("Treeview.Heading", background=[("active", c["raised"])])
    style.configure("Vertical.TScrollbar", background=c["raised"], arrowcolor=c["muted"], bordercolor=c["bg"], troughcolor=c["bg"])
    style.map("Vertical.TScrollbar", background=[("active", c["chosen"])])
    return c
