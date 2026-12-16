"""Shared fixtures: temp workspace (viewer probe OFF by default so runs stay
headless), a bin runner with fake podman/foot first on PATH, and a factory
that plants a profile + contract-stub runner pair with per-profile
behaviour files (crash / slow / stuck). Every test that starts runners
gets their sockets stopped in teardown so nothing outlives the test."""
import itertools
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1]
FAKEBIN = Path(__file__).resolve().parent / "fakebin"
STUB = Path(__file__).resolve().parent / "stubs" / "runner_stub.py"

_ports = itertools.count(18700)


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "hworkspace"
    (root / "config").mkdir(parents=True)
    (root / "profiles").mkdir()
    (root / "runners").mkdir()
    (root / "config" / "hctl.json").write_text(
        json.dumps({"probe_desktop": False, "journal_mcp": True}))
    return root


@pytest.fixture
def hctl(ws):
    """Run one hctl verb in the sandbox; CompletedProcess back."""
    def run(*args, timeout=120, env_extra=None):
        env = dict(os.environ)
        env["HCFG_WORKSPACE"] = str(ws)
        env["PATH"] = f"{FAKEBIN}{os.pathsep}{env['PATH']}"
        # keep the harness host's real desktop invisible to the tools
        env.pop("WAYLAND_DISPLAY", None)
        env.pop("DISPLAY", None)
        env["XDG_RUNTIME_DIR"] = str(tmp_root := (ws / "no-runtime-dir"))
        env.update(env_extra or {})
        return subprocess.run(
            [sys.executable, str(TOOL / "bin" / "hctl"), *map(str, args)],
            capture_output=True, text=True, env=env, timeout=timeout)
    return run


@pytest.fixture
def make(ws):
    """Plant profiles/<name>.json + runners/<name>_runner.py (contract
    stub). slow=N delays health by N seconds; crash/stuck flip behaviour."""
    def make_runner(name, port=None, run=None, runner=True,
                    crash=False, slow=None, stuck=False):
        port = port or next(_ports)
        (ws / "profiles" / f"{name}.json").write_text(json.dumps({
            "name": name, "protected": False,
            "options": [{"key": "port", "value": str(port), "required": True}],
            "flags": {}, "run": run or {}}))
        if runner:
            shutil.copy(STUB, ws / "runners" / f"{name}_runner.py")
        if crash:
            (ws / "runners" / f"{name}.crash").write_text("")
        if slow is not None:
            (ws / "runners" / f"{name}.slow").write_text(str(slow))
        if stuck:
            (ws / "runners" / f"{name}.stuck").write_text("")
        return port
    return make_runner


@pytest.fixture(autouse=True)
def _stop_all_runners(ws):
    """Teardown: ask every answering control socket to stop, so stub
    runners and their fake containers never outlive the test."""
    yield
    for sock in (ws / "runners").glob("*.sock"):
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(3)
            s.connect(str(sock))
            s.sendall(b'{"cmd": "stop"}\n')
            s.recv(4096)
            s.close()
        except OSError:
            pass
