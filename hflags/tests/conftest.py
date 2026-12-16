"""Shared fixtures: an isolated temp workspace per test session + a bin runner."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1]
BIN = TOOL / "bin" / "hflags"

FIXTURE_FLAGS_MD = """
# Halogen flags

## Legend

| class | meaning |
|---|---|
| perf | affects speed |

## Core

| flag | default | meaning |
|---|---|---|
| `HALOGEN_CTX` | `262144` | max positions in one request |
| `HALOGEN_TEMPERATURE` | `1.0` | sampling temperature; see also a\\|b pipe |

## API

| flag | default | meaning |
|---|---|---|
| `HALOGEN_API_PORT` | `8731` | port the API listens on inside the container |
"""


@pytest.fixture(scope="session")
def ws(tmp_path_factory):
    """Empty workspace; every CLI call below points HCFG_WORKSPACE here."""
    root = tmp_path_factory.mktemp("hflags-ws")
    return root


@pytest.fixture
def hflags(ws):
    """Run one hflags verb in the sandbox workspace; returns CompletedProcess."""
    def run(*args, stdin=None, timeout=60, env_extra=None):
        env = dict(os.environ)
        env["HCFG_WORKSPACE"] = str(ws)
        env.update(env_extra or {})
        return subprocess.run(
            [sys.executable, str(BIN), *map(str, args)],
            capture_output=True, text=True, env=env,
            input=stdin, timeout=timeout)
    return run


@pytest.fixture(scope="session")
def flags_md_file(ws):
    """The fixture docs page on disk, for `update --from`."""
    path = ws / "FLAGS.md"
    path.write_text(FIXTURE_FLAGS_MD)
    return path
