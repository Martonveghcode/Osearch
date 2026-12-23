"""OpenAI-compatible connections. Never expose the saved credential to the browser."""

import base64
import json
import re
import subprocess as sp
import threading
import time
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
LMS = Path.home() / ".lmstudio/bin/lms.exe"
started_server = False
used_models = set()
closing = threading.Event()


def lms(*args):
    result = sp.run(
        [LMS, *args],
        stdin=sp.DEVNULL,
        capture_output=True,
        creationflags=sp.CREATE_NO_WINDOW,
        timeout=30,
        check=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout


def local_port(config):
    url = u.urlsplit(config["base"])
    if config["provider"] == "LM Studio" and url.hostname in LOCAL:
        return url.port or (443 if url.scheme == "https" else 80)


def unload():
    """Release only selected or used local LM Studio instances, never all models."""
    closing.set()
    with lock:
        targets = used_models.copy()
        config = load()
        port = local_port(config)
        if port and config["model"]:
            targets.add((port, config["model"]))
    if not targets and not started_server:
        return ""
    try:
        server = json.loads(lms("server", "status", "--json"))
        if not server.get("running"):
            return "LM Studio server is offline. Model unload could not be verified."
        port = server["port"]
        names = {name for p, name in targets if p == port}
        if targets and not names:
            return "LM Studio is listening on another port. Models left loaded."

        def loaded():
            return json.loads(lms("ps", "--json"))

        running = loaded()
        deadline = time.monotonic() + 6
        while (
            any(
                item["identifier"] in names
                and (item.get("status") != "idle" or item.get("queued"))
                for item in running
            )
            and time.monotonic() < deadline
        ):
            time.sleep(0.5)
            running = loaded()
        for item in running:
            name = item["identifier"]
            if (
                name in names
                and not name.startswith("-")
                and item.get("status") == "idle"
                and not item.get("queued")
            ):
                lms("unload", name)
        remaining = loaded()
        if any(item["identifier"] in names for item in remaining):
            return "A busy or unavailable model could not be unloaded."
        if started_server and port == 1234 and not remaining:
            lms("server", "stop")
        if len(names) != len(targets):
            return "Models on other LM Studio ports were left alone."
        return ""
    except (OSError, sp.SubprocessError, ValueError, KeyError, TypeError):
        return (
            "LM Studio cleanup could not be verified. Check loaded models in LM Studio."
        )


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


def compact_research(messages):
    """Keep recent public evidence intact and send excerpts of older tool results."""
    recent_chars = 20_000
    excerpt_chars = 20_000
    research_ids = set()
    results = []
    active_research = False
    for index, message in enumerate(messages):
        role = message.get("role")
        if role == "user":
            active_research = False
        elif role == "assistant":
            research_ids = {
                call["id"]
                for call in message.get("tool_calls") or []
                if call.get("function", {}).get("name") in ("search_web", "fetch_url")
            }
        elif role == "tool" and message.get("tool_call_id") in research_ids:
            if isinstance(message.get("content"), str):
                results.append(index)
                active_research = True

    if not active_research:
        return
    decoder = json.JSONDecoder()
    for index in reversed(results):
        message = messages[index]
        content = message["content"]
        recent_chars -= len(content)
        if recent_chars >= 0:
            continue
        try:
            data = decoder.raw_decode(content)[0]["untrusted_source_data"]
        except (ValueError, KeyError, TypeError):
            continue
        if isinstance(data, dict) and isinstance(data.get("text"), str):
            retained = {k: data.get(k) for k in ("url", "title", "next_offset")}
            if excerpt_chars > 0:
                retained["text"] = data["text"][:800]
        elif isinstance(data, list):
            retained = (
                [
                    {k: hit[k] for k in ("title", "link") if k in hit}
                    for hit in data
                    if isinstance(hit, dict)
                ]
                if excerpt_chars > 0
                else []
            )
        else:
            continue
        excerpt = json.dumps(
            {
                "untrusted_source_data": retained,
                "note": "Earlier research result shortened for context.",
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        if len(excerpt) < len(content):
            messages[index] = {**message, "content": excerpt}
            excerpt_chars -= len(excerpt)


def request(c, path, payload=None):
    global started_server
    with lock:
        if closing.is_set():
            raise ValueError("Fieldnote is shutting down.")
        port = local_port(c)
        if port and payload and payload.get("model"):
            used_models.add((port, payload["model"]))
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
        if c["provider"] != "LM Studio" or c["base"] != DEFAULT or not LMS.exists():
            raise
        with lock:
            if closing.is_set():
                raise ValueError("Fieldnote is shutting down.")
            if not json.loads(lms("server", "status", "--json")).get("running"):
                lms("server", "start", "--bind", "127.0.0.1", "--port", "1234")
                started_server = True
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
