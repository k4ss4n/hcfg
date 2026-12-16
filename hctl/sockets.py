"""Control-socket client - the whole truth about live runners.

The control socket (runners/<profile>.sock) is the live proof: a live
runner answers status, a refused connect means dead or stale - no pid
files, no signal archaeology. One newline-delimited JSON command per
connection, one reply line (see schemas/control-socket.md).
"""
from __future__ import annotations

import json
import socket
import time


def sock_path(ws, name):
    return ws.runners_dir / f"{name}.sock"


def request(path, obj: dict, timeout: float = 75):
    """One newline-delimited JSON command, one reply line."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(str(path))
        sock.sendall((json.dumps(obj) + "\n").encode())
        buf = b""
        while b"\n" not in buf:
            chunk = sock.recv(65536)
            if not chunk:
                break
            buf += chunk
        if not buf:
            raise OSError("control socket closed without a reply")
        return json.loads(buf.split(b"\n", 1)[0])
    finally:
        sock.close()


def status(ws, name: str):
    """The status dict if that runner answers, else None (dead or never up;
    a stale socket file lingers on disk and refuses connections)."""
    try:
        return request(sock_path(ws, name), {"cmd": "status"}, timeout=5)
    except (OSError, ValueError):
        return None


def live_runners(ws):
    """Status snapshots of every runner answering on its control socket."""
    found = []
    for path in sorted(ws.runners_dir.glob("*.sock")):
        snap = status(ws, path.stem)
        if snap is not None:
            found.append(snap)
    return found


def current_on_port(ws, port) -> dict | None:
    """Live runner whose relay serves this port (the runner a swap replaces)."""
    for snap in live_runners(ws):
        if str(snap.get("port")) == str(port):
            return snap
    return None


def port_open(port, host="127.0.0.1") -> bool:
    try:
        port = int(port)
    except (TypeError, ValueError):
        # control-socket.md allows non-numeric ports in snapshots; nothing
        # to probe there - treat as not occupying a TCP port.
        return False
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def wait_port_free(port, timeout=30) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not port_open(port):
            return True
        time.sleep(0.3)
    return False
