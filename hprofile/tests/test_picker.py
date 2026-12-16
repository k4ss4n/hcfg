"""The picker's layering contract: delegation to hflags when it is present,
local whiptail menu when it is not, and an actionable error when the
catalog file itself is missing."""
import json
import os
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hprofile import picker
from hcfg.workspace import Workspace

FAKE_HFLAGS = """#!/usr/bin/env python3
import json, os, sys
# stand-in for bin/hflags honouring the `pick --json` contract
if os.environ.get("FAKE_HFLAGS_CANCEL"):
    sys.exit(130)
if os.environ.get("FAKE_HFLAGS_BROKEN"):
    sys.exit(1)
print(json.dumps({"flag": "HALOGEN_CTX", "default": "262144",
                  "description": "d", "section": "Core"}))
"""


def fake_bin(tmp_path, monkeypatch, env_flag=""):
    path = tmp_path / "hflags"
    path.write_text(FAKE_HFLAGS)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("HFLAGS_BIN", str(path))
    for var in ("FAKE_HFLAGS_CANCEL", "FAKE_HFLAGS_BROKEN"):
        monkeypatch.delenv(var, raising=False)
    if env_flag:
        monkeypatch.setenv(env_flag, "1")
    return str(path)


def test_resolve_order(tmp_path, monkeypatch):
    """env HFLAGS_BIN > sibling checkout > PATH."""
    monkeypatch.setenv("HFLAGS_BIN", "/from/env/hflags")
    assert picker.resolve_hflags_bin() == "/from/env/hflags"
    monkeypatch.delenv("HFLAGS_BIN")
    # in this repo the sibling hflags is present
    assert picker.resolve_hflags_bin().endswith("hflags/bin/hflags")


def test_delegation_returns_catalog_entry(tmp_path, monkeypatch):
    fake_bin(tmp_path, monkeypatch)
    w = Workspace(tmp_path)
    (w.flags_catalog).write_text(json.dumps({
        "schema": 1, "flags": [{"flag": "HALOGEN_CTX", "default": "x",
                                "description": "", "section": ""}]}))
    entry = picker.pick_flag(w)
    assert entry and entry["flag"] == "HALOGEN_CTX"


def test_delegation_cancel_is_quiet(tmp_path, monkeypatch):
    fake_bin(tmp_path, monkeypatch, "FAKE_HFLAGS_CANCEL")
    w = Workspace(tmp_path)
    w.flags_catalog.write_text(json.dumps(
        {"schema": 1, "flags": [{"flag": "F", "default": "", "description": "",
                                 "section": ""}]}))
    assert picker.pick_flag(w) is None


def test_missing_catalog_reports_hflags_update(tmp_path):
    w = Workspace(tmp_path)
    flags, err = picker.load_catalog(w)
    assert flags is None and "hflags update" in err


def test_newer_catalog_schema_refused(tmp_path):
    w = Workspace(tmp_path)
    w.flags_catalog.write_text(json.dumps(
        {"schema": 99, "flags": [{"flag": "F", "default": "", "description": "",
                                  "section": ""}]}))
    flags, err = picker.load_catalog(w)
    assert flags is None and "schema 99" in err


def test_catalog_entries_outside_flag_alphabet_dropped(tmp_path):
    """The picker is a standalone reader: same alphabet filter as hflags,
    hostile entries dropped, not fatal."""
    w = Workspace(tmp_path)
    w.flags_catalog.parent.mkdir(parents=True, exist_ok=True)
    w.flags_catalog.write_text(json.dumps({
        "schema": 1, "flags": [
            {"flag": "GOOD_FLAG", "default": "1", "description": "",
             "section": "s"},
            {"flag": "evil;rm", "default": "", "description": "",
             "section": "s"}]}))
    flags, err = picker.load_catalog(w)
    assert err == "" and [f["flag"] for f in flags] == ["GOOD_FLAG"]
