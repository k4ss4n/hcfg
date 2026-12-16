"""Contract pins: the lenient profile view and the hprofile sibling
resolution the MCP bridge relies on. (The run-settings/schema pin lives
with the single implementation: tests/test_settings.py.)
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hcfg import workspace as ws_mod
from hctl import mcp_server, profile_view
def test_target_port_reads_only_what_hctl_needs(ws):
    w = ws_mod.Workspace(ws)
    ok, err = profile_view.target_port(w, "ghost")
    assert ok is None and "not found" in err
    (ws / "profiles" / "noport.json").write_text('{"options": []}')
    ok, err = profile_view.target_port(w, "noport")
    assert ok is None and "'port' option" in err
    (ws / "profiles" / "junk.json").write_text("{not json")
    ok, err = profile_view.target_port(w, "junk")
    assert ok is None and "not readable" in err
    (ws / "profiles" / "ok.json").write_text(json.dumps(
        {"options": [{"key": "port", "value": "8731"}]}))
    assert profile_view.target_port(w, "ok") == ("8731", "")


def test_run_setting_falls_back_to_defaults_leniently(ws):
    w = ws_mod.Workspace(ws)
    # unreadable profile must not block lifecycle verbs - schema default
    assert profile_view.run_setting(w, "ghost", "ready_timeout") == 120
    (ws / "profiles" / "broken.json").write_text("{{{")
    assert profile_view.run_setting(w, "broken", "viewer") is True
    # typed values resolve; invalid values also fall back (lenient view)
    (ws / "profiles" / "typed.json").write_text(json.dumps(
        {"options": [], "run": {"ready_timeout": 30}}))
    assert profile_view.run_setting(w, "typed", "ready_timeout") == 30
    (ws / "profiles" / "typo.json").write_text(json.dumps(
        {"options": [], "run": {"ready_timeout": "not-a-number"}}))
    assert profile_view.run_setting(w, "typo", "ready_timeout") == 120


def test_hprofile_sibling_resolution():
    """The MCP bridge finds hprofile as a sibling by default (the hcfg repo
    layout), and HPROFILE_BIN can point it anywhere (standalone installs)."""
    import os
    old = os.environ.pop("HPROFILE_BIN", None)
    try:
        found = mcp_server.resolve_hprofile_bin()
        assert found and found.endswith(
            str(Path("hprofile") / "bin" / "hprofile"))
    finally:
        if old is not None:
            os.environ["HPROFILE_BIN"] = old
    os.environ["HPROFILE_BIN"] = "/somewhere/else/hprofile"
    try:
        assert mcp_server.resolve_hprofile_bin() == "/somewhere/else/hprofile"
    finally:
        del os.environ["HPROFILE_BIN"]
        if old is not None:
            os.environ["HPROFILE_BIN"] = old


def test_config_defaults_and_tolerance(ws):
    from hctl import config as config_mod
    w = ws_mod.Workspace(ws)
    (ws / "config" / "hctl.json").unlink()  # start from no config
    cfg, warnings = config_mod.load(w)
    assert cfg["probe_desktop"] is True and warnings == []
    path = ws / "config" / "hctl.json"
    path.write_text('{"probe_desktop": "yes", "bogus_key": 1')
    cfg, warnings = config_mod.load(w)
    assert cfg["probe_desktop"] is True and any("valid JSON" in w_ for w_ in warnings)
    path.write_text('{"probe_desktop": false, "terminal_pref": ["xterm"], "bogus": 2}')
    cfg, warnings = config_mod.load(w)
    assert cfg["probe_desktop"] is False and cfg["terminal_pref"] == ["xterm"]
    assert any("bogus" in w_ for w_ in warnings)
