"""Workspace resolution - the shared contract of the three tools.

One shared implementation: every tool resolves the same workspace root.
The path contract itself is documented in schemas/workspace.md.

Vendoring note: the default root is the directory above this package. If
you vendor these tools somewhere else, set HCFG_WORKSPACE (or use
--workspace) to make the workspace location explicit.
"""
from __future__ import annotations

import os
from pathlib import Path

WORKSPACE_ENV = "HCFG_WORKSPACE"


def resolve(cli_value: str | None = None) -> Path:
    """The workspace root: --workspace > $HCFG_WORKSPACE > <repo>/hworkspace."""
    if cli_value:
        return Path(cli_value).expanduser().resolve()
    env = os.environ.get(WORKSPACE_ENV)
    if env:
        return Path(env).expanduser().resolve()
    # default: repo root (the directory holding hcfg/ and the three tools);
    # the shared workspace is its `hworkspace` sibling, created on demand.
    return Path(__file__).resolve().parents[1] / "hworkspace"


class Workspace:
    """Typed access to the contract paths; directories are created on demand."""

    def __init__(self, root: Path | str):
        self.root = Path(root)

    # --- contract paths ---------------------------------------------------
    @property
    def flags_catalog(self) -> Path:
        env = os.environ.get("HFLAGS_CATALOG")
        return Path(env).expanduser() if env else self.root / "flags.json"

    @property
    def profiles_dir(self) -> Path:
        env = os.environ.get("HPROFILE_PROFILES_DIR")
        return Path(env).expanduser() if env else self.root / "profiles"

    @property
    def runners_dir(self) -> Path:
        env = os.environ.get("HPROFILE_RUNNERS_DIR") or os.environ.get("HCTL_RUNNERS_DIR")
        return Path(env).expanduser() if env else self.root / "runners"

    def config_file(self, tool: str, env: str = "") -> Path:
        """workspace/config/<tool>.json, overridable via the tool's env var
        (HFLAGS_CONFIG, HPROFILE_CONFIG, HCTL_CONFIG)."""
        override = os.environ.get(env) if env else ""
        return Path(override).expanduser() if override else self.root / "config" / f"{tool}.json"

    # --- housekeeping ------------------------------------------------------
    def ensure(self, *paths: Path) -> None:
        for path in paths:
            path.mkdir(parents=True, exist_ok=True)
