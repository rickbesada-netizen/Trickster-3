"""Gives each open profile its own taskbar button with its NO. on it.

Windows groups taskbar buttons by a window's AppUserModelID. Every Firefox
window shares Firefox's, so all profiles stacked under one Firefox button.
Here each profile's Firefox windows get their own ID ("Trickster3.Profile.<id>"),
which splits them into separate buttons, and an icon showing the profile's NO.
in the same colour as its badge in the list (as Trickster 2 does).

Windows only, plain ctypes (no extra packages). Anything that fails is skipped:
the profile still opens, it just shares Firefox's button.
"""
from __future__ import annotations

import colorsys
import os
import struct
import tempfile
import threading
import time
import uuid

_WIN = os.name == "nt"

# 5x7 pixel digits, drawn at double size.
_DIGITS = {
    "0": ["01110", "10001", "10011", "10101", "11001", "10001", "01110"],
    "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    "2": ["01110", "10001", "00001", "00010", "00100", "01000", "11111"],
    "3": ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
    "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    "5": ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
    "6": ["00110", "01000", "10000", "11110", "10001", "10001", "01110"],
    "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    "9": ["01110", "10001", "10001", "01111", "00001", "00010", "01100"],
}


def colour(profile_id: str) -> tuple[int, int, int]:
    """The same colour the list uses for this profile's NO. badge (app.js colour())."""
    n = 0
    for ch in profile_id:
        n = (n * 31 + ord(ch)) & 0xFFFFFFFF
    n = ((n ^ (n >> 15)) * 2654435761) & 0xFFFFFFFF
    r, g, b = colorsys.hls_to_rgb((n % 360) / 360, 0.62, 0.26)
    return int(r * 255), int(g * 255), int(b * 255)


def icon_bytes(number: int, rgb: tuple[int, int, int]) -> bytes:
    """A 32x32 .ico: rounded square in the profile's colour with its NO. in dark text."""
    size, text = 32, str(number)[-3:]
    scale = 2 if len(text) <= 2 else 1
    cw, gap = 5 * scale, scale
    width = len(text) * cw + (len(text) - 1) * gap
    x0, y0 = (size - width) // 2, (size - 7 * scale) // 2
    ink = set()
    for i, ch in enumerate(text):
        for row, bits in enumerate(_DIGITS[ch]):
            for col, bit in enumerate(bits):
                if bit == "1":
                    for dy in range(scale):
                        for dx in range(scale):
                            ink.add((x0 + i * (cw + gap) + col * scale + dx, y0 + row * scale + dy))
    radius = 7
    pixels = bytearray()
    for y in range(size - 1, -1, -1):          # .ico bitmaps go bottom-up
        for x in range(size):
            cx = min(max(x, radius), size - 1 - radius)
            cy = min(max(y, radius), size - 1 - radius)
            inside = (x - cx) ** 2 + (y - cy) ** 2 <= radius * radius
            if not inside:
                pixels += b"\0\0\0\0"
            elif (x, y) in ink:
                pixels += bytes((0x12, 0x15, 0x0a, 255))          # dark text (BGRA)
            else:
                pixels += bytes((rgb[2], rgb[1], rgb[0], 255))
    mask = bytes(size * 4 * size // 32)                         # AND mask (unused with alpha)
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, len(pixels) + len(mask), 0, 0, 0, 0)
    image = header + bytes(pixels) + mask
    return struct.pack("<HHH", 0, 1, 1) + struct.pack("<BBBBHHII", size, size, 0, 0, 1, 32, len(image), 22) + image


if _WIN:
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    _ole32 = ctypes.WinDLL("ole32")

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    _kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    _kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _user32.EnumWindows.argtypes = [_EnumProc, wintypes.LPARAM]
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
    _user32.GetWindow.restype = wintypes.HWND
    _user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    _user32.LoadImageW.restype = wintypes.HANDLE
    _user32.SendMessageW.argtypes = [wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM]
    _shell32.SHGetPropertyStoreForWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    _shell32.SHGetPropertyStoreForWindow.restype = ctypes.c_long


