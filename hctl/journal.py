"""Append-only forensics trail: runners/lifecycle.log + log tailing.

Every layer writes here (runner processes, hctl verbs, the MCP server)
with pid+ppid, so a post-mortem can tell WHO triggered what and WHEN -
including which MCP server instance received a tools/call. Best-effort:
logging never breaks the operation it observes.
"""
from __future__ import annotations

import datetime
import os


def write(ws, event: str) -> None:
    try:
        line = (f"{datetime.datetime.now().isoformat(timespec='milliseconds')} "
                f"pid={os.getpid()} ppid={os.getppid()} {event}\n")
        path = ws.runners_dir / "lifecycle.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a") as log:
            log.write(line)
    except OSError:
        pass


MAX_TAIL_BYTES = 4 * 1024 * 1024   # explicit ceiling for one tail() window


def tail(path, n: int = 20) -> list[str]:
    """Last n lines of a log file (bounded read, [] when absent)."""
    # Explicit byte ceiling: n alone could ask for an unbounded window on
    # tiny-line logs; a tail past this cap is an operator tool, not a tool
    # response to size for.
    window = min(MAX_TAIL_BYTES, 65536 * max(1, n // 8 + 1))
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - window))
            return fh.read().decode(errors="replace").splitlines()[-n:]
    except OSError:
        return []
