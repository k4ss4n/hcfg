"""Run settings: the typed section's single-source-of-truth plumbing.

The shared schema file (schemas/run-settings.schema.json) wins over
the embedded table when reachable; this tool's embedded copy must stay in
sync - that is what the pin test here (single implementation: hcfg.settings) enforces.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from hcfg import settings

SHARED = Path(__file__).resolve().parents[1] / "schemas" / "run-settings.schema.json"


def test_embedded_table_matches_shared_schema_file():
    """Contract pin: hprofile's fallback table == the shared table."""
    doc = json.loads(SHARED.read_text())
    assert doc["x-settings"] == settings.EMBEDDED


def test_defaults_resolve_at_read_time():
    resolved, warnings = settings.resolve({})
    assert resolved["viewer"] is True and resolved["ready_timeout"] == 120
    assert warnings == []
    # a saved profile carries only explicit values - never materialized defaults


def test_unknown_key_warns_but_survives():
    resolved, warnings = settings.resolve({"future_setting": 7})
    assert resolved["future_setting"] == 7
    assert any("future_setting" in w for w in warnings)


def test_bad_values_reject_at_load():
    with pytest.raises(ValueError):
        settings.resolve({"viewer": "yes please"})
    with pytest.raises(ValueError):
        settings.resolve({"ready_timeout": 4})  # below min 5


@pytest.mark.parametrize("text,want", [
    ("true", True), ("FALSE", False), ("1", True), ("off", False)])
def test_bool_coercion(text, want):
    value, err = settings.coerce("viewer", text)
    assert err == "" and value is want


def test_int_coercion_range():
    value, err = settings.coerce("ready_timeout", " 300 ")
    assert err == "" and value == 300
    assert settings.coerce("ready_timeout", "4")[1] != ""
    assert settings.coerce("ready_timeout", "abc")[1] != ""
    assert settings.coerce("nope", "1")[1] != ""


def test_external_schema_file_wins(tmp_path, monkeypatch):
    """A future hctl that adds a setting ships a new schema file; hprofile
    picks it up without a code change (forward compatibility)."""
    custom = tmp_path / "settings.json"
    table = dict(settings.EMBEDDED, future_knob={"type": "bool", "default": False,
                                                 "help": "a future knob"})
    custom.write_text(json.dumps({"schema": 1, "x-settings": table}))
    monkeypatch.setenv("HCFG_RUN_SETTINGS_SCHEMA", str(custom))
    assert "future_knob" in settings.table()
    resolved, _ = settings.resolve({})
    assert resolved["future_knob"] is False


def test_external_schema_must_be_an_object(tmp_path, monkeypatch):
    """a syntactically valid JSON schema whose top level
    is NOT a dict used to traceback through show/show-run; every wrong shape
    falls back to the embedded table."""
    from hcfg import settings
    bad = tmp_path / "bad.json"
    for content in ("[1, 2]", "null", '"hi"', "3"):
        bad.write_text(content)
        monkeypatch.setenv("HCFG_RUN_SETTINGS_SCHEMA", str(bad))
        assert settings.table() == settings.EMBEDDED