def _descendants(root: int) -> set[int]:
    snap = _kernel32.CreateToolhelp32Snapshot(0x2, 0)
    parents: dict[int, int] = {}
    entry = _PROCESSENTRY32W()
    entry.dwSize = ctypes.sizeof(entry)
    ok = _kernel32.Process32FirstW(snap, ctypes.byref(entry))
    while ok:
        parents[entry.th32ProcessID] = entry.th32ParentProcessID
        ok = _kernel32.Process32NextW(snap, ctypes.byref(entry))
    _kernel32.CloseHandle(snap)
    tree, grew = {root}, True
    while grew:
        grew = False
        for pid, parent in parents.items():
            if parent in tree and pid not in tree:
                tree.add(pid)
                grew = True
    return tree


def _firefox_windows(pids: set[int]) -> list[int]:
    found: list[int] = []

    def visit(hwnd, _):
        name = ctypes.create_unicode_buffer(64)
        _user32.GetClassNameW(hwnd, name, 64)
        if name.value == "MozillaWindowClass" and _user32.IsWindowVisible(hwnd) and not _user32.GetWindow(hwnd, 4):  # GW_OWNER
            pid = wintypes.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in pids:
                found.append(hwnd)
        return True

    _user32.EnumWindows(_EnumProc(visit), 0)
    return found


def _set_app_id(hwnd: int, app_id: str) -> None:
    """Window's AppUserModelID (own taskbar button) and no relaunch info, so its own icon shows."""
    iid = ctypes.create_string_buffer(uuid.UUID("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99").bytes_le, 16)
    store = ctypes.c_void_p()
    if _shell32.SHGetPropertyStoreForWindow(hwnd, iid, ctypes.byref(store)) != 0 or not store.value:
        return
    vtbl = ctypes.cast(store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    set_value = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(vtbl[6])
    commit = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtbl[7])
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
    fmt = uuid.UUID("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3").bytes_le
    try:
        for pid_index, value in ((5, app_id), (2, None), (3, None), (4, None)):   # ID, relaunch command/icon/name
            key = ctypes.create_string_buffer(fmt + pid_index.to_bytes(4, "little"), 20)
            pv = ctypes.create_string_buffer(24)
            keep = None
            if value is not None:
                keep = ctypes.create_unicode_buffer(value)
                pv[0:2] = (31).to_bytes(2, "little")                             # VT_LPWSTR
                pv[8:16] = ctypes.addressof(keep).to_bytes(8, "little")
            set_value(store, ctypes.addressof(key), ctypes.addressof(pv))
        commit(store)
    finally:
        release(store)


_icons: dict[tuple, tuple[int, int]] = {}


def _icon(number: int, rgb: tuple[int, int, int]) -> tuple[int, int]:
    key = (number, rgb)
    if key not in _icons:
        handle = tempfile.NamedTemporaryFile(suffix=".ico", delete=False)
        try:
            handle.write(icon_bytes(number, rgb))
            handle.close()
            big = _user32.LoadImageW(None, handle.name, 1, 32, 32, 0x10)   # IMAGE_ICON, LR_LOADFROMFILE
            small = _user32.LoadImageW(None, handle.name, 1, 16, 16, 0x10)
            _icons[key] = (big, small)
        finally:
            try:
                os.unlink(handle.name)
            except OSError:
                pass
    return _icons[key]


def follow(process, profile_id: str, number: int) -> None:
    """While this profile's Firefox runs, keep its windows on their own numbered taskbar button."""
    if not _WIN or process is None or not number:
        return

    def work():
        _ole32.CoInitialize(None)
        try:
            done: set[int] = set()
            rgb = colour(profile_id)
            big, small = _icon(number, rgb)
            tick = 0
            while process.poll() is None:
                for hwnd in _firefox_windows(_descendants(process.pid)):
                    if hwnd not in done:
                        try:
                            _set_app_id(hwnd, f"Trickster3.Profile.{profile_id}")
                        except Exception:
                            pass
                        done.add(hwnd)
                    # Firefox sets its own icon again now and then, so keep putting ours back.
                    _user32.SendMessageW(hwnd, 0x0080, 1, big)     # WM_SETICON, ICON_BIG
                    _user32.SendMessageW(hwnd, 0x0080, 0, small)   # ICON_SMALL
                done = {h for h in done if _user32.IsWindow(h)}
                tick += 1
                time.sleep(1 if tick < 20 else 3)
        except Exception:
            pass
        finally:
            _ole32.CoUninitialize()

    threading.Thread(target=work, name="taskbar", daemon=True).start()
