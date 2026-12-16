"""End-to-end pipeline across all three tools, through contracts only:

hflags (catalog) -> hprofile (profile -> exported runner) -> hctl (start,
swap, stop with the REAL generated runner against a faked podman) ->
hctl-mcp (MCP stdio incl. the bridged profile tools).

Nothing here imports tool internals; the three bins and the workspace
files are the whole interface: if this passes, the three tools
interoperate exactly as separately-installed folders would.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FAKEBIN = ROOT / "hctl" / "tests" / "fakebin"

FLAGS_MD = """# flags

| flag | default | meaning |
|---|---|---|
| `HALOGEN_CTX` | 262144 | max positions in one request |
| `HALOGEN_TEMPERATURE` | 1.0 | sampling temperature |
"""


def tool(name, binary, *args, ws=None, timeout=120, env_extra=None):
    env = dict(os.environ)
    env["HCFG_WORKSPACE"] = str(ws)
    env["PATH"] = f"{FAKEBIN}{os.pathsep}{env['PATH']}"
    env.pop("WAYLAND_DISPLAY", None)
    env.pop("DISPLAY", None)
    env.update(env_extra or {})
    return subprocess.run(
        [sys.executable, str(ROOT / name / "bin" / binary), *map(str, args)],
        capture_output=True, text=True, env=env, timeout=timeout)


@pytest.fixture
def ws(tmp_path):
    (tmp_path / "keep").write_text("")  # ensure dir exists
    return tmp_path


def test_full_pipeline(tmp_path, ws):
    # --- hflags: catalog --------------------------------------------------
    (tmp_path / "FLAGS.md").write_text(FLAGS_MD)
    r = tool("hflags", "hflags", "update", "--from", tmp_path / "FLAGS.md", ws=ws)
    assert r.returncode == 0, r.stdout + r.stderr
    catalog = json.loads((ws / "flags.json").read_text())
    assert {f["flag"] for f in catalog["flags"]} == {"HALOGEN_CTX", "HALOGEN_TEMPERATURE"}

    # --- hprofile: profile + exported runner ---------------------------------
    assert tool("hprofile", "hprofile", "init", ws=ws).returncode == 0
    assert tool("hprofile", "hprofile", "create", "svc", ws=ws).returncode == 0
    assert tool("hprofile", "hprofile", "set-option", "svc", "port", "18950", ws=ws).returncode == 0
    # flags come from the catalog hflags produced (picker CLI surface here)
    assert tool("hprofile", "hprofile", "add-flag", "svc", "HALOGEN_CTX", "262144", ws=ws).returncode == 0
    assert tool("hprofile", "hprofile", "set-run", "svc", "viewer", "false", ws=ws).returncode == 0
    assert tool("hprofile", "hprofile", "write", "svc", ws=ws).returncode == 0
    runner = ws / "runners" / "svc_runner.py"
    assert runner.is_file()

    # second profile to swap to (same port)
    assert tool("hprofile", "hprofile", "create", "svc2", ws=ws).returncode == 0
    assert tool("hprofile", "hprofile", "set-option", "svc2", "port", "18950", ws=ws).returncode == 0
    assert tool("hprofile", "hprofile", "set-run", "svc2", "viewer", "false", ws=ws).returncode == 0
    assert tool("hprofile", "hprofile", "write", "svc2", ws=ws).returncode == 0

    # --- hctl: lifecycle with the REAL generated runner ------------------
    r = tool("hctl", "hctl", "start", "svc", ws=ws)
    assert r.returncode == 0, r.stdout + r.stderr
    r = tool("hctl", "hctl", "status", "svc", ws=ws)
    snap = json.loads(r.stdout.removeprefix("status: "))
    # port arrives as the runner reported it (int or str depending on runner)
    assert snap["state"] == "ready" and str(snap["port"]) == "18950"

    r = tool("hctl", "hctl", "swap", "svc2", ws=ws)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "now serving 'svc2'" in r.stdout
    assert tool("hctl", "hctl", "stop", "svc2", ws=ws).returncode == 0

    # --- hctl-mcp front: protocol + bridge + native --------------------
    msgs = [
        {"jsonrpc": "2.0", "id": 0, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18"}},
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": "show_profile", "arguments": {"profile": "svc"}}},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "runner_status", "arguments": {}}},
    ]
    env = dict(os.environ, HCFG_WORKSPACE=str(ws),
               PATH=f"{FAKEBIN}{os.pathsep}{os.environ['PATH']}")
    proc = subprocess.run(
        [sys.executable, str(ROOT / "hctl" / "bin" / "hctl-mcp")],
        input="".join(json.dumps(m) + "\n" for m in msgs),
        capture_output=True, text=True, env=env, timeout=120)
    replies = {json.loads(ln)["id"]: json.loads(ln)
               for ln in proc.stdout.splitlines() if ln.strip()}
    names = {t["name"] for t in replies[1]["result"]["tools"]}
    assert {"runner_swap", "list_profiles", "write_runner", "journal_tail"} <= names
    prof_text = replies[2]["result"]["content"][0]["text"]
    assert "HALOGEN_CTX" in prof_text           # hprofile's state via the bridge
    assert "no live runners" in replies[3]["result"]["content"][0]["text"]
    j = (ws / "runners" / "lifecycle.log").read_text()
    assert "spawn 'svc'" in j and "swap result ok" in j
    assert "MCP tools/call show_profile" in j


def test_stop_swallows_no_live_runner(ws):
    """Headline of the socket contract for the pipeline view: hctl stop on
    nothing running is a clean refusal, exit 1, no side effects."""
    r = tool("hctl", "hctl", "stop", "ghost", ws=ws)
    assert r.returncode == 1 and "no live runner" in r.stdout
