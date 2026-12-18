import socket
import threading
import unittest

from trickster.proxy_relay import Relay, can_relay


class ProxyRelayTests(unittest.TestCase):
    def test_adds_login_and_passes_the_tunnel_through(self):
        seen = {}
        upstream = socket.socket()
        upstream.bind(("127.0.0.1", 0))
        upstream.listen(1)

        def serve():
            conn, _ = upstream.accept()
            data = b""
            while b"\r\n\r\n" not in data:
                data += conn.recv(4096)
            seen["request"] = data
            conn.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            conn.sendall(b"echo:" + conn.recv(100))
            conn.close()

        threading.Thread(target=serve, daemon=True).start()
        relay = Relay("127.0.0.1", upstream.getsockname()[1], "user", "pass")
        try:
            client = socket.create_connection(("127.0.0.1", relay.port), timeout=5)
            client.sendall(b"CONNECT example.com:443 HTTP/1.1\r\nHost: example.com:443\r\n\r\n")
            self.assertIn(b"200", client.recv(100))
            client.sendall(b"hi")
            self.assertEqual(client.recv(100), b"echo:hi")
            self.assertIn(b"Proxy-Authorization: Basic dXNlcjpwYXNz", seen["request"])
        finally:
            relay.stop()
            upstream.close()

    def test_only_http_proxies_are_relayed(self):
        self.assertTrue(can_relay({"type": "http"}))
        self.assertFalse(can_relay({"type": "socks5"}))


if __name__ == "__main__":
    unittest.main()
