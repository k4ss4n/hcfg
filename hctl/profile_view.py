"""Read-only view of profiles, through the file contract only.

hctl never edits profiles (that is hprofile's job) and never imports its
code. What hctl needs from a profile is tiny: the target port (an option)
and the resolved `run` settings. Both reads stay lenient: a profile hctl
cannot parse must not block lifecycle operations that do not need it -
the verbs that DO need it surface the reason themselves.
"""
from __future__ import annotations

import json

from hcfg import settings


def load(ws, name: str):
    """The profile dict, or None (missing/corrupt - reason unknown here)."""
    path = ws.profiles_dir / f"{name}.json"
    try:
        prof = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    return prof if isinstance(prof, dict) else None


def port_of(prof) -> str | None:
    """The relay port from the five special options ('' value counts as
    missing). The port in the profile is the fallback target; the runner
    itself relays to HALOGEN_API_PORT when that flag is set, and its status
    snapshot reports the truth - this value is only used to FIND the
    current runner to replace before anything is running."""
    for entry in prof.get("options") or []:
        if isinstance(entry, dict) and entry.get("key") == "port":
            value = str(entry.get("value") or "")
            return value or None
    return None


def target_port(ws, name: str) -> tuple[str | None, str]:
    """(port, error) for a profile that hctl should operate on."""
    path = ws.profiles_dir / f"{name}.json"
    if not path.is_file():
        return None, f"profile '{name}' not found ({path})"
    prof = load(ws, name)
    if prof is None:
        return None, f"profiles/{name}.json is not readable as a profile"
    port = port_of(prof)
    if not port:
        return None, f"profiles/{name}.json has no 'port' option"
    return port, ""


def run_setting(ws, name: str, key: str):
    """Effective value of one run setting for a profile; schema default on
    any problem (the verb that needs strictness reads it via its own path)."""
    prof = load(ws, name)
    if prof is not None:
        try:
            return settings.resolve(prof.get("run"))[0][key]
        except (ValueError, KeyError):
            pass
    try:
        return settings.table()[key]["default"]
    except KeyError:
        return None
