"""Settings shared with the single running launcher instance."""

import os
import json
import secrets
import threading
from pathlib import Path
import psutil
import requests

ROOT = Path(os.environ["FIELDNOTE_ROOT"])
MODEL = os.environ["FIELDNOTE_MODEL"]
TOKEN = os.environ.pop("FIELDNOTE_TOKEN")
UI = "http://127.0.0.1:3000"
API = "http://127.0.0.1:1234/v1"
BRIDGE = "http://127.0.0.1:18765"
STOP = threading.Event()
parent = psutil.Process(int(os.environ["FIELDNOTE_PARENT"]))


def parent_alive():
    return parent.is_running()


def key(name):
    path = ROOT / "config" / name
    if not path.exists():
        with path.open("x") as out:
            out.write(secrets.token_urlsafe(48))
    return path.read_text().strip()


def bridge(action, data, timeout=(3, 150)):
    with requests.Session() as session:
        session.trust_env = False
        response = session.post(
            BRIDGE + "/" + action,
            headers={"Authorization": "Bearer " + TOKEN},
            json=data,
            timeout=timeout,
            allow_redirects=False,
        )
        response.raise_for_status()
        return response.json()
