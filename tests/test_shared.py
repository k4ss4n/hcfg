"""Shared-lib contract pins: workspace resolution (hcfg.workspace) and the
run-settings schema lookup (hcfg.settings)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from hcfg import settings, workspace

ROOT = Path(__file__).resolve().parents[1]


def test_default_workspace_is_repo_hworkspace(monkeypatch):
    monkeypatch.delenv(workspace.WORKSPACE_ENV, raising=False)
    assert workspace.resolve() == ROOT / "hworkspace"


def test_env_beats_default_and_cli_beats_env(monkeypatch, tmp_path):
    monkeypatch.setenv(workspace.WORKSPACE_ENV, str(tmp_path / "from-env"))
    assert workspace.resolve() == (tmp_path / "from-env").resolve()
    assert workspace.resolve(str(tmp_path / "from-cli")) == (tmp_path / "from-cli").resolve()


def test_schema_lookup(monkeypatch):
    monkeypatch.delenv("HCFG_RUN_SETTINGS_SCHEMA", raising=False)
    assert settings.schema_path() == ROOT / "schemas" / "run-settings.schema.json"
    # any readable file is honored verbatim (operator override, no validation)
    monkeypatch.setenv("HCFG_RUN_SETTINGS_SCHEMA",
                       str(ROOT / "schemas" / "profile.schema.json"))
    assert settings.schema_path() == ROOT / "schemas" / "profile.schema.json"


def test_bogus_schema_env_warns_and_falls_back(monkeypatch, tmp_path):
    monkeypatch.setenv("HCFG_RUN_SETTINGS_SCHEMA", str(tmp_path / "missing.json"))
    with pytest.warns(UserWarning, match="not a readable file"):
        assert settings.schema_path() is None
        assert settings.table() == dict(settings.EMBEDDED)
