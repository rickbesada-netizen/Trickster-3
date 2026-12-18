"""A tiny local proxy that logs in to the real proxy for Firefox.

Firefox can't be given a proxy's username and password up front: it asks for
them in a pop-up the first time it connects. Before, Trickster opened such
profiles under WebDriver and tried to fill that pop-up in with an add-on, but
Firefox asked before the add-on was ready and WebDriver aborted the launch.

Instead (the same approach Trickster 2 uses), Firefox is pointed at a proxy on
this computer that needs no login. That relay adds the Proxy-Authorization
header and forwards everything to the real proxy. Firefox never sees a login
prompt, and the profile opens as normal Firefox - no WebDriver at all.
Only HTTP(S) upstream proxies are relayed; traffic inside HTTPS tunnels is
passed through untouched (never decrypted or inspected).
"""
from __future__ import annotations

import base64
import socket
import threading


def _pipe(src: socket.socket, dst: socket.socket) -> None:
    try:
        while True:
            data = src.recv(65536)
            if not data:
                break
            dst.sendall(data)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def _read_head(sock: socket.socket) -> bytes:
    buf = b""
    while b"\r\n\r\n" not in buf and len(buf) < 65536:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf += chunk
    return buf


def _handle(client: socket.socket, host: str, port: int, auth: str) -> None:
    upstream = None
    try:
        request = _read_head(client)
        if not request:
            return
        head, _, rest = request.partition(b"\r\n\r\n")
        lines = [l for l in head.split(b"\r\n") if not l.lower().startswith(b"proxy-authorization:")]
        lines.insert(1, f"Proxy-Authorization: {auth}".encode())
        upstream = socket.create_connection((host, port), timeout=20)
        upstream.settimeout(None)
        upstream.sendall(b"\r\n".join(lines) + b"\r\n\r\n" + rest)
        t = threading.Thread(target=_pipe, args=(upstream, client), daemon=True)
        t.start()
        _pipe(client, upstream)
        t.join()
    except OSError:
        try:
            client.sendall(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n")
        except OSError:
            pass
    finally:
        for s in (client, upstream):
            try:
                if s:
                    s.close()
            except OSError:
                pass


class Relay:
    """Serves on 127.0.0.1:<port> until stop() is called."""

    def __init__(self, host: str, port: int, username: str, password: str) -> None:
        self.auth = "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()
        self.upstream = (host, int(port))
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(256)
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self._serve, name="proxy-relay", daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                client, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=_handle, args=(client, *self.upstream, self.auth), daemon=True).start()

    def stop(self) -> None:
        try:
            self.server.close()
        except OSError:
            pass


def can_relay(proxy: dict) -> bool:
    return str(proxy.get("type", "http")).lower() in ("http", "https", "ssl")
