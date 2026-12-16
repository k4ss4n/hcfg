"""Flag picking, delegated.

The flag catalog is hflags' product. Delegation order:
1. `hflags pick --json` when the hflags binary resolves (env HFLAGS_BIN ->
   sibling ../hflags/bin/hflags -> PATH). hflags owns the fzf UI.
2. a plain whiptail menu built straight from the catalog file (works when
   hflags is not installed alongside but someone produced the
   catalog file - or fzf is absent and hflags' numbered fallback needs a
   tty this menu doesn't).
An absent catalog is an actionable error: run `hflags update`.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from . import tui

CATALOG_SCHEMA = 1


def resolve_hflags_bin() -> str | None:
    """env HFLAGS_BIN -> sibling checkout -> PATH."""
    env = os.environ.get("HFLAGS_BIN")
    if env:
        return env
    sibling = Path(__file__).resolve().parents[1] / "hflags" / "bin" / "hflags"
    if sibling.is_file():
        return str(sibling)
    return shutil.which("hflags")


def load_catalog(workspace) -> tuple[list[dict] | None, str]:
    """Minimal read-only view of the catalog (the contract, not hflags'
    internals). Returns (flags, error)."""
    path = workspace.flags_catalog
    if not path.is_file():
        return None, (f"no flag catalog at {path} - run: hflags update")
    try:
        doc = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None, f"{path} is not valid JSON - run: hflags update"
    if not isinstance(doc, dict) or not isinstance(doc.get("flags"), list):
        return None, f"{path} is not a flag catalog - run: hflags update"
    if doc.get("schema", 1) > CATALOG_SCHEMA:
        return None, (f"{path} uses catalog schema {doc.get('schema')} - "
                      "update hflags first")
    # Same alphabet the catalog schema promises: consumers here may treat a
    # flag name as a safe token (argv builders, shell previews) BECAUSE this
    # filter drops anything else on the floor.
    flags = [f for f in doc["flags"]
             if isinstance(f, dict) and isinstance(f.get("flag"), str)
             and re.fullmatch(r"[A-Z][A-Z0-9_]*", f["flag"])]
    if not flags:
        return None, f"{path} holds no flags - run: hflags update"
    return flags, ""


def pick_flag(workspace) -> dict | None:
    """The chosen catalog entry, or None (cancelled / unusable; the CLI has
    already printed the reason when there was one)."""
    flags, err = load_catalog(workspace)
    if flags is None:
        tui.msgbox("flag catalog", err)
        return None
    binary = resolve_hflags_bin()
    if binary:
        entry = _pick_via_hflags(binary)
        if entry is not _DELEGATION_BROKEN:
            return entry
    return _pick_menu(flags)


_DELEGATION_BROKEN = object()


def _pick_via_hflags(binary: str):
    """Delegate to `hflags pick --json` (machine contract: one JSON line on
    selection, rc 130 on cancel). A broken/unexecutable binary (sentinel
    return) falls through to the local menu - the catalog is local too."""
    cmd = [binary, "pick", "--json"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True)
    except OSError:
        return _DELEGATION_BROKEN
    if proc.returncode == 130:
        return None
    if proc.returncode != 0:
        tui.msgbox("hflags pick", (proc.stdout + proc.stderr).strip()
                   or f"hflags exited {proc.returncode}")
        return None
    try:
        entry = json.loads(proc.stdout.strip().splitlines()[-1])
        return entry if isinstance(entry, dict) and "flag" in entry else None
    except (ValueError, IndexError):
        return None


def _pick_menu(flags: list[dict]) -> dict | None:
    """Whiptail fallback over the catalog (index-keyed so flags starting
    with '-' stay selectable - selection keys on the tag, never the text)."""
    by_index = {str(i): f for i, f in enumerate(flags)}
    items = [("back", "(back to menu)")] + [
        (str(i), f["flag"] + "  (" + str(f.get("default", ""))[:30] + ")")
        for i, f in enumerate(flags)]
    sel = tui.menu("select flag", items, "pick a flag")
    if sel is None or sel == "back" or sel not in by_index:
        return None
    return by_index[sel]


def clean_default(raw: str) -> str:
    """Best-effort prefill from the catalog default cell (cosmetic only)."""
    import re
    raw = str(raw).strip().strip("*").strip()
    m = re.fullmatch(r"\((.*)\)", raw)
    if m:
        raw = m.group(1)
    if raw.lower().startswith("unset"):
        raw = raw.split(":", 1)[1].strip() if ":" in raw else ""
    return raw.replace("`", "").replace("\\|", "|").strip()
