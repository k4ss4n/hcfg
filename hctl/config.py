"""Local config: workspace/config/hctl.json (gitignored; the schema
and an example are committed next to the tool). Missing file = built-in
defaults, missing/bad keys = default + warning. Nothing here may carry
machine identity that belongs in a profile - these knobs only steer how
hctl behaves around runners.
"""
from __future__ import annotations

import json

FIELDS = {
    # desktop probe: when true, hctl looks for a live Wayland/X session and
    # opens viewer windows; false forces log-only operation (headless hosts)
    "probe_desktop": True,
    # terminal emulator preference order for viewer windows (first found wins)
    "terminal_pref": ["foot", "kitty", "ghostty", "alacritty", "xterm"],
    # journal every MCP tools/call into lifecycle.log (forensics default: on)
    "journal_mcp": True,
}


def load(ws) -> tuple[dict, list[str]]:
    """(config with defaults filled, warnings). Never raises."""
    cfg = dict(FIELDS)
    warnings: list[str] = []
    path = ws.config_file("hctl", env="HCTL_CONFIG")
    if not path.is_file():
        return cfg, warnings
    try:
        raw = json.loads(path.read_text())
    except Exception as exc:  # a broken config must never block a runner op
        return cfg, [f"{path} is not valid JSON ({str(exc)[:80]}); using defaults"]
    if not isinstance(raw, dict):
        return cfg, [f"{path} must hold a JSON object; using defaults"]
    for key, default in FIELDS.items():
        if key not in raw:
            continue
        value = raw[key]
        if key == "terminal_pref" and (not isinstance(value, list)
                                       or not all(isinstance(v, str) for v in value)):
            warnings.append(f"{path}: {key} must be a list of strings; default kept")
        elif isinstance(default, bool) and not isinstance(value, bool):
            warnings.append(f"{path}: {key} must be true/false; default kept")
        else:
            cfg[key] = value
    for key in raw:
        if key not in FIELDS:
            warnings.append(f"{path}: unknown key '{key}' ignored")
    return cfg, warnings
