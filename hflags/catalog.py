"""The flag catalog file (workspace/flags.json): read, write, validate.

Format contract: schemas/flags-catalog.schema.json. Reads fail
loudly (actionable message, never a silent empty catalog) so consumers like
hprofile surface "run hflags update" instead of an empty picker.
"""
from __future__ import annotations

import datetime
import json
import os
import re
from pathlib import Path

SCHEMA_VERSION = 1
# Contract of flags-catalog.schema.json. Enforced on every read so that
# NO consumer ever sees a name outside this alphabet - fzf's {1} preview
# placeholder and socket/argv builders both inherit safety from this line.
FLAG_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")


class CatalogError(Exception):
    """Catalog missing, corrupt, or newer than this tool understands."""


def write(path: Path, source: str, entries: list[dict]) -> None:
    """Atomic write (tmp file + replace): a failed fetch never truncates a
    good catalog; consumers only ever observe the old or the new file."""
    doc = {
        "schema": SCHEMA_VERSION,
        "source": source,
        "fetched_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "flags": entries,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2) + "\n")
    os.replace(tmp, path)


def read(path: Path) -> dict:
    if not path.is_file():
        raise CatalogError(
            f"no flag catalog at {path} - run: hflags update")
    try:
        doc = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogError(f"{path} is not valid JSON - run: hflags update") from exc
    if not isinstance(doc, dict) or "flags" not in doc:
        raise CatalogError(f"{path} is not a flag catalog - run: hflags update")
    version = doc.get("schema", 1)
    if version > SCHEMA_VERSION:
        raise CatalogError(
            f"{path} uses catalog schema {version}, this hflags understands "
            f"up to {SCHEMA_VERSION} - update the tool")
    flags = doc["flags"]
    if not isinstance(flags, list) or not flags:
        raise CatalogError(f"{path} holds no flags - run: hflags update")
    for entry in flags:
        if not isinstance(entry, dict) or "flag" not in entry:
            raise CatalogError(f"{path} holds a malformed entry - run: hflags update")
        if not (isinstance(entry["flag"], str)
                and FLAG_NAME_RE.fullmatch(entry["flag"])):
            raise CatalogError(
                f"{path} holds a flag name outside [A-Z][A-Z0-9_]* "
                f"({str(entry['flag'])[:40]!r}) - run: hflags update")
    return doc


def by_name(doc: dict) -> dict[str, dict]:
    return {f["flag"]: f for f in doc["flags"]}
