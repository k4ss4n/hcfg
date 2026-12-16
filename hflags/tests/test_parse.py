"""Pure parser tests: the markdown table contract of upstream FLAGS.md."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from hflags.parse import parse_flags_md

DOC = """
# Halogen flags

## Legend

| class | meaning |
|---|---|
| perf | affects speed |

## Core

| flag | default | meaning |
|---|---|---|
| `HALOGEN_CTX` | `262144` | max positions |
| `HALOGEN_NGRAM` | *(unset: off)* | ngram bonus; escapes a\\|b pipe |

## API

| flag | default | meaning |
|---|---|---|
| `HALOGEN_API_PORT` | `8731` | container port |
"""


def test_tables_only_flag_columns_parsed():
    entries = parse_flags_md(DOC)
    assert [e["flag"] for e in entries] == [
        "HALOGEN_CTX", "HALOGEN_NGRAM", "HALOGEN_API_PORT"]


def test_legend_table_is_skipped():
    """The legend table has a different header - it must never appear as
    flags (inherited invariant: skip tables whose header != the exact one)."""
    entries = parse_flags_md(DOC)
    assert all(e["section"] in ("Core", "API") for e in entries)


def test_sections_follow_headings():
    entries = parse_flags_md(DOC)
    assert entries[-1]["section"] == "API"
    assert entries[0]["section"] == "Core"


def test_markdown_decoration_stripped_and_pipes_kept():
    entries = {e["flag"]: e for e in parse_flags_md(DOC)}
    assert entries["HALOGEN_CTX"]["default"] == "262144"
    assert entries["HALOGEN_NGRAM"]["default"] == "(unset: off)"
    assert "escapes a|b pipe" in entries["HALOGEN_NGRAM"]["description"]


def test_empty_doc_yields_nothing():
    assert parse_flags_md("") == []
    assert parse_flags_md("no tables here") == []
