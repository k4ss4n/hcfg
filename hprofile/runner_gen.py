"""The exporter: profile -> runners/<name>_runner.py.

Renders templates/runner.py.tmpl with the profile baked in as a JSON blob:
the generated runner is standalone and stdlib-only (it must survive being
copied, cron'd, or adopted by any machine that has podman). Hardening is
the template's job: --network=none, read-only models mount, no-new-privileges,
and the host-side relay that publishes the API through `podman exec` into
the container loopback.

Relay target doctrine: the container-side loopback port belongs to halogen
and follows the HALOGEN_API_PORT *flag* (podman only pipes, it interprets
nothing); the profile port is the fallback. The flag is the lever.
"""
from __future__ import annotations

import datetime
import json
import os
from pathlib import Path

from . import model

API_PORT_FLAG = "HALOGEN_API_PORT"
API_PORT_HINT = ("note: HALOGEN_API_PORT is a flag, not an option - use "
                 "add-flag/set-flag and the runner relay follows it automatically")


def relay_target(prof) -> tuple[str, str]:
    """(relay target port, warning text) for a profile - shared with
    `show-command` so preview and generated runner can never disagree."""
    meta = model.runner_meta(prof)
    raw = (prof.get("flags") or {}).get(API_PORT_FLAG)
    if raw is not None:
        try:
            return str(int(raw)), ""
        except (TypeError, ValueError):
            port = str(meta.get("port", ""))
            return port, (f"warning: {API_PORT_FLAG}={raw!r} is not a number - "
                          f"relay keeps targeting port {port}\n")
    return str(meta.get("port", "")), ""


def render(prof) -> tuple[str | None, str, str]:
    """(text, error, warning) - the rendered runner for a profile dict."""
    try:
        _, meta = model.build_argv(prof)
    except ValueError as exc:
        return None, str(exc), ""
    relay_port, warn = relay_target(prof)
    config = {
        "name": prof.get("name", ""),
        "image": meta["image"],
        "models_dir": meta["models_dir"],
        "name_prefix": meta["name_prefix"],
        "host": meta["host"],
        "port": meta["port"],
        "relay_port": relay_port,
        "options": [e for e in prof["options"]
                    if e["key"] not in model.SPECIAL_KEYS],
        "flags": prof.get("flags", {}),
    }
    template = (Path(__file__).resolve().parent / "templates" / "runner.py.tmpl").read_text()
    text = (template
            .replace("%%PROFILE%%", prof.get("name", "?"))
            .replace("%%GENERATED_AT%%", datetime.datetime.now().isoformat(timespec="seconds"))
            .replace("%%CONFIG_JSON%%", json.dumps(json.dumps(config))))
    return text, "", warn


def write_buffer(workspace, prof) -> tuple[bool, str]:
    """Export from an in-memory buffer (the TUI's dirty-gated write)."""
    text, err, warn = render(prof)
    if err or text is None:
        return False, err or "render failed"
    out_dir = workspace.runners_dir
    workspace.ensure(out_dir)
    path = out_dir / f"{prof.get('name', 'unnamed')}_runner.py"
    path.write_text(text)
    os.chmod(path, 0o755)
    return True, warn + f"wrote {path}"


def write_runner(workspace, name: str) -> tuple[bool, str]:
    """The `write` verb: exports the profile as saved on disk."""
    prof, err = model.load_checked(workspace, name)
    if prof is None:
        return False, err
    return write_buffer(workspace, prof)
