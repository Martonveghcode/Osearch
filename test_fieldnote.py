"""Offline regression tests. No local LM Studio, API key, or Tor installation needed."""

import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import app
import models
import reader


class FakeProvider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"data":[{"id":"embedding-small"},{"id":"custom-chat"}]}')

    def do_POST(self):
        self.server.body = json.loads(
            self.rfile.read(int(self.headers["Content-Length"]))
        )
        self.server.auth = self.headers.get("Authorization")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(
            b'data: {"choices":[{"delta":{"content":"Hello"}}]}\n\ndata: [DONE]\n\n'
        )


class AppTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(
            patch.object(models, "CONFIG", Path(tmp.name) / "settings.json")
        )

    def test_connections(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), FakeProvider) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                for provider in ["LM Studio", "llama.cpp", "API"]:
                    data = dict(
                        provider=provider,
                        base=f"http://127.0.0.1:{server.server_port}/v1",
                        model="my-own-id",
                        route="chat",
                        key="test-value",
                    )
                    c = models.configure(data, save=True)
                    self.assertNotIn("secret", models.public(c))
                    self.assertNotIn("test-value", models.CONFIG.read_text())
                    self.assertEqual(models.discover(c), ["custom-chat"])
                    with patch.object(models, "discover", side_effect=AssertionError):
                        with app.complete(
                            dict(model="my-own-id", messages=[], stream=True)
                        ) as response:
                            self.assertIn(b"Hello", response.read())
                    with self.assertRaises(ValueError):
                        app.read(dict(op="search", query="offline"))
                    self.assertEqual(server.auth, "Bearer test-value")
                    self.assertEqual(server.body["model"], "my-own-id")
                    self.assertEqual(
                        "reasoning_effort" in server.body, provider == "LM Studio"
                    )
                    other = models.configure(
                        data | dict(key="", base="https://example.org/v1")
                    )
                    self.assertFalse(other["secret"])
            finally:
                server.shutdown()

    def test_route_boundaries(self):
        for route in ["tor", "onion"]:
            with self.assertRaises(ValueError):
                models.check_route(dict(base="https://example.org/v1"), route)
            with (
                patch.object(app.private, "search", side_effect=ValueError("offline")),
                patch.object(reader, "execute", side_effect=AssertionError),
                patch.object(
                    models, "load", return_value=dict(route=route, base=models.DEFAULT)
                ),
            ):
                with self.assertRaisesRegex(ValueError, "offline"):
                    app.read(
                        dict(op="search" if route == "tor" else "ahmia", query="news")
                    )
        for url in [
            "file:///x",
            "http://localhost/",
            "http://127.0.0.1/",
            reader.TORPROJECT,
            "https://user@example.com/",
        ]:
            with self.assertRaises(reader.Blocked):
                reader.valid(url, False)
        with self.assertRaises(reader.Blocked):
            reader.dns_guard("socket.getaddrinfo", ["www.example.com"])
        with self.assertRaises(reader.Blocked):
            reader.valid("https://example.com/", True)
        with self.assertRaises(reader.Blocked):
            reader.execute(dict(op="search", query="test%2eonion"))

    def test_direct_does_not_start_tor(self):
        def fake(name, query):
            if name == "Mwmbl":
                raise TimeoutError
            return [
                dict(
                    title="Solar wind",
                    snippet="solar wind",
                    link="https://example.org/",
                    engine=name,
                )
            ]

        with (
            patch.object(reader, "engine", fake),
            patch.object(app.private, "start", side_effect=AssertionError),
        ):
            hits = app.read(dict(op="search", query="solar wind"))
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["title"], "Solar wind")

    def test_no_private_destinations(self):
        with patch.object(
            reader.socket,
            "getaddrinfo",
            return_value=[(0, 0, 0, "", ("10.0.0.1", 443))],
        ):
            with self.assertRaises(reader.Blocked):
                reader.request("https://example.org/")


if __name__ == "__main__":
    unittest.main()
