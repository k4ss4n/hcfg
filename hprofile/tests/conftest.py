"""Shared fixtures: a fresh temp workspace per test + a bin runner with the
fake dialog binaries first on PATH (they idle harmlessly in CLI tests; the
TUI tests script them through FAKEWHIPTAIL_SCRIPT/FAKEFZF_SCRIPT)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1]
ROOT = TOOL.parent
BIN = TOOL / "bin" / "hprofile"
FAKEBIN = Path(__file__).resolve().parent / "fakebin"

CATALOG = {
    "schema": 1,
    "source": "fixture",
    "fetched_at": "2026-01-01T00:00:00",
    "flags": [
        {"flag": "HALOGEN_CTX", "default": "262144",
         "description": "max positions", "section": "Core"},
        {"flag": "HALOGEN_TEMPERATURE", "default": "1.0",
         "description": "sampling temperature", "section": "Generation"},
    ],
}


@pytest.fixture
def ws(tmp_path):
    return tmp_path / "hworkspace"


@pytest.fixture
def hp(ws):
    """Run one hprofile verb in the sandbox workspace; CompletedProcess back."""
    def run(*args, stdin=None, timeout=120, env_extra=None):
        env = dict(os.environ)
        env["HCFG_WORKSPACE"] = str(ws)
        env["PATH"] = f"{FAKEBIN}{os.pathsep}{env['PATH']}"
        env.update(env_extra or {})
        return subprocess.run(
            [sys.executable, str(BIN), *map(str, args)],
            capture_output=True, text=True, env=env,
            input=stdin, timeout=timeout)
    return run


@pytest.fixture
def ui(ws):
    """Script the next whiptail/fzf session: ui(menu=[...], inputbox=[...],
    yesno=[...], fzf=[...]) -> env_extra for the hp fixture."""
    def set_answers(**answers):
        path = ws / "ui_script.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({k: list(v) for k, v in answers.items()}))
        return {"FAKEWHIPTAIL_SCRIPT": str(path), "FAKEFZF_SCRIPT": str(path)}
    return set_answers


@pytest.fixture
def catalog(ws):
    """A seeded flag catalog (hflags' product) in the sandbox workspace."""
    ws.mkdir(parents=True, exist_ok=True)
    path = ws / "flags.json"
    path.write_text(json.dumps(CATALOG))
    return path
