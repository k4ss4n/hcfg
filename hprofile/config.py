"""Local config for hprofile (workspace/config/hprofile.json, gitignored).

This is where the machine's specifics live - image, models dir, XRT path,
curated option/flag seeds for new profiles. Nothing machine-specific is
baked into code: with no config file the tool still works, using the
generic upstream defaults documented below. Schema and example:
schemas/config.schema.json, config.example.json.
"""
from __future__ import annotations

import json
import os
import re

DEFAULT_IMAGE = "ghcr.io/peonist-ai/halogen-flash-server:latest"

# Generic hardware set from the upstream quickstart (any AMD GPU host).
# NPU pieces (the /dev/accel device and the XRT mount) are deliberately NOT
# here - they belong to machines that have the NPU, and config files add
# them via the {xrt_dir} placeholder.
BUILTIN_CURATED_OPTIONS = [
    ["image"],
    ["models_dir"],
    ["name_prefix"],
    ["host", "0.0.0.0"],
    ["port", "8731"],
    ["--pull=always"],
    ["-t"],
    ["--device", "/dev/kfd"],
    ["--device", "/dev/dri"],
    ["--group-add", "keep-groups"],
    ["--security-opt", "seccomp=unconfined"],
    ["--security-opt", "no-new-privileges"],
    ["--ipc=host"],
    ["--ulimit", "memlock=-1:-1"],
    ["--network", "none"],
    ["--cap-drop", "NET_ADMIN"],
    ["--cap-drop", "NET_RAW"],
]

FIELDS = {
    "image": DEFAULT_IMAGE,
    "models_dir": "~/halogen-models",
    "xrt_dir": "",
    "accel_device": "",
    "curated_options": BUILTIN_CURATED_OPTIONS,
    "default_flags": {},
    "default_profile": "default",
}

_PLACEHOLDER = re.compile(r"\{(image|models_dir|xrt_dir|accel_device)\}")


def load(workspace) -> dict:
    """Effective config: built-in defaults merged with the local file.
    Unknown keys warn (forward compat); a corrupt file raises ValueError."""
    cfg = dict(FIELDS)
    warnings: list[str] = []
    path = workspace.config_file("hprofile", env="HPROFILE_CONFIG")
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
    cfg["curated_options"] = _substitute_placeholders(cfg)
    return cfg


def _substitute_placeholders(cfg) -> list[list[str]]:
    """Expand {image}/{models_dir}/{xrt_dir}/{accel_device} in curated
    option values. An entry referencing a placeholder whose config value is
    EMPTY is dropped entirely: a curated entry may be conditional on local
    hardware (NPU device, XRT mount) without code knowing what the machine
    has."""
    out: list[list[str]] = []
    for entry in cfg["curated_options"]:
        if not isinstance(entry, list) or not entry or not entry[0]:
            continue  # malformed entries are skipped
        parts = [str(p) for p in entry]
        dropped = False
        expanded = []
        for part in parts:
            match_values = [cfg.get(m.group(1)) or ""
                            for m in _PLACEHOLDER.finditer(part)]
            if any(v == "" for v in match_values):
                dropped = True
                break
            expanded.append(_PLACEHOLDER.sub(
                lambda m: str(cfg.get(m.group(1)) or ""), part))
        if not dropped:
            out.append(expanded)
    return out


def expand(path_text: str) -> str:
    """~ expansion shared by profile building and command display."""
    return os.path.expanduser(str(path_text))
