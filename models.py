"""OpenAI-compatible connections. Never expose the saved credential to the browser."""

import base64
import json
import re
import subprocess as sp
import threading
import urllib.parse as u
from pathlib import Path

import certifi
import urllib3
import win32crypt
from private import HOME

DEFAULT = "http://127.0.0.1:1234/v1"
CONFIG = HOME / "settings.json"
LOCAL = ("127.0.0.1", "localhost", "::1")
HTTP = urllib3.PoolManager(ca_certs=certifi.where())
lock = threading.Lock()


def load():
    if CONFIG.exists():
        return json.loads(CONFIG.read_text(encoding="utf8"))
    return dict(provider="LM Studio", base=DEFAULT, model="", route="direct", secret="")


def public(config):
    return {k: v for k, v in config.items() if k != "secret"} | {
        "hasKey": bool(config.get("secret"))
    }


def check_route(config, route):
    if route not in ("direct", "tor", "onion", "chat"):
        raise ValueError("Unknown mode.")
    if route in ("tor", "onion") and u.urlsplit(config["base"]).hostname not in LOCAL:
        raise ValueError("Choose a local model for Tor or Onion searches.")


def configure(data, save=False):
    with lock:
        old = load()
        base = data["base"].strip().rstrip("/")
        parsed = u.urlsplit(base)
        if (
            not parsed.hostname
            or parsed.scheme not in ("https", "http")
            or parsed.username is not None
            or parsed.query
            or parsed.fragment
            or re.search(r"[\s\\]", base)
        ):
            raise ValueError(
                "Enter an API base URL without credentials or query parameters."
            )
        if parsed.scheme == "http" and parsed.hostname not in LOCAL:
            raise ValueError("Use HTTPS for remote endpoints.")
        provider = data["provider"]
        if re.search(r"\s", data["model"].strip()) or data["model"].strip().startswith(
            "agent:"
        ):
            raise ValueError("Use the model ID from your provider without spaces.")
        if provider not in ("LM Studio", "llama.cpp", "API"):
            raise ValueError("Choose a provider.")
        c = dict(
            provider=provider,
            base=base,
            model=data["model"].strip(),
            route=data["route"],
            secret="",
        )
        check_route(c, c["route"])
        if data.get("key"):
            blob = win32crypt.CryptProtectData(
                data["key"].strip().encode(), "Fieldnote", None, None, None, 1
            )
            c["secret"] = base64.b64encode(blob).decode()
        elif (
            not data.get("clear")
            and base == old["base"]
            and provider == old["provider"]
        ):
            c["secret"] = old["secret"]
        if save:
            temp = CONFIG.with_suffix(".tmp")
            temp.write_text(json.dumps(c), encoding="utf8")
            temp.replace(CONFIG)
        return c


def request(c, path, payload=None):
    headers = {"Content-Type": "application/json"}
    if c["secret"]:
        key = win32crypt.CryptUnprotectData(
            base64.b64decode(c["secret"]), None, None, None, 1
        )[1]
        headers["Authorization"] = "Bearer " + key.decode()

    def send():
        return HTTP.request(
            "POST" if payload else "GET",
            c["base"] + path,
            headers=headers,
            json=payload,
            redirect=False,
            retries=False,
            preload_content=False,
            timeout=urllib3.Timeout(connect=6, read=200 if payload else 12),
        )

    try:
        r = send()
    except urllib3.exceptions.NewConnectionError:
        lms = Path.home() / ".lmstudio/bin/lms.exe"
        if c["provider"] != "LM Studio" or c["base"] != DEFAULT or not lms.exists():
            raise
        sp.run(
            [lms, "server", "start", "--bind", "127.0.0.1", "--port", "1234"],
            stdin=sp.DEVNULL,
            stdout=sp.DEVNULL,
            stderr=sp.DEVNULL,
            creationflags=sp.CREATE_NO_WINDOW,
            timeout=60,
        )
        r = send()
    if r.status in (400, 422) and payload and "reasoning_effort" in payload:
        r.close()
        del payload["reasoning_effort"]
        r = send()
    if r.status != 200:
        r.close()
        raise ValueError(
            f"Model server returned HTTP {r.status}. Check the base URL, key, model ID and context length."
        )
    return r


def discover(c):
    with request(c, "/models") as response:
        models = json.loads(response.read(2_000_000))["data"]
    return [m["id"] for m in models if "id" in m and "embedding" not in m["id"].lower()]
