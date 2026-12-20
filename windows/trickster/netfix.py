"""Try IPv4 addresses before IPv6 ones.

Python tries each address of a host one after another and waits the whole
timeout on each. On a PC whose IPv6 is switched on but doesn't actually work,
every cloud request (sign in, pull profiles, updates) then sits silent for up
to 30 seconds before falling back to IPv4. Putting IPv4 first avoids that wait
and changes nothing on PCs where both work.
"""
from __future__ import annotations

import socket

_original = socket.getaddrinfo


def _ipv4_first(*args, **kwargs):
    found = _original(*args, **kwargs)
    return sorted(found, key=lambda a: 0 if a[0] == socket.AF_INET else 1)


def install() -> None:
    if socket.getaddrinfo is not _ipv4_first:
        socket.getaddrinfo = _ipv4_first
