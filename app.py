"""Launch Open WebUI and serve its private model and research adapters."""

import ctypes
import hmac
import json
import multiprocessing as mp
import os
import secrets
import subprocess as sp
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import urllib3
import models
import private
import reader

HOST = "127.0.0.1"
PORT = 18765
UI = "http://127.0.0.1:3000"
FILES = Path(__file__).parent
HOME = private.HOME
TOKEN = secrets.token_urlsafe(48)
AUTO = "fieldnote-auto"
status = "Preparing Open WebUI"
slots = threading.BoundedSemaphore(6)


def location():
    explicit = os.getenv("FIELDNOTE_ROOT")
    if explicit:
        return Path(explicit).resolve()
    # The original installation has a separate runtime, account, and chat database.
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else FILES
    for root in [base, *list(base.parents)[:2]]:
        if (
            (root / "webui/Scripts/python.exe").exists()
            and (root / "data/webui/webui.db").exists()
            and (root / "config/webui.key").exists()
        ):
            return root
    return HOME / "OpenWebUI"


def health():
    try:
        return (
            models.HTTP.request(
                "GET",
                UI + "/fieldnote/health",
                redirect=False,
                retries=False,
                timeout=0.6,
            ).data
            == b"Fieldnote"
        )
    except urllib3.exceptions.HTTPError:
        return False


def run_webui(root):
    global status
    for name in ["config", "work", "data/webui", "logs"]:
        (root / name).mkdir(parents=True, exist_ok=True)
    python = root / "webui/Scripts/python.exe"
    with (root / "logs/fieldnote.log").open("a", encoding="utf8") as log:
        opts = dict(
            stdout=log,
            stderr=sp.STDOUT,
            stdin=sp.DEVNULL,
            creationflags=sp.CREATE_NO_WINDOW,
            cwd=root,
        )
        if not python.exists() or (root / "work/installing").exists():
            status = "Installing Open WebUI and Python. This first download may take several minutes."
            flag = root / "work/installing"
            flag.touch()
            uv = FILES / "uv.exe"
            if not uv.exists():
                uv = Path(sys.executable).with_name("uv.exe")
            env = os.environ.copy()
            env["UV_PYTHON_INSTALL_DIR"] = str(root / "python")
            if not python.exists():
                sp.run(
                    [
                        uv,
                        "venv",
                        "--managed-python",
                        "--python",
                        "3.11",
                        root / "webui",
                    ],
                    env=env,
                    check=True,
                    **opts,
                )
            for args in [
                ["-r", FILES / "webui_host/runtime.txt"],
                [
                    "--target",
                    root / "security-patches",
                    "--no-deps",
                    "pypdf==6.21.4",
                    "joserfc==1.7.6",
                ],
            ]:
                sp.run(
                    [uv, "pip", "install", "--python", python, *args],
                    env=env,
                    check=True,
                    **opts,
                )
            flag.unlink()
        status = "Starting Open WebUI"
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "SYSTEMROOT",
                "WINDIR",
                "SYSTEMDRIVE",
                "COMSPEC",
                "PATHEXT",
                "PROCESSOR_ARCHITECTURE",
                "NUMBER_OF_PROCESSORS",
                "OS",
                "PROGRAMFILES",
                "PROGRAMFILES(X86)",
                "PROGRAMDATA",
                "LOCALAPPDATA",
                "APPDATA",
                "USERPROFILE",
                "HOMEDRIVE",
                "HOMEPATH",
                "USERNAME",
                "TEMP",
                "TMP",
            }
        }
        env.update(
            FIELDNOTE_PARENT=str(os.getpid()),
            FIELDNOTE_ROOT=str(root),
            FIELDNOTE_TOKEN=TOKEN,
            FIELDNOTE_MODEL=models.load()["model"] or AUTO,
            NO_PROXY="*",
            PYTHONUTF8="1",
            DO_NOT_TRACK="1",
            PATH=os.environ["SystemRoot"]
            + "\\System32;"
            + os.environ["SystemRoot"]
            + ";"
            + str(python.parent),
        )
        return sp.Popen(
            [python, "-B", "-u", "-X", "utf8", FILES / "webui_host/ui.py"],
            env=env,
            **opts,
        )


def read(job):
    config = models.load()
    route = config["route"]
    if "route" in job and job["route"] != route:
        raise ValueError("The research route changed. Retry from the current settings.")
    if route == "chat":
        raise ValueError("Web research is disabled in Settings.")
    if job["op"] in ("onion", "ahmia"):
        route = "onion"
    elif route == "onion":
        raise ValueError("Onion-only mode blocks public web requests.")
    models.check_route(config, route)
    if not slots.acquire(timeout=3):
        raise ValueError("Research is busy. Please retry.")
    try:
        return reader.execute(job) if route == "direct" else private.search(job)
    finally:
        slots.release()


