"""Fieldnote browser shell and streaming loopback API."""

import ctypes
import json
import multiprocessing as mp
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import models
import private
import reader
import urllib3

HOST = "127.0.0.1"
PORT = 18768
ORIGIN = f"http://{HOST}:{PORT}"
STATIC = Path(__file__).parent / "static"
FILES = {
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
    "/mark.svg": ("mark.svg", "image/svg+xml"),
}


def run(data, emit):
    c = models.load()
    if any(data.get(k, c[k]) != c[k] for k in ("base", "provider")):
        raise ValueError(
            "The model connection changed in another tab. Reload before sending."
        )
    route = data["route"]
    models.check_route(c, route)
    query = data["query"].strip()
    if not query or len(query) > (12000 if route == "chat" else 1500):
        raise ValueError("Enter a shorter question.")
    hits = []
    if route == "direct":
        emit({"status": "Searching the web"})
        hits = reader.lookup(query, False, emit)
    elif route != "chat":
        hits = private.search(query, route == "onion", emit)
    if hits:
        emit({"read": [i for i, h in enumerate(hits) if h.get("text")]})
    models.answer(c, query, hits, data.get("history", []), emit)
    emit({"done": True})


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def headers_for(self, mime):
        self.send_response(200)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'none'",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()

    def emit(self, data):
        self.wfile.write((json.dumps(data) + "\n").encode())
        self.wfile.flush()

    def do_GET(self):
        if self.headers.get("Host") != f"{HOST}:{PORT}":
            return self.send_error(403)
        if self.path == "/health":
            self.headers_for("text/plain")
            return self.wfile.write(b"Fieldnote")
        if self.path not in FILES:
            return self.send_error(404)
        name, mime = FILES[self.path]
        self.headers_for(mime)
        self.wfile.write((STATIC / name).read_bytes())

    def do_POST(self):
        if (
            self.headers.get("Host") != f"{HOST}:{PORT}"
            or self.headers.get("Origin") != ORIGIN
            or self.headers.get("Content-Type") != "application/json"
        ):
            return self.send_error(403)
        self.headers_for(
            "application/x-ndjson" if self.path == "/ask" else "application/json"
        )
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not 0 < n <= 100000:
                raise ValueError("Message is too long.")
            data = json.loads(self.rfile.read(n))
            if self.path == "/ask":
                return run(data, self.emit)
            if self.path == "/models":
                return self.emit({"models": models.discover(models.configure(data))})
            if self.path == "/quit":
                self.emit({"ok": True})
                return threading.Thread(target=self.server.shutdown).start()
            if self.path == "/install":
                private.install()
            if self.path not in ("/settings", "/save", "/install"):
                raise ValueError("Unknown action.")
            c = models.configure(data, True) if self.path == "/save" else models.load()
            self.emit(models.public(c) | dict(tor=private.EXE.exists()))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (ValueError, reader.Blocked) as exc:
            self.emit({"error": str(exc)})
        except urllib3.exceptions.HTTPError:
            self.emit(
                {
                    "error": "Connection failed. Check the server and base URL in Settings."
                }
            )
        except Exception as exc:
            self.emit(
                {"error": f"{type(exc).__name__}. Check your settings and try again."}
            )


def main():
    private.HOME.mkdir(exist_ok=True, parents=True)
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        if (
            urllib3.PoolManager()
            .request(
                "GET", ORIGIN + "/health", timeout=2, retries=False, redirect=False
            )
            .data
            != b"Fieldnote"
        ):
            raise RuntimeError(f"Another application is using port {PORT}.")
        if "--no-browser" not in sys.argv:
            os.startfile(ORIGIN)
        return
    try:
        if "--no-browser" not in sys.argv:
            os.startfile(ORIGIN)
        server.serve_forever()
    finally:
        server.server_close()
        private.stop()


if __name__ == "__main__":
    mp.freeze_support()
    try:
        main()
    except Exception as exc:
        if "--no-browser" in sys.argv:
            raise
        ctypes.windll.user32.MessageBoxW(None, str(exc), "Fieldnote", 16)
