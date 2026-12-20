"""Start Tor only for private searches. Isolate all retrieval in a child process."""

import hashlib
import multiprocessing as mp
import os
import socket
import subprocess as sp
import tarfile
import threading
import time
from pathlib import Path

import certifi
import reader
import urllib3

HOME = Path(os.environ["LOCALAPPDATA"]) / "Fieldnote"
VERSION = "16.0.4"
ARCHIVE = f"tor-expert-bundle-windows-x86_64-{VERSION}.tar.gz"
SHA256 = "a604c095282582fb7a466a47c945715f0ea148cbe8bbfe71a070970c702dbbd9"
ROOT = HOME / VERSION
EXE = ROOT / "tor/tor.exe"
lock = threading.Lock()
client = None


def install():
    with lock:
        if EXE.exists():
            return
        ROOT.mkdir(parents=True, exist_ok=True)
        path = ROOT / ARCHIVE
        try:
            if not path.exists():
                for host in (
                    "dist.torproject.org",
                    "archive.torproject.org/tor-package-archive",
                ):
                    url = f"https://{host}/torbrowser/{VERSION}/{ARCHIVE}"
                    with urllib3.PoolManager(ca_certs=certifi.where()).request(
                        "GET", url, timeout=45, preload_content=False
                    ) as response:
                        if response.status == 200:
                            path.write_bytes(response.read(40000000))
                            break
            if hashlib.sha256(path.read_bytes()).hexdigest() != SHA256:
                raise ValueError("Tor download did not match the pinned release.")
            with tarfile.open(path) as archive:
                for name in ["data/geoip", "data/geoip6", "tor/tor.exe"]:
                    archive.extract(name, ROOT, filter="data")
        finally:
            path.unlink(missing_ok=True)


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def stop():
    global client
    if client and client.poll() is None:
        client.terminate()
        client.wait(timeout=5)
    client = None


def start():
    global client, ports
    with lock:
        if client and client.poll() is None:
            return ports
        if not EXE.exists():
            raise ValueError("Set up Tor in Settings first.")
        ports = (port(), port())
        config = ROOT / "torrc"
        config.write_text(
            f'''DataDirectory "{(ROOT / "state").as_posix()}"
GeoIPFile "{(ROOT / "data/geoip").as_posix()}"
GeoIPv6File "{(ROOT / "data/geoip6").as_posix()}"
SocksPort 127.0.0.1:{ports[0]} NoOnionTraffic IsolateSOCKSAuth
SocksPort 127.0.0.1:{ports[1]} OnionTrafficOnly IsolateSOCKSAuth
ClientRejectInternalAddresses 1
SocksPolicy accept 127.0.0.1
SocksPolicy reject *
SafeSocks 1
SafeLogging 1
ClientOnly 1
AvoidDiskWrites 1
Log notice stdout
''',
            encoding="utf8",
        )
        ready = threading.Event()
        client = sp.Popen(
            [EXE, "-f", config, "--__OwningControllerProcess", str(os.getpid())],
            cwd=ROOT,
            creationflags=sp.CREATE_NO_WINDOW,
            stdin=sp.DEVNULL,
            stdout=sp.PIPE,
            stderr=sp.STDOUT,
        )

        def drain(proc):
            for line in proc.stdout:
                if b"Bootstrapped 100%" in line:
                    ready.set()
            ready.set()

        threading.Thread(target=drain, args=(client,), daemon=True).start()
        if not ready.wait(75) or client.poll() is not None:
            stop()
            raise ValueError("Tor did not connect. No direct fallback.")
        return ports


def search(query, onion, emit):
    emit({"status": "Connecting to Tor"})
    socks = start()
    emit({"status": "Searching Ahmia" if onion else "Searching through Tor"})
    recv, send = mp.Pipe(False)
    worker = mp.Process(
        target=reader.isolated, args=(send, socks, query, onion), daemon=True
    )
    worker.start()
    send.close()
    try:
        until = time.monotonic() + (100 if onion else 42)
        while recv.poll(max(0, until - time.monotonic())):
            msg = recv.recv()
            if "done" in msg:
                return msg["done"]
            if "error" in msg:
                raise ValueError(msg["error"] + " No direct fallback.")
            emit(msg)
        raise ValueError("Tor timed out. No direct fallback.")
    finally:
        recv.close()
        if worker.is_alive():
            worker.terminate()
        worker.join(3)
