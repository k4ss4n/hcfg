"""Local config for hflags (workspace/config/hflags.json, gitignored).

Absent config is a first-class state: documented generic defaults apply, so
the tool runs on any machine without setup. Only flags URL and fetch
behavior are local choices; schemas/config.schema.json describes this file.
"""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT_FLAGS_URL = ("https://raw.githubusercontent.com/peonist-ai/"
                     "halogen-flash-server/main/docs/FLAGS.md")

FIELDS = {
    "flags_url": DEFAULT_FLAGS_URL,
    "fetch_timeout_s": 30,
    "matrix_colors": True,
}


def load(workspace) -> dict:
    """Effective config: defaults merged with the local file (warnings on
    unknown keys, hard error text returned for a corrupt file)."""
    cfg = dict(FIELDS)
    warnings: list[str] = []
    path = workspace.config_file("hflags", env="HFLAGS_CONFIG")
    if path.is_file():
        try:
            raw = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"{path}: not valid config JSON ({exc})") from exc
        if not isinstance(raw, dict):
            raise ValueError(f"{path} must contain a JSON object")
        for key, value in raw.items():
            if key in FIELDS:
                cfg[key] = value
            else:
                warnings.append(f"{path.name}: unknown key '{key}' ignored")
    cfg["_path"] = str(path)
    cfg["_warnings"] = warnings
    return cfg
