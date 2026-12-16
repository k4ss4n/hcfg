"""The profile `run` section: the only typed part of a profile.

Semantics belong to hctl: these knobs steer what happens
AROUND a runner and never reach podman or the engine env. hprofile is the
editor - it knows the table to offer menus and validate input, not to
invent policy.

Single source of truth: <repo>/schemas/run-settings.schema.json `x-settings`
(env HCFG_RUN_SETTINGS_SCHEMA points at a replacement). When the file is
unreachable (tool copied standalone), the embedded table below applies and
a test pins the two copies equal.
"""
from __future__ import annotations

import json
import warnings
import os
from pathlib import Path

EMBEDDED: dict = {
    "viewer": {"type": "bool", "default": True,
               "help": "tail the runner log in a terminal window"},
    "viewer_close": {"type": "bool", "default": True,
                     "help": "close the viewer when the runner exits"},
    "ready_timeout": {"type": "int", "default": 120, "min": 5, "max": 3600,
                      "help": "seconds to wait for a runner to become ready"},
    "cold_start_no_timeout": {"type": "bool", "default": True,
                              "help": "cold start (free port) waits for ready forever"},
}


def schema_path() -> Path | None:
    """The shared schema file when reachable (see module docstring)."""
    env = os.environ.get("HCFG_RUN_SETTINGS_SCHEMA")
    if env:
        path = Path(env).expanduser()
        if path.is_file():
            return path
        warnings.warn(
            f"HCFG_RUN_SETTINGS_SCHEMA={str(path)!r} is not a readable file; "
            "falling back to the repo schema/embedded table", stacklevel=2)
        return None
    shared = Path(__file__).resolve().parents[1] / "schemas" / "run-settings.schema.json"
    return shared if shared.is_file() else None


def table() -> dict:
    """Effective settings table: schema file wins when present. Malformed
    external entries are dropped (an entry must carry at least type and
    default, or downstream resolve/check would KeyError); if nothing in the
    external file is usable, the embedded table applies."""
    path = schema_path()
    if path is None:
        return dict(EMBEDDED)
    try:
        doc = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return dict(EMBEDDED)
    if not isinstance(doc, dict):
        return dict(EMBEDDED)   # valid JSON, wrong shape: embedded applies
    settings = doc.get("x-settings")
    if isinstance(settings, dict) and settings:
        usable = {k: v for k, v in settings.items()
                  if isinstance(v, dict) and "type" in v and "default" in v}
        if usable:
            return usable
    return dict(EMBEDDED)


def check(spec: dict, value):
    """Return '' if the value fits its spec, else an error phrase."""
    if spec["type"] == "bool":
        return "" if isinstance(value, bool) else f"{value!r} is not a bool (true/false)"
    if spec["type"] == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            return f"{value!r} is not an integer"
        lo, hi = spec.get("min"), spec.get("max")
        if (lo is not None and value < lo) or (hi is not None and value > hi):
            return f"{value} is outside the range [{lo}, {hi}]"
        return ""
    return f"unknown type {spec['type']!r} in the run-settings schema"


def resolve(section) -> tuple[dict, list[str]]:
    """Resolve a raw `run` section to (values with defaults filled, warnings).

    Raises ValueError on a bad value for a known key: wrong type or
    out-of-range is a hard reject at load and at set. Unknown keys (from a
    future hctl) are kept and only warned about - forward compatibility is
    free now.
    """
    table_ = table()
    if section is None:
        section = {}
    if not isinstance(section, dict):
        raise ValueError(f"run section must be an object, got {type(section).__name__}")
    resolved = dict(section)
    warnings = [f"unknown run setting '{k}' (from a newer hctl? kept, ignored here)"
                for k in section if k not in table_]
    for key, spec in table_.items():
        if key not in resolved:
            resolved[key] = spec["default"]
        err = check(spec, resolved[key])
        if err:
            raise ValueError(f"run {key}: {err}")
    return resolved, warnings


def coerce(key: str, text: str) -> tuple[object, str]:
    """Coerce CLI/TUI text to the schema type: (value, err)."""
    spec = table().get(key)
    if spec is None:
        known = ", ".join(sorted(table()))
        return None, f"unknown setting '{key}' (known: {known})"
    text = text.strip()
    if spec["type"] == "bool":
        if text.lower() in ("true", "1", "yes", "on"):
            return True, ""
        if text.lower() in ("false", "0", "no", "off"):
            return False, ""
        return None, f"{key} needs true or false, got '{text}'"
    if spec["type"] == "int":
        try:
            value = int(text)
        except ValueError:
            return None, f"{key} needs a whole number, got '{text}'"
        err = check(spec, value)
        return (None, f"run {err}") if err else (value, "")
    return None, f"unknown type {spec['type']!r} for {key}"


def text_of(value) -> str:
    return "true" if value is True else "false" if value is False else str(value)
