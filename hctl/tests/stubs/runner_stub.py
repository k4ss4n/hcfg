#!/usr/bin/env python3
"""Minimal honest implementer of schemas/control-socket.md.

These tests prove hctl honours the CONTRACT, not hprofile internals: the
real generated runners belong to hprofile and are not imported or
generated here - this stub is written only against the documented socket
contract:

- binds runners/<name>.sock (takes over a stale socket); state=starting
- starts a fake container through the PATH `podman` stub (<name>-<hex>)
- binds TCP 127.0.0.1:<port> as the relay stand-in, so wait_port_free and
  port-squat tests exercise real port semantics
- "health" = one successful `podman exec <container> true`
- per-profile behaviour files next to this file (written by the fixtures):
    <name>.crash   container exits at once        (crash -> rollback)
    <name>.slow    health delayed by N seconds    (slow model load)
    <name>.stuck   socket answers, never leaves starting
- status/stop per contract: stop is answered BEFORE teardown, then the
  socket is unlinked (socket gone = fully down, port free)
- --dry-run prints the podman command and exits 0 (preflight gate)
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve()
NAME = HERE.stem[: -len("_runner")]
RUNNERS = HERE.parent
WS = RUNNERS.parent
SOCK = RUNNERS / f"{NAME}.sock"

_lock = threading.Lock()
STATE = {"state": "starting", "exit_code": None}
PORT = 8731


def set_state(state, exit_code=None):
    with _lock:
        STATE["state"] = state
        if exit_code is not None:
            STATE["exit_code"] = exit_code


def snapshot():
    with _lock:
        return {"profile": NAME, "state": STATE["state"],
                "port": int(PORT) if str(PORT).isdigit() else str(PORT),
                "container": CONTAINER,
                "exit_code": STATE["exit_code"]}


def profile_port() -> int:
    try:
        prof = json.loads((WS / "profiles" / f"{NAME}.json").read_text())
    except (OSError, json.JSONDecodeError):
        return PORT
    for entry in prof.get("options") or []:
        if isinstance(entry, dict) and entry.get("key") == "port":
            try:
                return int(str(entry.get("value")))
            except (TypeError, ValueError):
                pass
    return PORT


def podman_env():
    env = dict(os.environ, FAKEPOD_STATE=str(RUNNERS / "fakepod"))
    if (RUNNERS / f"{NAME}.crash").is_file():
        env["FAKEPOD_CRASH"] = f"stub-{NAME}"
    slow = RUNNERS / f"{NAME}.slow"
    if slow.is_file():
        env["FAKEPOD_SLOW"] = f"stub-{NAME}"
        env["FAKEPOD_SLOW_DELAY"] = slow.read_text().strip() or "8"
    return env


CONTAINER = f"stub-{NAME}-{uuid.uuid4().hex[:6]}"
ENV = podman_env()


def health_loop(container):
    if (RUNNERS / f"{NAME}.stuck").is_file():
        while container.poll() is None:
            time.sleep(0.5)
        set_state("failed", container.returncode)
        return
    while True:
        with _lock:
            if STATE["state"] != "starting":
                return
        if container.poll() is not None:
            set_state("failed", container.returncode)
            print(f"container exited early (rc {container.returncode})", flush=True)
            return
        try:
            # `-i` before the name: mirrors how the real generated runner
            # calls exec (and how tests/fakebin/podman locates the name)
            r = subprocess.run(["podman", "exec", "-i", container_name, "true"],
                               input=b"GET /health HTTP/1.0\r\n\r\n",
                               env=ENV, capture_output=True, timeout=2)
            if r.returncode == 0:
                set_state("ready")
                print("ready (health ok through relay)", flush=True)
                return
        except subprocess.TimeoutExpired:
            pass  # slow load: this probe timed out, retry
        time.sleep(0.5)


def watch_loop(container):
    while container.poll() is None:
        with _lock:
            if STATE["state"] not in ("starting", "ready"):
                return
        time.sleep(0.3)
    code = container.returncode
    with _lock:
        if STATE["state"] in ("starting", "ready"):
            STATE["state"] = "failed" if STATE["state"] == "starting" else "stopped"
            STATE["exit_code"] = code
    print(f"container gone (rc {code}), state={STATE['state']}", flush=True)


def serve(srv, container, relay):
    while True:
        try:
            conn, _ = srv.accept()
        except OSError:
            return
        cmd = None
        try:
            buf = b""
            while b"\n" not in buf:
                chunk = conn.recv(4096)
                if not chunk:
                    break
                buf += chunk
            cmd = json.loads(buf.split(b"\n", 1)[0] or b"{}").get("cmd")
            if cmd == "status":
                conn.sendall((json.dumps(snapshot()) + "\n").encode())
            elif cmd == "stop":
                reply = snapshot()
                reply["state"], reply["ok"] = "stopped", True
                conn.sendall((json.dumps(reply) + "\n").encode())
            else:
                conn.sendall((json.dumps({"error": f"unknown cmd {cmd!r}"}) + "\n").encode())
        except (OSError, ValueError):
            pass
        finally:
            conn.close()
        if cmd == "stop":
            # answered first, then full teardown, then unlink: socket gone
            # is the proof the relay released the port (contract).
            subprocess.run(["podman", "stop", container_name],
                           env=ENV, capture_output=True)
            if container is not None:
                try:
                    container.wait(timeout=10)
                except Exception:
                    container.kill()
            set_state("stopped")
            relay.close()
            srv.close()
            try:
                SOCK.unlink()
            except OSError:
                pass
            os._exit(0)


def main():
    global PORT, container_name
    PORT = profile_port()
    container_name = CONTAINER
    if "--dry-run" in sys.argv:
        print(f"podman run --rm -i --name stub-{NAME}-<hex> (relay :{PORT})")
        return 0
    # control socket FIRST (a runner whose relay fails to bind must still
    # be able to report `failed` instead of vanishing)
    if SOCK.exists():
        SOCK.unlink()  # stale takeover per contract
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(SOCK))
    srv.listen(8)
    relay = socket.socket()
    relay.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        relay.bind(("127.0.0.1", PORT))
        relay.listen(16)
    except OSError as exc:
        set_state("failed", 1)
        print(f"relay bind failed: {exc}", flush=True)
        serve(srv, None, relay)  # keep answering status until stopped
        return 1
    container = subprocess.Popen(
        ["podman", "run", "--rm", "--name", container_name, "example.org/fake:latest"],
        env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print(f"container {container_name} started", flush=True)
    threading.Thread(target=health_loop, args=(container,), daemon=True).start()
    threading.Thread(target=watch_loop, args=(container,), daemon=True).start()
    serve(srv, container, relay)
    return 0


if __name__ == "__main__":
    sys.exit(main())
