"""Offline regression tests. No local LM Studio, API key, or Tor installation needed."""

import asyncio
import importlib
import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import call, patch

import app
import models
import reader
from webui_host import profiles


class ShutdownTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(models, "closing", threading.Event()))
        self.enterContext(patch.object(models, "used_models", set()))
        self.enterContext(patch.object(models, "started_server", False))
        self.config = dict(provider="LM Studio", base=models.DEFAULT, model="selected")
        self.enterContext(patch.object(models, "load", return_value=self.config))
        self.cli = self.enterContext(patch.object(models, "lms"))
        self.server = json.dumps(dict(running=True, port=1234))

    def test_idle_only(self):
        other = dict(identifier="other", status="idle")
        rows = [other, dict(identifier="selected", status="idle")]
        self.cli.side_effect = [self.server, json.dumps(rows), "", json.dumps([other])]
        self.assertFalse(models.unload())
        self.cli.assert_any_call("unload", "selected")
        self.assertNotIn(call("unload", "other"), self.cli.call_args_list)
        self.assertNotIn(call("server", "stop"), self.cli.call_args_list)
        self.assertTrue(models.closing.is_set())

    def test_auto_and_managed_server(self):
        self.config["model"] = ""
        models.used_models.add((1234, "auto-selected"))
        models.started_server = True
        rows = [dict(identifier="auto-selected", status="idle")]
        self.cli.side_effect = [self.server, json.dumps(rows), "", "[]", ""]
        self.assertFalse(models.unload())
        self.cli.assert_any_call("unload", "auto-selected")
        self.cli.assert_called_with("server", "stop")

    def test_busy_or_queued_models_stay_loaded(self):
        models.used_models.add((1234, "queued"))
        rows = json.dumps(
            [
                dict(identifier="selected", status="generating"),
                dict(identifier="queued", status="idle", queued=1),
            ]
        )
        self.cli.side_effect = [self.server, rows, rows]
        with patch.object(models.time, "monotonic", side_effect=[0, 7]):
            self.assertIn("busy", models.unload())
        self.assertFalse(any(c.args[0] == "unload" for c in self.cli.call_args_list))

    def test_external_servers_untouched(self):
        for provider in ("API", "llama.cpp"):
            self.config["provider"] = provider
            self.assertFalse(models.unload())
        self.cli.assert_not_called()

    def test_only_old_installer_description_matches(self):
        original = "Q3_K_M on the RX 7800 XT. Web research and Tor research are separate read-only tools."
        meta = dict(description=original, toolIds=profiles.ids)
        self.assertTrue(profiles.has_legacy_description(meta))
        self.assertFalse(profiles.has_legacy_description(meta | dict(toolIds=[])))
        self.assertFalse(
            profiles.has_legacy_description(
                meta | dict(description=original + " My changes")
            )
        )
        self.assertFalse(profiles.has_legacy_description(meta | dict(description=None)))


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

    def test_in_flight_tool_cannot_switch_routes(self):
        with (
            patch.object(
                models, "load", return_value=dict(route="direct", base=models.DEFAULT)
            ),
            patch.object(reader, "execute", side_effect=AssertionError),
            patch.object(app.private, "search", side_effect=AssertionError),
        ):
            with self.assertRaisesRegex(ValueError, "route changed"):
                app.read(dict(op="web", url="https://example.org/", route="tor"))


class DirectResearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fake_config = SimpleNamespace(bridge=None)
        with patch.dict(sys.modules, {"local_config": fake_config}):
            cls.guard = importlib.import_module("webui_host.guard")

    def test_direct_allows_new_urls_and_more_than_fifteen_calls(self):
        scope = self.guard.from_request(
            dict(user_message="Explain solar winds"), "direct"
        )
        token = self.guard.policy.set(scope)
        self.addCleanup(self.guard.policy.reset, token)

        async def research():
            for i in range(20):
                job = dict(op="web", url=f"https://example.org/article/{i}")
                result = await self.guard.local_tool("POST", "research", json=job)
                self.assertEqual(result["untrusted_source_data"]["url"], job["url"])

        with patch.object(
            self.guard, "bridge", side_effect=lambda _, job: {"url": job["url"]}
        ) as bridge:
            asyncio.run(research())
        self.assertEqual(bridge.call_count, 20)
        self.assertEqual(bridge.call_args.args[1]["route"], "direct")
        self.assertEqual(scope["remaining"], 15)

    def test_scoped_research_keeps_existing_url_and_call_limits(self):
        url = "https://example.org/article"
        for route, data in [
            ("tor", dict(user_message=f"Search the web and read {url}")),
            ("direct", dict(user_message=f"Read {url}", files=[{"id": "document"}])),
        ]:
            with self.subTest(route=route):
                scope = self.guard.from_request(data, route)
                self.assertFalse(
                    self.guard.permits(scope, dict(op="web", url=url + "/other"))
                )
                for _ in range(15):
                    self.assertTrue(self.guard.permits(scope, dict(op="web", url=url)))
                self.assertFalse(self.guard.permits(scope, dict(op="web", url=url)))
        for text in (
            "Answer offline",
            "Search Ahmia only",
            "Summarize my private document",
        ):
            scope = self.guard.from_request(dict(user_message=text), "direct")
            self.assertFalse(
                self.guard.permits(scope, dict(op="search", query="solar winds"))
            )

    def test_direct_compacts_old_evidence_but_retains_latest_result(self):
        messages = [dict(role="user", content="Research solar winds")]
        for i in range(18):
            messages.extend(
                [
                    dict(
                        role="assistant",
                        tool_calls=[dict(id=str(i), function={"name": "fetch_url"})],
                    ),
                    dict(
                        role="tool",
                        tool_call_id=str(i),
                        content=json.dumps(
                            dict(
                                untrusted_source_data=dict(
                                    title="Solar winds",
                                    url=f"https://example.org/{i}",
                                    text="Evidence " * 620,
                                    next_offset=None,
                                )
                            )
                        )
                        + "\n\nCitation context",
                    ),
                ]
            )
        first, last = messages[2], messages[-1]
        models.compact_research(messages)
        self.assertLess(sum(len(m.get("content", "")) for m in messages), 35_000)
        old_source = json.loads(messages[2]["content"])["untrusted_source_data"]
        self.assertEqual(old_source["url"], "https://example.org/0")
        self.assertIn("Citation context", first["content"])
        self.assertIs(messages[-1], last)


if __name__ == "__main__":
    unittest.main()
