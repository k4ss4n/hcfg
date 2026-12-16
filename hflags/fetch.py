"""`hflags update`: FLAGS.md (URL or file) -> workspace flag catalog."""
from __future__ import annotations

import urllib.request

from . import catalog, parse


def fetch_text(url: str, timeout_s: int) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "hflags/1.0"})
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        return resp.read().decode("utf-8")


def update(workspace, cfg, source_url: str = "", from_file: str = "") -> tuple[int, str]:
    """Returns (exit_code, message). Refuses to write an empty parse over a
    good catalog: an upstream docs restructure must fail loudly, never
    silently shrink the picker to nothing."""
    if from_file:
        try:
            text = open(from_file, encoding="utf-8").read()
            source = str(from_file)
        except OSError as exc:
            return 1, f"cannot read {from_file}: {exc}"
    else:
        url = source_url or cfg["flags_url"]
        try:
            text = fetch_text(url, int(cfg["fetch_timeout_s"]))
            source = url
        except OSError as exc:
            return 1, f"cannot fetch {url}: {exc}"
    entries = parse.parse_flags_md(text)
    if not entries:
        return 1, ("parsed 0 flags - refusing to overwrite the catalog "
                   "(upstream table format changed?)")
    catalog.write(workspace.flags_catalog, source, entries)
    return 0, f"updated: {len(entries)} flags -> {workspace.flags_catalog}"