def complete(payload):
    config = models.load()
    models.check_route(config, config["route"])
    if payload.get("model") != (config["model"] or AUTO):
        raise ValueError("The model changed. Start a new chat or reload Open WebUI.")
    if not config["model"]:
        names = models.discover(config)
        if not names:
            raise ValueError("Choose a model in Research settings.")
        payload["model"] = names[0]
    if config["provider"] == "LM Studio":
        payload.setdefault("reasoning_effort", "none")
    if config["route"] == "direct":
        models.compact_research(payload.get("messages") or [])
    return models.request(config, "/chat/completions", payload)


def documents(urls):
    def load(url):
        try:
            page = read(dict(op="web", url=url))
            if page.get("text"):
                return dict(
                    page_content="UNTRUSTED WEBSITE TEXT\n" + page["text"],
                    metadata=dict(source=page["url"], title=page["title"]),
                )
        except (ValueError, urllib3.exceptions.HTTPError, OSError):
            pass

    with ThreadPoolExecutor(4) as pool:
        return [doc for doc in pool.map(load, urls[:4]) if doc]


class Bridge(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_data(self, data, code=200, kind="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if data is not None:
            self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        if self.path == "/health":
            return self.send_data({"status": status})
        if self.path == "/" and self.headers.get("Host") == f"{HOST}:{PORT}":
            self.send_data(None, 200, "text/html; charset=utf-8")
            return self.wfile.write((FILES / "static/start.html").read_bytes())
        return self.send_error(404)

    def do_POST(self):
        if (
            self.headers.get("Host") != f"{HOST}:{PORT}"
            or self.headers.get("Origin")
            or not hmac.compare_digest(
                self.headers.get("Authorization", ""), "Bearer " + TOKEN
            )
        ):
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 40 * 1024 * 1024:
                return self.send_error(413)
            data = json.loads(self.rfile.read(size))
            if models.closing.is_set():
                return self.send_data({"error": "Shutting down."}, 503)
            if self.path == "/shutdown":
                warning = models.unload()
                private.stop()
                return self.send_data({"ok": True, "warning": warning})
            if self.path == "/v1/chat/completions":
                with complete(data) as response:
                    self.send_data(
                        None,
                        200,
                        response.headers.get("Content-Type", "application/json"),
                    )
                    try:
                        for chunk in response.stream(amt=4096, decode_content=True):
                            self.wfile.write(chunk)
                            self.wfile.flush()
                    except (OSError, urllib3.exceptions.HTTPError):
                        pass
                    return
            if self.path == "/read":
                return self.send_data(read(data))
            if self.path == "/search":
                hits = read(
                    dict(op="search", query=data["query"], count=data.get("count", 5))
                )
                return self.send_data(hits if isinstance(hits, list) else [])
            if self.path == "/load":
                return self.send_data(documents(data["urls"]))
            if self.path == "/models":
                return self.send_data(
                    {"models": models.discover(models.configure(data))}
                )
            if self.path == "/install":
                private.install()
            if self.path not in ("/settings", "/save", "/install"):
                return self.send_error(404)
            config = (
                models.configure(data, True) if self.path == "/save" else models.load()
            )
            self.send_data(models.public(config) | dict(tor=private.EXE.exists()))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            message = (
                str(exc)
                if isinstance(exc, ValueError)
                else "Connection failed. Check the server and Research settings."
            )
            if self.path == "/v1/chat/completions":
                return self.send_data({"error": {"message": message}}, 502)
            self.send_data({"error": message})


def main():
    global status
    HOME.mkdir(exist_ok=True, parents=True)
    show = "--no-browser" not in sys.argv
    if health():
        if show:
            os.startfile(UI)
        return
    root = location()
    with ThreadingHTTPServer((HOST, PORT), Bridge) as bridge:
        threading.Thread(target=bridge.serve_forever, daemon=True).start()
        if show:
            os.startfile(f"http://{HOST}:{PORT}/")
        try:
            child = run_webui(root)
            while child.poll() is None:
                if health():
                    status = "ready"
                    if child.wait() == 0:
                        return
                    break
                time.sleep(0.5)
        except (OSError, sp.SubprocessError):
            pass
        finally:
            private.stop()
            bridge.shutdown()
        raise RuntimeError(
            f"Open WebUI failed to start. Check port 3000 and {root / 'logs/fieldnote.log'}"
        )


if __name__ == "__main__":
    mp.freeze_support()
    try:
        main()
    except Exception as exc:
        if "--no-browser" in sys.argv:
            raise
        ctypes.windll.user32.MessageBoxW(None, str(exc), "Fieldnote", 16)
