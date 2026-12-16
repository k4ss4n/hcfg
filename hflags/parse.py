"""FLAGS.md -> flag entries (pure parsing, no I/O).

The upstream docs carry one `| flag | default | meaning |` table per section
(plus a class-legend table with a different header that must be skipped).
Values are captured verbatim (minus markdown decoration): the tool manages
the catalog, halogen owns the semantics - there is deliberately no type or
enum validation here.
"""
from __future__ import annotations

import re


def _split_row(line: str) -> list[str]:
    """Split a markdown table row, keeping `\\|` escapes inside cells."""
    parts = re.split(r"(?<!\\)\|", line.strip())
    return [p.strip() for p in parts[1:-1]]


def parse_flags_md(text: str) -> list[dict]:
    """Every flag entry in every `flag|default|meaning` table.

    Each entry: {flag, default, description, section}; section is the last
    `## ` heading seen before the table.
    """
    lines = text.splitlines()
    entries: list[dict] = []
    section = ""
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("## "):
            section = line[3:].strip()
        if (line.startswith("|") and i + 1 < len(lines)
                and re.match(r"^\|[\s:|-]+\|$", lines[i + 1])):
            header = [h.strip(" `") for h in _split_row(line)]
            if header == ["flag", "default", "meaning"]:
                j = i + 2
                while j < len(lines) and lines[j].startswith("|"):
                    cells = _split_row(lines[j])
                    if len(cells) == 3:
                        entries.append({
                            "flag": cells[0].strip("`* "),
                            "default": cells[1].strip("`* "),
                            "description": cells[2].replace("\\|", "|"),
                            "section": section,
                        })
                    j += 1
                i = j
                continue
        i += 1
    return entries
